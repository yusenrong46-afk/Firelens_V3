"""What this conversation has actually looked up, and the slots an answer may use.

The model writes `{{fire:K51490.size}}`; code writes `25,163 ha`. A slot that no tool returned
does not exist, so an unsupported number cannot be published.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from . import advice
from .domain import Layer, Record, Snapshot
from .situation import Near, Situation

SLOT = re.compile(r"\{\{\s*([^{}]+?)\s*\}\}")
_STATUS = re.compile(r"\b(out of control|being held|under control)\b", re.I)
_VERDICT = re.compile(
    r"\b(you(?:'re| are| will be) (?:\w+ )?safe|(?:it|area|home|there) is (?:\w+ )?safe|safe to (?:stay|return|go|remain|travel|drive)"
    r"|(?:no|don't|do not) (?:need|have) to (?:leave|evacuate|worry)|nothing to worry|you can (?:stay|return|go (?:back|home)))\b",
    re.I,
)
_COUNT = re.compile(
    r"\b(two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|dozens?|hundreds?|thousands?)\s+(?:of\s+)?(?:\w+\s+){0,3}?"
    r"(?:fires?|wildfires?|orders?|alerts?|evacuations?|kilomet\w+|km|hectares?|ha|homes?|people)\b",
    re.I,
)
_FROM = re.compile(r"\S+ km from (.+?)(?: \(from its mapped edge\))?")  # how add_near writes a distance
_NEGATED = re.compile(r"\b(cannot|can't|can not|not|never|unable|whether|if)\b[^.!?]*$", re.I)


def unread(snapshot: Snapshot, *layers: Layer) -> dict[str, Any]:
    """Told to the model only when there are some: totals and lists leave these records out."""
    found = {layer.value: n for layer in layers if (n := snapshot.layers[layer].skipped)}
    return {"records_that_could_not_be_read": found} if found else {}


def _stamp(snapshot: Snapshot) -> str:
    return f"{snapshot.source} {snapshot.taken_at.isoformat()}"


@dataclass
class Ledger:
    """Plain values only, so a conversation can be stored as JSON."""

    refs: list[str] = field(default_factory=list)  # records looked up, in order
    facts: dict[str, str] = field(default_factory=dict)
    explained: bool = False
    read: bool = False  # a record has been looked up at some point in this conversation
    taken: str = ""  # the snapshot these facts were read from

    def outdated(self, snapshot: Snapshot) -> bool:
        return self.taken != _stamp(snapshot)

    def reread(self, snapshot: Snapshot) -> None:
        """Facts last only as long as the snapshot they came from. In a newer one, each record looked up before is
        read again and everything measured from a place is dropped."""
        refs, self.refs, self.facts, self.taken = self.refs, [], {}, _stamp(snapshot)
        for r in filter(None, map(snapshot.find, refs)):
            self.add_record(r)

    def forget(self, *places: str) -> None:
        self.facts = {k: v for k, v in self.facts.items() if k.partition("@")[2] not in places}

    def add_record(self, r: Record) -> dict[str, Any]:
        self.read = True
        if r.ref not in self.refs:
            self.refs.append(r.ref)
        self.facts |= {
            f"{r.ref}.name": r.name,
            f"{r.ref}.status": r.status,
        }
        row: dict[str, Any] = {"ref": r.ref, "name": r.name, "status": r.status}
        if r.size_ha is not None:
            self.facts[f"{r.ref}.size"] = advice.hectares(r.size_ha)
            row["size_ha"] = r.size_ha
        if r.issuer:
            self.facts[f"{r.ref}.issuer"] = r.issuer
            row["issuer"] = r.issuer
        if r.updated_at:
            self.facts[f"{r.ref}.updated"] = advice.when(r.updated_at)
            row["updated"] = r.updated_at.isoformat()
        if r.fire_of_note:
            row["fire_of_note"] = True
        return row

    def add_near(self, n: Near, s: Situation) -> dict[str, Any]:
        row = self.add_record(n.record)
        if n.km == 0:
            text = f"covers {s.place.label}"
        else:
            edge = " (from its mapped edge)" if n.from_perimeter else ""
            text = f"{advice.km(n.km)} from {s.place.label}{edge}"
        for at in (s.place.key, s.at):
            self.facts[f"{n.record.ref}.distance@{at}"] = text
        row["distance_km"] = round(n.km, 1)
        return row

    def add_situation(self, s: Situation, limit: int = 8) -> dict[str, Any]:
        self.facts[f"count.fires@{s.at}"] = str(len(s.fires))
        self.facts[f"count.evacuations@{s.at}"] = str(len(s.evacuations))
        return {
            "at": s.at,
            "place": s.place.label,
            "level": s.level.value,
            "radius_km": s.radius_km,
            "fires": [self.add_near(n, s) for n in s.fires[:limit]],
            "evacuations": [self.add_near(n, s) for n in s.evacuations[:limit]],
            "fires_total": len(s.fires),
            "evacuations_total": len(s.evacuations),
            "layers_unavailable": [layer.value for layer in s.snapshot.missing()],
            **unread(s.snapshot, *Layer),
        }

    def problems(self, text: str, user_text: str) -> list[str]:
        """Why this draft cannot be published, phrased so a model can fix it."""
        out = [f"Unknown slot {{{{{k}}}}}." for k in SLOT.findall(text) if k not in self.facts]
        prose = SLOT.sub(" ", text)
        asked = set(re.findall(r"\d+", user_text)) | {"911"}
        loose = sorted(set(re.findall(r"\d+", prose)) - asked)
        if loose:
            out.append(f"Numbers typed by hand: {', '.join(loose)}. Use slots or remove them.")
        if m := _COUNT.search(prose):
            out.append(f"'{m.group(0)}' is a number typed as a word. Use a slot or remove it.")
        if not self.explained and _STATUS.search(prose):
            out.append("Fire status typed by hand. Use the .status slot.")
        for m in _VERDICT.finditer(prose):
            if not _NEGATED.search(prose[: m.start()]):
                out.append(f"'{m.group(0)}' is a safety verdict. FireLens cannot give one.")
        if not text.strip():
            out.append("The answer is empty.")
        return out

    def fill(self, text: str) -> str:
        # A distance already reads "4.0 km from Kelowna". Models sometimes write "from Kelowna" after it as well.
        for key in set(SLOT.findall(text)):
            if ".distance@" in key and (said := _FROM.fullmatch(self.facts[key])):
                again = rf"(\{{\{{\s*{re.escape(key)}\s*\}}\}})\s+from\s+{re.escape(said.group(1))}(?!\w)"
                text = re.sub(again, r"\1", text, flags=re.I)
        return SLOT.sub(lambda m: self.facts[m.group(1)], text)

    def subjects(self, text: str) -> set[str]:
        """What a draft's slots are about: the ref of a record, or a count's whole key."""
        keys = SLOT.findall(text)
        return {k if k.startswith("count.") else k.split("@")[0].rsplit(".", 1)[0] for k in keys}

    def cited(self, text: str) -> list[str]:
        refs = [k.split("@")[0].rsplit(".", 1)[0] for k in SLOT.findall(text)]
        return list(dict.fromkeys(r for r in refs if r in self.refs))
