"""Turning words into a point. Ambiguity is returned to the caller, never guessed away."""

from __future__ import annotations

import json
from importlib import resources

import httpx

from .domain import Place

GEOCODER = "https://geocoder.api.gov.bc.ca/addresses.json"
STRONG, WEAK = 90, 60
EXACT = {"CIVIC_NUMBER", "UNIT", "SITE", "OCCUPANT", "INTERSECTION"}


class PlaceNotFound(LookupError):
    def __init__(self, query: str, candidates: list[Place] | None = None, down: bool = False) -> None:
        super().__init__(query)
        self.query, self.candidates, self.down = query, candidates or [], down


class Places:
    def __init__(self, client: httpx.AsyncClient | None) -> None:
        self._client = client  # None: offline, bundled communities only
        raw = json.loads((resources.files("firelens") / "data" / "communities.json").read_text())
        self._known = {n.lower(): Place(n, lat, lon, False) for n, (lat, lon) in raw.items()}

    def bundled(self, name: str) -> Place | None:
        return self._known.get(name.lower())

    def mentioned(self, text: str) -> Place | None:
        """Longest known community named in free text. Used only when no model is available."""
        low = f" {''.join(c if c.isalnum() else ' ' for c in text.lower())} "
        hits = [p for name, p in self._known.items() if f" {name} " in low]
        return max(hits, key=lambda p: len(p.label), default=None)

    async def resolve(self, query: str) -> Place:
        text = " ".join(query.split()).strip(" ,.")
        bare = text.lower().removesuffix(" british columbia").removesuffix(" bc").strip(" ,")
        if bare in self._known:
            return self._known[bare]
        if not text or self._client is None:
            raise PlaceNotFound(query)
        try:
            response = await self._client.get(
                GEOCODER,
                params={"addressString": text, "maxResults": 5, "outputSRS": 4326, "minScore": WEAK},
                timeout=8,
            )
            response.raise_for_status()
            features = response.json()["features"]
        except (httpx.HTTPError, KeyError, ValueError) as error:
            raise PlaceNotFound(query, down=True) from error
        found: list[tuple[int, Place]] = []
        for f in features:
            p, (lon, lat) = f["properties"], f["geometry"]["coordinates"]
            if p["matchPrecision"] != "PROVINCE":  # "somewhere in B.C." is not a match
                found.append((p["score"], Place(p["fullAddress"], lat, lon, p["matchPrecision"] in EXACT)))
        # The geocoder scores a bare town name low, so an identical name counts on its own.
        same = [p for _, p in found if _name(p.label) == bare]
        strong = [p for score, p in found if score >= STRONG and score >= found[0][0] - 2]
        for matches in (same, strong):
            if len(matches) == 1:
                return matches[0]
        raise PlaceNotFound(query, same or strong or [p for score, p in found if score >= WEAK][:5])


def _name(label: str) -> str:
    """'Westbank in West Kelowna, BC' is a place called westbank."""
    return label.lower().removesuffix(", bc").split(" in ")[0].strip()
