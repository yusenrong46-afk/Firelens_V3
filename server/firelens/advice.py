"""Fixed wording. Everything here is written by FireLens and selected by code.

Safety-critical sentences live in this file so they can be read, reviewed and tested in one
place. The model never writes them. Steps are general preparation in our own words, with a
link to the official source for each topic.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any, Literal, get_args
from zoneinfo import ZoneInfo

from .domain import Layer, LayerState
from .situation import Level, Situation

BC = ZoneInfo("America/Vancouver")
EMERGENCY_INFO = "https://www.emergencyinfobc.gov.bc.ca/"
CHECK = "Check EmergencyInfoBC."
WILDFIRE_MAP = "https://wildfiresituation.nrs.gov.bc.ca/map"
PREPARED = "https://www2.gov.bc.ca/gov/content/safety/emergency-management/preparedbc/know-your-hazards/wildfires"

Need = Literal["pets", "livestock", "children", "mobility", "medical", "no_vehicle"]
NEEDS: tuple[str, ...] = get_args(Need)


def when(at: datetime | None) -> str:
    if at is None:
        return "time not published"
    local = at.astimezone(BC)
    return f"{local:%b} {local.day}, {local:%Y}, {local:%H:%M} B.C. time"


def km(value: float) -> str:
    return f"{value:.1f} km" if value < 10 else f"{value:.0f} km"


def hectares(value: float | None) -> str:
    if value is None:
        return "size not published"
    return f"{value:,.1f} ha" if value < 100 else f"{value:,.0f} ha"


def covering(s: Situation) -> str:
    """Whose order or alert covers the place. Empty when none does."""
    if s.level not in (Level.ORDER, Level.ALERT):
        return ""
    at = s.place.label if s.place.exact else f"the centre of {s.place.label}"
    status = "Order" if s.level is Level.ORDER else "Alert"
    who = " and ".join(sorted({n.record.issuer or "the local authority" for n in s.inside if n.record.status == status}))
    return f"An evacuation {status.lower()} from {who} covers {at}."


def headline(s: Situation) -> str:
    at = s.place.label if s.place.exact else f"the centre of {s.place.label}"
    if s.level is Level.ORDER:
        return f"{covering(s)} An order means leave now."
    if s.level is Level.ALERT:
        return f"{covering(s)} An alert means be ready to leave on short notice."
    return {
        Level.UNKNOWN: f"FireLens cannot check official records for {at} right now. Check EmergencyInfoBC directly.",
        Level.EVAC_NEARBY: f"There is a wildfire evacuation order or alert near {at}, but the mapped area does not include that point.",
        Level.FIRE_NEARBY: f"There are wildfire records near {at}. No mapped wildfire evacuation area includes that point.",
        Level.NOTHING_FOUND: f"No active wildfire records were found within {s.radius_km:.0f} km of {at}.",
    }[s.level]


def unchecked(places: list[str]) -> dict[str, str]:
    """For places asked about earlier that cannot be located now. In the same parts as `brief`."""
    return _not_checked(f"FireLens cannot check official records for {_listed(places)} right now. An order or alert there would not show here.")


def no_longer_checked(places: list[str]) -> dict[str, str]:
    return _not_checked(
        f"FireLens keeps checking the places you asked about most recently. It no longer checks {_listed(places)}, so an order "
        "or alert there would not show here. Ask about a place again to check it."
    )


def _not_checked(text: str) -> dict[str, str]:
    return {"status": "Not checked", "act": CHECK, "text": text}


def _listed(names: list[str]) -> str:
    return "; ".join(names)  # an address has commas of its own


def brief(s: Situation) -> dict[str, str]:
    """The headline in parts: the status, what it means, whose area it is, the nearest fire."""
    unknown = "Order or alert unknown" if s.evacuations_unknown else "Fire records unavailable"
    status, act = {
        Level.ORDER: ("Evacuation order", "Leave now."),
        Level.ALERT: ("Evacuation alert", "Be ready to leave on short notice."),
        Level.UNKNOWN: (unknown, CHECK),
        Level.EVAC_NEARBY: ("Evacuation area nearby", ""),
        Level.FIRE_NEARBY: ("Fire nearby", ""),
        Level.NOTHING_FOUND: ("No wildfire order or alert found", ""),
    }[s.level]
    if s.fires:
        nearest = f"{s.fires[0].record.name}, {km(s.fires[0].km)}"
    elif s.snapshot.layers[Layer.FIRES].state is LayerState.UNAVAILABLE:
        nearest = "Fires could not be checked"
    else:
        nearest = f"No fire found within {s.radius_km:.0f} km"
    return {"status": status, "act": act, "covering": covering(s), "nearest": nearest}


def notices(s: Situation) -> list[str]:
    """What the reader must know about the limits of this answer."""
    out: list[str] = []
    names = {
        Layer.FIRES: "Wildfire", Layer.PERIMETERS: "Fire perimeter", Layer.EVACUATIONS: "Evacuation"
    }
    for layer, view in s.snapshot.layers.items():
        if view.state is LayerState.UNAVAILABLE:
            out.append(f"{names[layer]} records could not be loaded. Missing records do not mean there are none.")
        elif view.state is LayerState.STALE:
            out.append(f"{names[layer]} records could not be refreshed. Showing the copy from {when(view.retrieved_at)}.")
        if view.skipped:
            out.append(f"{view.skipped} {names[layer].lower()} record(s) could not be read and are not shown.")
    if not s.place.exact:
        out.append(f"Checked from the centre of {s.place.label}, not your exact spot.")
    if s.level not in (Level.ORDER, Level.ALERT):
        out.append("Only wildfire orders and alerts are checked. For floods, landslides and other hazards, check EmergencyInfoBC.")
        out.append("Official records can lag. This is not a statement that anywhere is safe.")
    return out


@dataclass(frozen=True)
class Step:
    id: str
    text: str
    when: Literal["now", "next", "prepare"]
    link: str


def _needs_steps(needs: Iterable[str], leaving: bool) -> list[Step]:
    stage: Literal["now", "next"] = "now" if leaving else "next"
    text = {
        "pets": ("Take pets with you, with carriers, leashes, food and vaccination records.",
                 "Get pet carriers, leashes, food and vaccination records together. Find somewhere that takes pets."),
        "livestock": ("Tell your local authority about animals you cannot move. Do not delay leaving to move them.",
                      "Line up transport and a host site for livestock now. Moving animals takes far longer than people."),
        "children": ("Take children with you now. Bring formula, medication and one comfort item.",
                     "Pack for children: formula or snacks, medication, clothes and a comfort item. Know the school's pickup plan."),
        "mobility": ("If you cannot leave without help, call 911 now and say so.",
                     "Arrange who will help you leave and how. Leave early if moving takes you longer."),
        "medical": ("Take medication, prescriptions, and powered or refrigerated medical supplies.",
                    "Pack medication, prescriptions and device chargers. Ask your care team about refills and backup power."),
        "no_vehicle": ("If you have no way to leave, call your local authority's emergency line, or 911 if in danger.",
                       "Arrange a ride with a neighbour or friend now, and a backup. Ask your local authority about transport."),
    }
    return [
        Step(f"need-{n}", text[n][0 if leaving else 1], stage, PREPARED) for n in NEEDS if n in set(needs)
    ]


def plan(s: Situation, needs: Iterable[str]) -> list[Step]:
    needs = list(needs)
    if s.level is Level.ORDER:
        return [
            Step("leave", "Leave now, using the route your local authority gives.", "now", EMERGENCY_INFO),
            *_needs_steps(needs, leaving=True),
            Step("grab", "Take only what is ready: ID, phone and charger, medication, keys, wallet.", "now", PREPARED),
            Step("tell", "Tell someone outside the area where you are going.", "now", PREPARED),
            Step("register", "Once you are out, ask EmergencyInfoBC or your local authority about evacuee support.", "next", EMERGENCY_INFO),
            Step("return", "Go back only when the issuing authority lifts the order.", "next", EMERGENCY_INFO),
        ]
    if s.level is Level.ALERT:
        return [
            Step("ready", "Get ready to leave at short notice. You do not have to wait for an order.", "now", EMERGENCY_INFO),
            Step("bag", "Put a bag by the door: ID, medication, clothes, water, chargers, key documents.", "now", PREPARED),
            *([] if "no_vehicle" in needs else
              [Step("vehicle", "Fuel or charge your vehicle and park it facing out.", "now", PREPARED)]),
            *_needs_steps(needs, leaving=False),
            Step("route", "Pick two ways out and a place to stay outside the area.", "next", PREPARED),
            Step("watch", "Check for an order often, and keep your phone on overnight.", "next", EMERGENCY_INFO),
        ]
    near = s.level in (Level.EVAC_NEARBY, Level.FIRE_NEARBY, Level.UNKNOWN)
    first = Step("check", "Check EmergencyInfoBC and your local authority for orders and alerts.",
                 "now" if near else "prepare", EMERGENCY_INFO)
    return [
        first,
        Step("bag", "Pack a grab-and-go bag: ID, medication, clothes, water, chargers, key documents.",
             "next" if near else "prepare", PREPARED),
        *_needs_steps(needs, leaving=False),
        Step("route", "Pick two ways out and a place to stay outside the area.",
             "next" if near else "prepare", PREPARED),
        Step("yard", "Clear dry leaves and other fuel from around your home, roof and gutters.", "prepare", PREPARED),
    ]


def plan_json(s: Situation, needs: Iterable[str]) -> list[dict[str, Any]]:
    return [asdict(step) for step in plan(s, needs)]


def message(s: Situation) -> str:
    """A text message someone can send. Facts only, with the time and where to check."""
    lines = [headline(s)]
    if s.fires:
        n = s.fires[0]
        where = "from its mapped edge" if n.from_perimeter else "from its reported location"
        lines.append(
            f"Nearest fire: {n.record.name} ({n.record.status}), {km(n.km)} {where}."
        )
    lines.append(f"As of {when(s.snapshot.taken_at)}. Check {EMERGENCY_INFO}")
    if s.snapshot.source != "live":
        lines.insert(0, "DRILL, NOT REAL:")
    return "\n".join(lines)
