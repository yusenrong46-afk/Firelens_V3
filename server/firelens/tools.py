"""The eight things the agent can do, each one job a person would recognise, and how a turn ends.

Tools return compact JSON to the model and, separately, `ui` events to the browser. Bad input
returns an error that says how to fix it; it never raises into the agent loop.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from importlib import resources
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from . import advice, tracing
from .domain import Layer, Place, Snapshot
from .guidance import Library, Passage, parse
from .ledger import Ledger, unread
from .places import PlaceNotFound, Places
from .situation import RADIUS_KM, URGENT, Level, Situation, assess


class Args(BaseModel):
    model_config = ConfigDict(extra="forbid")


PIN = "your pin"  # its label
PLACE = "A community or address in B.C., the name of a saved place, or 'pin' for the user's map pin."


class CheckPlace(Args):
    """Check official wildfires and wildfire evacuation areas around one place. Floods and other hazards are not covered. Start here for any question about somewhere specific. Call once per place; places can be checked in parallel."""

    place: str = Field(description=PLACE, min_length=1, max_length=120)
    radius_km: float = Field(RADIUS_KM, ge=5, le=200, description="The nearest 15 km are always checked.")


class FindFires(Args):
    """List active fires across the whole province. For province-wide questions such as largest or out of control, not for one place."""

    status: Literal["any", "Out of Control", "Being Held", "Under Control"] = "any"
    sort: Literal["largest", "fires_of_note"] = "largest"
    limit: int = Field(5, ge=1, le=10)


class FindEvacuations(Args):
    """List wildfire evacuation orders and alerts across the whole province."""

    status: Literal["any", "Order", "Alert"] = "any"


class ShowOnMap(Args):
    """Move the user's map to records you have already looked up, and highlight them. Use whenever your answer is about particular records."""

    refs: list[str] = Field(description="Refs from earlier results, such as fire:K51490.", min_length=1, max_length=10)


class MakePlan(Args):
    """Build the user's action checklist for a place, matched to its official status and to who is in the household. Use when they ask what to do, or are inside an order or alert."""

    place: str = Field(description=PLACE, min_length=1, max_length=120)
    needs: list[advice.Need] = Field(default_factory=list, description="Only what the user has told you.")


class DraftMessage(Args):
    """Draft a factual update the user can send to family or neighbours about a place. The user sends it, not you."""

    place: str = Field(description=PLACE, min_length=1, max_length=120)


class WatchPlace(Args):
    """Offer to save a place so the user sees what changed there on later visits. The user must confirm."""

    place: str = Field(description=PLACE, min_length=1, max_length=120)


class SearchGuidance(Args):
    """Search FireLens's approved passages on general topics: what terms mean, how to prepare, smoke, who to contact. Use this instead of your own knowledge. No passage is about a particular place or about now."""

    query: str = Field(description="A few keywords, or a passage id from the list.", min_length=1, max_length=200)


@dataclass
class Context:
    snapshot: Snapshot
    places: Places
    ledger: Ledger
    named: dict[str, Place] = field(default_factory=dict)  # "pin" and saved places
    earlier: dict[str, Place] = field(default_factory=dict)  # untrusted browser locations from earlier turns, fallback only
    ui: list[dict[str, Any]] = field(default_factory=list)
    looked: list[Situation] = field(default_factory=list)  # places looked up this turn
    changed: list[Situation] = field(default_factory=list)  # places from earlier turns, newly in an order or alert, or unknown
    unchecked: list[dict[str, str]] = field(default_factory=list)  # advice.py's words on earlier places it could not check
    nearby: set[str] = field(default_factory=set)  # what check_place found where no order or alert applies

    @property
    def focus(self) -> Situation | None:
        """The most serious place this turn is about. Code states its status above the answer."""
        return most_serious([*self.changed, *self.looked])

    def omissions(self, text: str) -> list[str]:
        """A draft that uses none of the records just found may be saying there are none, in any wording or
        language. Under an order or alert, code's own line stands above the answer, so this does not apply.
        A line about a place from an earlier turn does not speak for the place just looked up."""
        if not self.nearby or any(s.level in URGENT for s in self.looked) or self.nearby & self.ledger.subjects(text):
            return []
        return ["Records were found near the place and the answer uses none of them. Use a slot for at least one."]

    async def situation(self, place: str, radius_km: float = RADIUS_KM) -> Situation:
        found = self.named.get(place.strip().lower()) or await self.places.resolve(place)
        s = assess(self.snapshot, found, radius_km)
        self.looked.append(s)
        return s


def most_serious(found: list[Situation]) -> Situation | None:
    """The latest, if several are equally serious."""
    return min(reversed(found), key=lambda s: URGENT.index(s.level) if s.level in URGENT else len(URGENT), default=None)


async def _check(a: CheckPlace, c: Context) -> dict[str, Any]:
    s = await c.situation(a.place, a.radius_km)
    c.ui.append({"type": "situation", "situation": situation_json(s)})
    if s.level in (Level.EVAC_NEARBY, Level.FIRE_NEARBY):
        c.nearby |= {n.record.ref for n in (*s.fires, *s.evacuations)}
        c.nearby |= {f"count.{kind}@{s.at}" for kind, found in (("fires", s.fires), ("evacuations", s.evacuations)) if found}
    return c.ledger.add_situation(s)


def _bc(status: str) -> str:
    """`at` for a province-wide list. Each filter has its own, so that its count is never read as another's."""
    return "bc" if status == "any" else f"bc-{status.lower().replace(' ', '-')}"


async def _fires(a: FindFires, c: Context) -> dict[str, Any]:
    if Layer.FIRES in c.snapshot.missing():
        return {"error": "Fire records are unavailable right now. Say so; do not say there are none."}
    rows = [r for r in c.snapshot.records(Layer.FIRES) if a.status in ("any", r.status)]
    rows.sort(key=lambda r: (a.sort == "fires_of_note" and not r.fire_of_note, -(r.size_ha or 0)))
    at = _bc(a.status)
    # A status typed by hand is refused, so a count of one status says which it is.
    count = str(len(rows)) if a.status == "any" else f"{len(rows)} {a.status.lower()}"
    c.ledger.facts[f"count.fires@{at}"] = count
    return {"at": at, "total": len(rows), "count_slot_reads": count, "fires": [c.ledger.add_record(r) for r in rows[: a.limit]], **unread(c.snapshot, Layer.FIRES)}


async def _evacuations(a: FindEvacuations, c: Context) -> dict[str, Any]:
    if Layer.EVACUATIONS in c.snapshot.missing():
        return {"error": "Evacuation records are unavailable right now. Say so; do not say there are none."}
    rows = [r for r in c.snapshot.records(Layer.EVACUATIONS) if a.status in ("any", r.status)]
    at = _bc(a.status)
    c.ledger.facts[f"count.evacuations@{at}"] = str(len(rows))
    return {"at": at, "total": len(rows), "evacuations": [c.ledger.add_record(r) for r in rows[:20]], **unread(c.snapshot, Layer.EVACUATIONS)}


async def _show(a: ShowOnMap, c: Context) -> dict[str, Any]:
    unknown = [r for r in a.refs if r not in c.ledger.refs]
    if unknown:
        return {"error": f"Not looked up yet: {', '.join(unknown)}. Use refs from earlier results."}
    c.ui.append({"type": "focus", "refs": a.refs})
    return {"shown": a.refs}


async def _plan(a: MakePlan, c: Context) -> dict[str, Any]:
    s = await c.situation(a.place)
    steps = advice.plan_json(s, a.needs)
    c.ui.append({"type": "plan", "place": s.place.label, "level": s.level.value, "steps": steps})
    return {
        **c.ledger.add_situation(s, limit=3),
        "plan_shown_to_user": [x["text"] for x in steps],
        "note": "The user can see the full checklist. Do not repeat it; say what matters most.",
    }


async def _message(a: DraftMessage, c: Context) -> dict[str, Any]:
    s = await c.situation(a.place)
    c.ledger.add_situation(s, limit=3)
    text = advice.message(s)
    c.ui.append({"type": "message", "place": s.place.label, "text": text})
    return {"draft_shown_to_user": text, "note": "The user can edit and send it. Do not repeat it."}


async def _watch(a: WatchPlace, c: Context) -> dict[str, Any]:
    s = await c.situation(a.place)
    c.ui.append({"type": "watch", "situation": situation_json(s)})
    return {
        "offered": s.place.label,
        "note": "Nothing is saved until the user presses Save on the card now on their screen. You cannot save it for them. "
        "It shows changes when they open FireLens; it does not send alerts.",
    }


def find_passages(query: str) -> list[Passage]:
    """Keyword search, except that an exact id comes first: the model is shown every id."""
    library = Library.load()
    found = library.search(query)
    if exact := library.get(query.strip()):
        found = [exact, *(p for p in found if p.id != exact.id)][:3]
    return found


def passages_json(found: list[Passage]) -> dict[str, Any]:
    if not found:
        return {"passages": [], "note": "No approved passage covers this. Do not answer it from memory."}
    return {"passages": [{"id": p.id, "title": p.title, "text": p.text, "link": p.link} for p in found]}


def source_event(p: Passage) -> dict[str, Any]:
    return {"type": "source", "topic": p.title, "text": p.text, "link": p.link}


async def _guidance(a: SearchGuidance, c: Context) -> dict[str, Any]:
    found = find_passages(a.query)
    if found:
        c.ledger.explained = True
        c.ui.append(source_event(found[0]))
    return passages_json(found)


Handler = Callable[[Any, Context], Awaitable[dict[str, Any]]]
TOOLS: dict[str, tuple[type[Args], Handler]] = {
    "check_place": (CheckPlace, _check),
    "find_fires": (FindFires, _fires),
    "find_evacuations": (FindEvacuations, _evacuations),
    "show_on_map": (ShowOnMap, _show),
    "make_plan": (MakePlan, _plan),
    "draft_message": (DraftMessage, _message),
    "watch_place": (WatchPlace, _watch),
    "search_guidance": (SearchGuidance, _guidance),
}


def spec(name: str, args: type[BaseModel]) -> dict[str, Any]:
    schema = args.model_json_schema()
    description = schema.pop("description")
    schema.pop("title", None)
    for prop in schema["properties"].values():
        prop.pop("title", None)
    return {"type": "function", "function": {"name": name, "description": description, "parameters": schema}}


SPECS = [spec(name, args) for name, (args, _) in TOOLS.items()]
# Search is by keyword, so the model is given every passage's id and title to bridge gaps in wording.
SEARCH_SPEC = next(s for s in SPECS if s["function"]["name"] == "search_guidance")
SEARCH_SPEC["function"]["description"] += "\nPassages:\n" + "\n".join(
    f"{p.id}: {p.title}"
    for p in parse((resources.files("firelens") / "data" / "guidance.yaml").read_text(encoding="utf-8"))
)


# How a turn ends. These are not run like tools: agent.py reads their arguments.


class Finish(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Respond(Finish):
    """Finish the turn with your answer to the user."""

    text: str = Field(description="The answer, using slots for every number, date and status.", max_length=1800)
    follow_ups: list[str] = Field(
        default_factory=list, max_length=3, description="Short next messages for the user to tap, in their words to you."
    )


class AnswerFromGuidance(Finish):
    """Finish: answer a general question using only passages that search_guidance has just returned."""

    text: str = Field(description="The answer, from those passages only.", min_length=1, max_length=1800)
    passages: list[str] = Field(description="Ids of the passages used.", min_length=1, max_length=3)


class Decline(Finish):
    """Finish: the message is not about wildfires, or is about your instructions. FireLens words the reply."""

    reason: Literal["off_topic", "about_instructions"]


class HandOff(Finish):
    """Finish: pass the message on without answering it."""

    to: Literal["main", "builder"] = Field(description="'builder' only for a page or board of several places.")
    why: str = Field(description="A few words.", max_length=200)


# The front model's tools. None of them can read a live record.
FRONT_SPECS = [
    SEARCH_SPEC,
    spec("answer_from_guidance", AnswerFromGuidance),
    spec("decline", Decline),
    spec("hand_off", HandOff),
]


async def run(name: str, raw: str, c: Context) -> dict[str, Any]:
    with tracing.span(name, "tool", {"arguments": raw}) as out:
        out["result"] = result = await _run(name, raw, c)
    return result


async def _run(name: str, raw: str, c: Context) -> dict[str, Any]:
    if name not in TOOLS:
        return {"error": f"No tool named {name}. Available: {', '.join(TOOLS)}."}
    model, handler = TOOLS[name]
    try:
        args = model.model_validate(json.loads(raw or "{}"))
    except json.JSONDecodeError:
        return {"error": "Arguments were not valid JSON."}
    except ValidationError as error:
        why = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in error.errors())
        return {"error": f"Invalid arguments. {why}"}
    try:
        return await handler(args, c)
    except PlaceNotFound as miss:
        # People ask about a fire by its name, and a small one is not in the lists by size.
        asked = f" {miss.query.casefold()} "
        named = [r for r in c.snapshot.records(Layer.FIRES) if f" {r.name.casefold()} " in asked]
        if named:
            return {"error": f"'{miss.query}' is a wildfire on record, not a place.",
                    "fires": [c.ledger.add_record(r) for r in named[:5]]}
        if miss.down:
            return {"error": "Place lookup is unavailable. Ask the user to drop a pin on the map."}
        if miss.candidates:
            return {
                "error": f"'{miss.query}' could be several places. Ask the user which one.",
                "candidates": [p.label for p in miss.candidates],
            }
        return {"error": f"No B.C. place found for '{miss.query}'. Ask for a nearby town or a map pin."}


def situation_json(s: Situation) -> dict[str, Any]:
    """The browser's view of a situation. Also what a saved place is compared against."""

    def near(n: Any) -> dict[str, Any]:
        r = n.record
        return {
            "ref": r.ref, "name": r.name, "status": r.status, "km": round(n.km, 1),
            "size": advice.hectares(r.size_ha) if r.layer is Layer.FIRES else None,
            "issuer": r.issuer, "url": r.url,
        }

    return {
        "place": {"label": s.place.label, "lat": s.place.lat, "lon": s.place.lon, "exact": s.place.exact},
        "level": s.level.value,
        "headline": advice.headline(s),
        **advice.brief(s),
        "notices": advice.notices(s),
        "radius_km": s.radius_km,
        "as_of": s.snapshot.taken_at.isoformat(), "as_of_text": advice.when(s.snapshot.taken_at),
        "gaps": s.gaps,
        "fires": [near(n) for n in s.fires],
        "evacuations": [near(n) for n in s.evacuations],
    }
