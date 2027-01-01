"""Official B.C. layers in, Snapshots out.

A layer that cannot be fetched becomes STALE (bounded last good copy) or UNAVAILABLE.
It never becomes an empty list, because "no records" is a claim and "no answer" is not.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Callable
from datetime import UTC, datetime
from importlib import resources
from typing import Any, Protocol

import httpx
from shapely import make_valid
from shapely.errors import ShapelyError
from shapely.geometry import shape
from shapely.geometry.base import BaseGeometry

from .domain import Layer, LayerState, LayerView, Record, Snapshot

BASE = "https://services6.arcgis.com/ubm4tcTYICKBpist/arcgis/rest/services"
QUERIES: dict[Layer, tuple[str, str]] = {
    Layer.FIRES: ("BCWS_ActiveFires_PublicView", "FIRE_STATUS <> 'Out'"),
    Layer.PERIMETERS: ("BCWS_FirePerimeters_PublicView", "FIRE_STATUS <> 'Out'"),
    Layer.EVACUATIONS: ("Evacuation_Orders_and_Alerts", "EVENT_TYPE = 'Fire'"),
}
EVAC_URL = "https://www.emergencyinfobc.gov.bc.ca/"
PAGE = 1000


class FeedError(RuntimeError):
    pass


def _time(ms: Any) -> datetime | None:
    return datetime.fromtimestamp(ms / 1000, UTC) if isinstance(ms, (int, float)) else None


def parse(layer: Layer, feature: dict[str, Any]) -> Record:
    """One GeoJSON feature to one Record. Raises on anything missing that we rely on."""
    p = feature["properties"]
    geometry = shape(feature["geometry"])
    if not geometry.is_valid:
        geometry = make_valid(geometry)
    if geometry.is_empty:
        raise ValueError("empty geometry")
    if layer is Layer.EVACUATIONS:
        if p["ORDER_ALERT_STATUS"] not in ("Order", "Alert"):
            raise ValueError("unknown evacuation status")
        return Record(
            ref=f"evac:{p['EMRG_OAA_SYSID']}",
            layer=layer,
            name=p["EVENT_NAME"] or p["ORDER_ALERT_NAME"] or "Unnamed event",
            status=p["ORDER_ALERT_STATUS"],
            geometry=geometry,
            url=EVAC_URL,
            issuer=p["ISSUING_AGENCY"],
            updated_at=_time(p["DATE_MODIFIED"]),
        )
    number = p["FIRE_NUMBER"]
    if not number or not p["FIRE_STATUS"]:
        raise ValueError("fire without number or status")
    if layer is Layer.PERIMETERS:
        return Record(
            ref=f"perimeter:{number}",
            layer=layer,
            name=f"Mapped perimeter of {number}",
            status=p["FIRE_STATUS"],
            geometry=geometry,
            url=p["FIRE_URL"],
            size_ha=p["FIRE_SIZE_HECTARES"],
            updated_at=_time(p["TRACK_DATE"]),
            fire_number=number,
        )
    name = p["INCIDENT_NAME"]
    if not name or name == number:
        name = p["GEOGRAPHIC_DESCRIPTION"] or number
    return Record(
        ref=f"fire:{number}",
        layer=layer,
        name=name,
        status=p["FIRE_STATUS"],
        geometry=geometry,
        url=p["FIRE_URL"],
        size_ha=p["CURRENT_SIZE"],
        fire_number=number,
        fire_of_note=p["FIRE_OF_NOTE_IND"] == "Y",
    )


def _where(feature: Any) -> BaseGeometry | None:
    try:
        geometry = make_valid(shape(feature["geometry"]))
    except (KeyError, TypeError, ValueError, AttributeError, ShapelyError):
        return None
    return None if geometry.is_empty else geometry


def read_features(layer: Layer, features: list[dict[str, Any]], at: datetime) -> LayerView:
    records: dict[str, Record] = {}
    unread: list[BaseGeometry | None] = []
    for feature in features:
        try:
            record = parse(layer, feature)
            records[record.ref] = record
        except (KeyError, TypeError, ValueError, AttributeError, ShapelyError):
            unread.append(_where(feature))
    if features and not records:
        raise FeedError(f"{layer}: no readable record in {len(features)}")
    return LayerView(LayerState.OK, tuple(records.values()), at, tuple(unread))


class Source(Protocol):
    name: str

    async def layer(self, layer: Layer) -> LayerView: ...

    def now(self) -> datetime: ...


class LiveSource:
    name = "live"

    def __init__(self, client: httpx.AsyncClient) -> None:
        self._client = client

    def now(self) -> datetime:
        return datetime.now(UTC)

    async def layer(self, layer: Layer) -> LayerView:
        service, where = QUERIES[layer]
        features: list[dict[str, Any]] = []
        while True:
            response = await self._client.get(
                f"{BASE}/{service}/FeatureServer/0/query",
                params={
                    "where": where, "outFields": "*", "outSR": 4326, "f": "geojson",
                    "orderByFields": "OBJECTID", "resultOffset": len(features),
                    "resultRecordCount": PAGE,
                },
                timeout=20,
            )
            response.raise_for_status()
            body = response.json()
            if "features" not in body:  # ArcGIS reports errors with HTTP 200
                raise FeedError(f"{layer}: {body.get('error', 'no features')}")
            features += body["features"]
            more = body.get("exceededTransferLimit") or body.get("properties", {}).get(
                "exceededTransferLimit"
            )
            if not more or not body["features"]:
                return read_features(layer, features, self.now())


class DrillSource:
    """An invented scenario, for demos, tests and evaluation. Same parser as live."""

    def __init__(self, name: str) -> None:
        self.name = name
        path = resources.files("firelens") / "data" / f"{name}.json"
        self._data = json.loads(path.read_text())
        self._now = datetime.fromisoformat(self._data["now"])

    def now(self) -> datetime:
        return self._now

    async def layer(self, layer: Layer) -> LayerView:
        features = self._data["layers"][layer.value]
        if features is None:
            raise FeedError(f"{layer}: down in this drill")
        return read_features(layer, features, self._now)


class SnapshotStore:
    """Shared, single-flight cache of the current snapshot."""

    def __init__(
        self, source: Source, ttl: float, max_stale: float, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self.source = source
        self._ttl, self._max_stale, self._clock = ttl, max_stale, clock
        self._lock = asyncio.Lock()
        self._good: dict[Layer, tuple[float, LayerView]] = {}
        self._current: tuple[float, Snapshot] | None = None

    async def _load(self, layer: Layer) -> LayerView:
        try:
            view = await self.source.layer(layer)
        except (FeedError, httpx.HTTPError, ValueError):
            at, last = self._good.get(layer, (float("-inf"), None))
            if last and self._clock() - at <= self._max_stale:
                return LayerView(LayerState.STALE, last.records, last.retrieved_at, last.unread)
            return LayerView(LayerState.UNAVAILABLE)
        self._good[layer] = (self._clock(), view)
        return view

    async def get(self) -> Snapshot:
        async with self._lock:
            if self._current and self._clock() - self._current[0] < self._ttl:
                return self._current[1]
            views = await asyncio.gather(*(self._load(layer) for layer in Layer))
            snapshot = Snapshot(self.source.name, self.source.now(), dict(zip(Layer, views, strict=True)))
            # A degraded snapshot is retried soon rather than held for the full TTL.
            healthy = all(v.state is LayerState.OK for v in views)
            at = self._clock() if healthy else self._clock() - self._ttl + min(20, self._ttl)
            self._current = (at, snapshot)
            return snapshot
