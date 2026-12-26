"""The eight things the agent can do. Each does one job a person would recognise.

Tools return compact JSON to the model and, separately, `ui` events to the browser. Bad input
returns an error that says how to fix it; it never raises into the agent loop.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from . import advice
from .domain import Layer, Place, Snapshot
from .ledger import Ledger
from .places import PlaceNotFound, Places
from .situation import Situation, assess


class Args(BaseModel):
    model_config = ConfigDict(extra="forbid")


PLACE = "A community or address in B.C., the name of a saved place, or 'pin' for the user's map pin."


class CheckPlace(Args):
    """Check official fires and evacuation areas around one place. Start here for any question about somewhere specific. Call once per place; places can be checked in parallel."""

    place: str = Field(description=PLACE, min_length=1, max_length=120)
    radius_km: float = Field(50, ge=5, le=200)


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


class Explain(Args):
    """Get FireLens's reviewed explanation of a term or topic, with its official link. Use this instead of your own knowledge."""

    topic: advice.Topic


@dataclass
class Context:
    snapshot: Snapshot
    places: Places
    ledger: Ledger
    named: dict[str, Place] = field(default_factory=dict)  # "pin" and saved places
    ui: list[dict[str, Any]] = field(default_factory=list)
    focus: Situation | None = None  # the most serious place looked at this turn

    async def situation(self, place: str, radius_km: float = 50) -> Situation:
        found = self.named.get(place.strip().lower()) or await self.places.resolve(place)
        s = assess(self.snapshot, found, radius_km)
        order = ["inside_order", "inside_alert", "unknown"]
        rank = order.index(s.level) if s.level in order else len(order)
        old = order.index(self.focus.level) if self.focus and self.focus.level in order else len(order)
        if self.focus is None or rank <= old:
            self.focus = s
        return s


async def _check(a: CheckPlace, c: Context) -> dict[str, Any]:
    s = await c.situation(a.place, a.radius_km)
    c.ui.append({"type": "situation", "situation": situation_json(s)})
    return c.ledger.add_situation(s)


async def _fires(a: FindFires, c: Context) -> dict[str, Any]:
    if Layer.FIRES in c.snapshot.missing():
        return {"error": "Fire records are unavailable right now. Say so; do not say there are none."}
    rows = [r for r in c.snapshot.records(Layer.FIRES) if a.status in ("any", r.status)]
    rows.sort(key=lambda r: (a.sort == "fires_of_note" and not r.fire_of_note, -(r.size_ha or 0)))
    c.ledger.facts["count.fires@bc"] = str(len(rows))
    return {"at": "bc", "total": len(rows), "fires": [c.ledger.add_record(r) for r in rows[: a.limit]]}


async def _evacuations(a: FindEvacuations, c: Context) -> dict[str, Any]:
    if Layer.EVACUATIONS in c.snapshot.missing():
        return {"error": "Evacuation records are unavailable right now. Say so; do not say there are none."}
    rows = [r for r in c.snapshot.records(Layer.EVACUATIONS) if a.status in ("any", r.status)]
    c.ledger.facts["count.evacuations@bc"] = str(len(rows))
    return {"at": "bc", "total": len(rows), "evacuations": [c.ledger.add_record(r) for r in rows[:20]]}


async def _show(a: ShowOnMap, c: Context) -> dict[str, Any]:
    unknown = [r for r in a.refs if r not in c.ledger.records]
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
        "note": "Saved only if the user confirms. It shows changes when they open FireLens; it does not send alerts.",
    }


async def _explain(a: Explain, c: Context) -> dict[str, Any]:
    text, link = advice.EXPLAIN[a.topic]
    c.ledger.explained = True
    c.ui.append({"type": "source", "topic": a.topic, "text": text, "link": link})
    return {"text": text, "link": link}


Handler = Callable[[Any, Context], Awaitable[dict[str, Any]]]
TOOLS: dict[str, tuple[type[Args], Handler]] = {
    "check_place": (CheckPlace, _check),
    "find_fires": (FindFires, _fires),
    "find_evacuations": (FindEvacuations, _evacuations),
    "show_on_map": (ShowOnMap, _show),
    "make_plan": (MakePlan, _plan),
    "draft_message": (DraftMessage, _message),
    "watch_place": (WatchPlace, _watch),
    "explain": (Explain, _explain),
}


def spec(name: str, args: type[BaseModel]) -> dict[str, Any]:
    schema = args.model_json_schema()
    description = schema.pop("description")
    schema.pop("title", None)
    for prop in schema["properties"].values():
        prop.pop("title", None)
    return {"type": "function", "function": {"name": name, "description": description, "parameters": schema}}


SPECS = [spec(name, args) for name, (args, _) in TOOLS.items()]


async def run(name: str, raw: str, c: Context) -> dict[str, Any]:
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
        "notices": advice.notices(s),
        "radius_km": s.radius_km,
        "as_of": s.snapshot.taken_at.isoformat(),
        "fires": [near(n) for n in s.fires],
        "evacuations": [near(n) for n in s.evacuations],
    }
