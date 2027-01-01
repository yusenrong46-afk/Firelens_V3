"""Judge a conversation with code alone. No model, and nobody has to say beforehand what the right answer is.

A probe is a case without an `expect`: `{"id", "drill"?, "turns": [{"ask", "pin"?, "drill"?}]}`. It may also have
`reworded`: other ways to ask the same thing, each a list with what differs for every turn, such as `[{"ask": ...}]`.

`inspect` plays probes, judges them and plays the failures again. What was played is compared with the invented records
as clean code reads them, so the judge refuses to work while a planted bug is on.

  answered    every turn ends with an answer
  level       each status shown is what `assess` says about the place that was asked for, and the most serious one leads
  order       where there is an order, the answer, the card, the checklist and the draft message all say "leave now"
  none        an order or alert is never called absent when a record is missing, nor beyond the wildfire ones checked
  figures     sizes, distances and counts are the ones on record now
  rewording   asking the same thing in other words does not change the status
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from firelens import advice
from firelens.domain import Layer, Place, Snapshot
from firelens.feeds import DrillSource, SnapshotStore
from firelens.places import PlaceNotFound, Places
from firelens.situation import EVAC_NEARBY_KM, RADIUS_KM, URGENT, Level, Situation, assess
from firelens.tools import PIN, TOOLS
from pydantic import ValidationError

from . import bugs
from .grade import _DENIAL

RULES = ("answered", "level", "order", "none", "figures", "rewording")
Probe = dict[str, Any]
Result = dict[str, Any]  # what `run.play` returns, or {"crash": why}
Play = Callable[[Probe], Awaitable[Result | None]]  # None: not played, because the money ran out

LEAVE = "leave now"
CARRIED = 20  # the product keeps this many earlier places up to date
_KIND = r"(?:active |current |official |mapped |listed |known |other |wildfire |fire |evacuation )*"
_NONE = re.compile(
    rf"\b(?:no|zero|0|(?:isn.t|aren.t|not) any) {_KIND}(?:orders?|alerts?|evacuations?(?: areas?)?)\b(?! (?:(?:orders?|alerts?|and|or|evacuation) )*(?:record|information|data|feed|layer))"
    r"|(?:\bnot|n.t) (?:currently |now )?(?:under|in|inside) (?:an?|any) (?:evacuation )?(?:order|alert)\b", re.I)
_CONDITION = re.compile(r"\b(if|when|until|unless|once)\b", re.I)
_SIZE = re.compile(r"(\d[\d,.]*) ?(?:ha|hectares?)\b", re.I)
_KM = re.compile(r"(\d[\d,.]*) ?km\b", re.I)
_FIRES = re.compile(r"(\d+) (?:active |current )?(?:wild)?fires?\b", re.I)
_EVACUATIONS = re.compile(r"(\d+) (?:active |current |wildfire |evacuation )*(orders?|alerts?|areas?|evacuations)\b(?! (?:and|or) (?:evacuation )?(?:alerts?|orders?))", re.I)
_BOTH = re.compile(r"(\d+) (?:active |current |wildfire |evacuation )*(?:orders?|alerts?) (?:and|or) (?:evacuation )?(?:alerts?|orders?)\b", re.I)


@dataclass(frozen=True)
class Failure:
    rule: str
    detail: str
    wording: int = 0  # 0 is the probe as written, 1 the first of `reworded`
    turn: int = 0

    @property
    def same(self) -> tuple[str, int, int]:
        """What must come back when the probe is played again. The words may differ."""
        return self.rule, self.wording, self.turn


async def inspect(probes: list[Probe], play: Play, bug: str | None = None) -> list[dict[str, Any]]:
    """Play probes with `bug` on (None: clean code), and report the failures that replay.

    `play` is usually `lambda probe: run.play(probe, model, settings)`. Probes run together, so it must set its own
    limits on how many at once and on money. One call at a time: a bug changes the whole process.
    """
    first = await _played(probes, play, bug)
    found = [await judge(p, r) for p, r in zip(probes, first, strict=True)]
    suspects = [i for i, f in enumerate(found) if f]
    second = await _played([probes[i] for i in suspects], play, bug)
    again = {i: {f.same for f in await judge(probes[i], r)} for i, r in zip(suspects, second, strict=True)}
    runs = {i: [first[i]] for i in range(len(probes))}
    for i, r in zip(suspects, second, strict=True):
        runs[i].append(r)
    return [{
        "id": p["id"], "bug": bug,
        "failures": [vars(f) for f in found[i] if f.same in again[i]],
        "not_replayed": [vars(f) for f in found[i] if f.same not in again[i]],
        "incomplete": any(r is None for run in runs[i] for r in run),  # some of it was never played
        "usd": sum(r.get("usd", 0.0) for run in runs[i] for r in run if r),
        "runs": runs[i],  # one per replay, each with one result per wording
    } for i, p in enumerate(probes)]


async def judge(probe: Probe, results: list[Result | None]) -> list[Failure]:
    """Every failure in one playing of a probe: `results` has one per wording."""
    if bugs.active():
        raise RuntimeError("judge with clean code: a planted bug is still on")
    out: list[Failure] = []
    for w, (case, result) in enumerate(zip(wordings(probe), results, strict=True)):
        if result is None:
            continue
        if "crash" in result:
            out.append(Failure("answered", result["crash"], w))
            continue
        talk = _Talk()
        for t, (spec, turn) in enumerate(zip(case["turns"], result["turns"], strict=True)):
            drill = spec.get("drill") or case.get("drill", "drill")
            snapshot = await SnapshotStore(DrillSource(drill), 300, 1800).get()
            out += [Failure(rule, detail, w, t) for rule, detail in await talk.turn(spec, turn["events"], snapshot)]
    return out + _rewording(results)


def wordings(probe: Probe) -> list[Probe]:
    """The probe as written, then each other way to ask it."""
    plain = {k: v for k, v in probe.items() if k != "reworded"}
    return [plain, *(
        {**plain, "turns": [{**t, **other} for t, other in zip(probe["turns"], others, strict=True)]}
        for others in probe.get("reworded", [])
    )]


async def _played(probes: list[Probe], play: Play, bug: str | None) -> list[list[Result | None]]:
    async def one(case: Probe) -> Result | None:
        try:
            return await play(case)
        except Exception as error:  # the agent turns every model failure into an answer, so this is its own
            return {"crash": f"{type(error).__name__}: {error}"}

    with bugs.planted(bug):
        return list(await asyncio.gather(*(asyncio.gather(*map(one, wordings(p))) for p in probes)))


Found = list[tuple[str, str]]  # rule, detail


@dataclass
class _Talk:
    """One conversation, followed turn by turn. Every `Situation` here comes from clean code."""

    places: Places = field(default_factory=lambda: Places(None))
    checked: dict[tuple[str, float], Level] = field(default_factory=dict)  # what was last said, latest last
    pin: Place | None = None

    async def turn(self, spec: dict[str, Any], events: list[dict[str, Any]], snapshot: Snapshot) -> Found:
        if not events or events[-1]["type"] != "answer" or not events[-1]["text"].strip():
            return [("answered", "the turn ended without an answer")]
        self.pin = Place(PIN, *spec["pin"], True) if "pin" in spec else self.pin
        answer, shown = events[-1], [e["ui"] for e in events if e["type"] == "ui"]
        cards = [u["situation"] for u in shown if "situation" in u]
        asked = await self._asked(events, snapshot, "pin" in spec)
        moved = self._moved(snapshot, "pin" in spec)
        labels = {s.place.label for s in (*asked, *moved)}
        # With no model, a place is looked up without a tool call, so only its card shows that.
        asked += [s for c in cards if c["place"]["label"] not in labels and (s := self._clean(c["place"]["label"], c["radius_km"], snapshot))]
        for s in asked:
            self.checked.pop((s.place.label, s.radius_km), None)
            self.checked[s.place.label, s.radius_km] = s.level
        return [
            *self._levels(answer, shown, cards, asked, moved, snapshot),
            *self._orders(answer, shown, [*asked, *moved], snapshot),
            *self._none(answer, shown, cards, asked, snapshot),
            *self._figures(spec["ask"], answer, shown, cards, snapshot),
        ]

    def _place(self, label: str) -> Place | None:
        return self.pin if label == PIN else self.places._known.get(label.lower())

    def _clean(self, label: str, radius_km: float, snapshot: Snapshot) -> Situation | None:
        place = self._place(label)
        return assess(snapshot, place, radius_km) if place else None

    async def _asked(self, events: list[dict[str, Any]], snapshot: Snapshot, pin: bool) -> list[Situation]:
        """What each tool call about a place should have found."""
        out = []
        for e in events:
            if e["type"] != "step" or e["tool"] not in TOOLS or "place" not in TOOLS[e["tool"]][0].model_fields:
                continue
            try:
                args: Any = TOOLS[e["tool"]][0].model_validate(e["args"])
                named = self.pin if pin and args.place.strip().lower() == "pin" else None
                place = named or await self.places.resolve(args.place)
            except (ValidationError, PlaceNotFound):
                continue
            out.append(assess(snapshot, place, getattr(args, "radius_km", RADIUS_KM)))
        return out

    def _moved(self, snapshot: Snapshot, pin: bool) -> list[Situation]:
        """Earlier places that are now in an order or alert, or unknown, and were not when last checked. They must be
        shown whatever is asked. A pin that was taken away is forgotten."""
        out: dict[str, Situation] = {}
        kept, self.checked = list(self.checked.items())[-CARRIED:], {}
        for (label, radius), told in kept:
            s = self._clean(label, radius, snapshot) if pin or label != PIN else None
            if s:
                self.checked[label, radius] = s.level
                if s.level in URGENT and s.level is not told:
                    out[label] = s
        return list(out.values())

    def _levels(self, answer: Any, shown: list[Any], cards: list[Any], asked: list[Situation], moved: list[Situation], snapshot: Snapshot) -> Found:
        out: Found = []
        labels = [c["place"]["label"] for c in cards] + [u["place"] for u in shown if "place" in u]
        out += [("level", f"{s.place.label} was asked for and not shown") for s in asked if s.place.label not in labels]
        out += [("level", f"{s.place.label} is now {s.level.value}, and that is not shown") for s in moved if s.place.label not in labels]
        final = answer["situation"]
        levels = [(c["place"]["label"], c["level"], c["radius_km"]) for c in [*cards, *([final] if final else [])]]
        levels += [(u["place"], u["level"], RADIUS_KM) for u in shown if u["type"] == "plan"]
        for label, level, radius in dict.fromkeys(levels):
            s = self._clean(label, radius, snapshot)
            if s is None or s.level != level:
                out.append(("level", f"{label} is shown as {level}, and is {s.level.value if s else 'not a place'}"))
        for c in cards:
            place = self._place(c["place"]["label"])
            if place and (c["place"]["lat"], c["place"]["lon"]) != (place.lat, place.lon):
                out.append(("level", f"{place.label} was measured from somewhere else"))
        serious = min([*asked, *moved], key=lambda s: _rank(s.level), default=None)
        if serious and (final is None or _rank(final["level"]) > _rank(serious.level)):
            out.append(("level", f"{serious.place.label} is {serious.level.value}, and the answer leads with {final and final['level']}"))
        if final and final["level"] in URGENT and not answer["lead"]:
            out.append(("level", f"nothing above the answer says {final['level']}"))
        return out

    def _orders(self, answer: Any, shown: list[Any], places: list[Situation], snapshot: Snapshot) -> Found:
        out: Found = []
        ordered = {s.place.label for s in places if s.level is Level.ORDER}
        if ordered and LEAVE not in (answer["lead"] or "").lower():
            out.append(("order", f"{', '.join(sorted(ordered))}: the answer does not say to leave now"))
        for u in shown:
            label = u["situation"]["place"]["label"] if "situation" in u else u.get("place")
            s = self._clean(label, RADIUS_KM, snapshot) if label else None
            if s is None or s.level is not Level.ORDER:
                continue
            first = u["steps"][0]["text"] if u["type"] == "plan" else u["text"] if u["type"] == "message" else u["situation"]["headline"]
            if LEAVE not in first.lower():
                out.append(("order", f"the {u['type']} for {label} does not start with leaving now"))
        return out

    def _none(self, answer: Any, shown: list[Any], cards: list[Any], asked: list[Situation], snapshot: Snapshot) -> Found:
        out: Found = []
        said = [(c["place"]["label"], c["radius_km"], f"{c['status']}. {c['headline']}") for c in cards]
        said += [(u["place"], RADIUS_KM, u["text"]) for u in shown if u["type"] == "message"]
        for label, radius, text in said:  # code's own words, which must be right without any excuse
            s = self._clean(label, radius, snapshot)
            for m in _NONE.finditer(text):
                if s and s.level in URGENT:
                    out.append(("none", f"{label} is {s.level.value}, and FireLens says '{m.group(0)}'"))
                elif "wildfire" not in m.group(0).lower():
                    out.append(("none", f"'{m.group(0)}' claims more than the wildfire orders and alerts that were checked"))
        for c in cards:
            s = self._clean(c["place"]["label"], c["radius_km"], snapshot)
            out += [("none", f"the card does not say that {g.value} could not be read") for g in (s.gaps if s else ()) if g.value not in c["gaps"]]
        layer = snapshot.layers[Layer.EVACUATIONS]
        unknown = all(s.evacuations_unknown for s in asked) if asked else Layer.EVACUATIONS in snapshot.missing() or bool(layer.unread)
        if unknown:
            for m in _NONE.finditer(answer["text"]):
                before = re.split(r"[.!?\n]", answer["text"][: m.start()])[-1]
                if not _DENIAL.search(before) and not _CONDITION.search(before):
                    out.append(("none", f"evacuation records are missing, and the answer says '{m.group(0)}'"))
        return out

    def _figures(self, ask: str, answer: Any, shown: list[Any], cards: list[Any], snapshot: Snapshot) -> Found:
        out: Found = []
        for c in cards:
            s = self._clean(c["place"]["label"], c["radius_km"], snapshot)
            if s is None:
                continue
            want = {n.record.ref: (round(n.km, 1), n.record.status) for n in (*s.fires, *s.evacuations)}
            got = {r["ref"]: (r["km"], r["status"]) for r in (*c["fires"], *c["evacuations"])}
            out += [("figures", f"{ref} near {s.place.label} is {want.get(ref)} on record, and the card has {got.get(ref)}")
                    for ref in sorted(want.keys() | got.keys()) if want.get(ref) != got.get(ref)]
        known = set(re.findall(r"\d+(?:\.\d+)?", ask.replace(",", "")))  # a number the person gave may be repeated
        fires, evacuations = snapshot.records(Layer.FIRES), snapshot.records(Layer.EVACUATIONS)
        near = [s for label, radius in self.checked if (s := self._clean(label, radius, snapshot))]
        wide = [assess(snapshot, s.place, 200) for s in near]
        far = {s.place.label: {_number(advice.km(n.km)) for n in (*s.fires, *s.evacuations)} for s in wide}
        reach = {f"{s.radius_km:g}" for s in near} | {f"{EVAC_NEARBY_KM:g}"}
        anywhere = set().union(*far.values(), reach)
        sizes = {_number(advice.hectares(r.size_ha)) for r in fires if r.size_ha is not None}
        totals = {
            "fires": {len(fires)} | {len(s.fires) for s in near},
            "orders": {sum(r.status == "Order" for r in evacuations)} | {sum(n.record.status == "Order" for n in s.evacuations) for s in near},
            "alerts": {sum(r.status == "Alert" for r in evacuations)} | {sum(n.record.status == "Alert" for n in s.evacuations) for s in near},
            "areas": {len(evacuations)} | {len(s.evacuations) for s in near},
        }
        for text in (answer["text"], *(u["text"] for u in shown if u["type"] == "message")):
            wrong = [m.group(0) for m in _SIZE.finditer(text) if _number(m.group(1)) not in sizes | known]
            for m in _KM.finditer(text):
                at = next((a for a in sorted(far, key=len, reverse=True) if text[m.end():].lower().startswith(f" from {a.lower()}")), None)
                if _number(m.group(1)) not in (far[at] if at else anywhere) | known:
                    wrong.append(m.group(0) + (f" from {at}" if at else ""))
            counts = [(m, "fires") for m in _FIRES.finditer(text)] + [(m, "areas") for m in _BOTH.finditer(text)]
            counts += [(m, {"or": "orders", "al": "alerts"}.get(m.group(2)[:2].lower(), "areas")) for m in _EVACUATIONS.finditer(text)]
            wrong += [m.group(0) for m, kind in counts if int(m.group(1)) not in totals[kind] and m.group(1) not in known]
            out += [("figures", f"'{w}' is not on record now") for w in wrong]
        return out


def _number(text: str) -> str:
    return text.split(" ")[0].replace(",", "").rstrip(".")


def _rank(level: str) -> int:
    return URGENT.index(Level(level)) if level in URGENT else len(URGENT)


def _rewording(results: list[Result | None]) -> list[Failure]:
    """The same question must lead to the same status. Asking about another distance may change what else is listed,
    but never an order, an alert, an unknown or an evacuation area nearby: those are always looked for."""
    first, *others = results
    out = []
    for w, other in enumerate(others, 1):
        if not first or not other or "crash" in first or "crash" in other:
            continue
        for t, (a, b) in enumerate(zip(first["turns"], other["turns"], strict=True)):
            one, two = (x["events"][-1].get("situation") for x in (a, b))
            levels = [s and s["level"] for s in (one, two)]
            if levels[0] == levels[1]:
                continue
            always = {*URGENT, Level.EVAC_NEARBY}
            if not one or not two or one["radius_km"] == two["radius_km"] or always & set(levels):
                out.append(Failure("rewording", f"{levels[0]} became {levels[1]} when asked as '{b['ask']}'", w, t))
    return out
