"""Fixed wording. Everything here is written by FireLens and selected by code.

Safety-critical sentences live in this file so they can be read, reviewed and tested in one
place. The model never writes them. Steps are general preparation in our own words, with a
link to the official source for each topic.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import asdict, dataclass, replace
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


def _spot(s: Situation) -> str:
    return s.place.label if s.place.exact else f"the centre of {s.place.label}"


def covering(s: Situation) -> str:
    """Whose order or alert covers the place. Empty when none does."""
    if s.level not in (Level.ORDER, Level.ALERT):
        return ""
    at = _spot(s)
    status = "Order" if s.level is Level.ORDER else "Alert"
    who = " and ".join(sorted({n.record.issuer or "the local authority" for n in s.inside if n.record.status == status}))
    return f"An evacuation {status.lower()} from {who} covers {at}."


def headline(s: Situation) -> str:
    at = _spot(s)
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


Action = Literal["open", "call", "plan", "message", "save"]


@dataclass(frozen=True)
class Suggestion:
    """A next step FireLens offers unasked. Its words are fixed here; a model may only choose among ids."""

    id: str
    text: str
    action: Action  # what a tap does. Nothing is built, sent or saved without one
    label: str  # the words on its button
    levels: frozenset[Level] = frozenset()  # where it may be offered
    gaps: frozenset[Layer] = frozenset()  # or offered when one of these could not be read in full
    needs: tuple[Need, ...] = ()  # ticked in the checklist it opens
    link: str = ""  # an official page. Empty: the page of the record behind it
    why: str = ""  # the record behind it, filled in for one place
    ref: str | None = None

    @property
    def first(self) -> bool:
        """An order, and records that could not be read, come before anything that is chosen."""
        return bool(self.gaps) or Level.ORDER in self.levels


_NOT_ORDER = frozenset(Level) - {Level.ORDER}
_NEARBY = frozenset({Level.EVAC_NEARBY, Level.FIRE_NEARBY})

# In the fixed order: what matters most comes first.
SUGGESTIONS = (
    Suggestion("leave", "Leave now, using the route your local authority gives.", "open", "Official notice",
               frozenset({Level.ORDER})),
    Suggestion("help", "If you cannot leave without help, call 911 now and say so.", "call", "Call 911",
               frozenset({Level.ORDER})),
    Suggestion("check-orders", "Check EmergencyInfoBC for orders and alerts now.", "open", "EmergencyInfoBC",
               gaps=frozenset({Layer.EVACUATIONS}), link=EMERGENCY_INFO),
    Suggestion("check-fires", "Check the BC Wildfire Service map for fires now.", "open", "Official fire map",
               gaps=frozenset({Layer.FIRES, Layer.PERIMETERS}), link=WILDFIRE_MAP),
    Suggestion("ready", "Get ready to leave at short notice. You do not have to wait for an order.", "plan", "Build checklist",
               frozenset({Level.ALERT})),
    Suggestion("watch", "Check for an order often, and keep your phone on overnight.", "open", "EmergencyInfoBC",
               frozenset({Level.ALERT}), link=EMERGENCY_INFO),
    Suggestion("area", "Evacuation areas can change quickly. Check for a new order or alert often.", "open", "EmergencyInfoBC",
               frozenset({Level.EVAC_NEARBY}), link=EMERGENCY_INFO),
    Suggestion("pack", "Pack a grab-and-go bag now: ID, medication, clothes, water, chargers, key documents.", "plan", "Build checklist",
               _NOT_ORDER - {Level.ALERT}),
    Suggestion("save", "Save this place to see what changed when you next open FireLens. It does not send alerts.", "save", "Save",
               _NEARBY | {Level.NOTHING_FOUND}),
    Suggestion("tell", "Tell family or neighbours what official records show.", "message", "Draft message",
               _NEARBY | {Level.ALERT}),
    Suggestion("ride", "If anyone with you needs help to leave, or has no ride, arrange it now.", "plan", "Build checklist",
               _NOT_ORDER, needs=("mobility", "no_vehicle")),
    Suggestion("animals", "If you have pets or livestock, line up carriers, transport and a place that takes them now.", "plan", "Build checklist",
               _NOT_ORDER, needs=("pets", "livestock")),
)


def suggestions(s: Situation, have: Iterable[str] = ()) -> list[Suggestion]:
    """Every suggestion that fits this place and person, in the fixed order. `have`: actions already done for it."""
    have = set(have)
    out = []
    for x in SUGGESTIONS:
        fits = s.level in x.levels or (s.level is not Level.ORDER and not x.gaps.isdisjoint(s.gaps))
        # A message passes on what was found, and a saved place is compared with it: both need every record.
        partial = x.action in ("message", "save") and s.gaps
        if fits and not partial and x.action not in have:
            out.append(_grounded(x, s))
    return out


def _grounded(x: Suggestion, s: Situation) -> Suggestion:
    """With the record behind it. Where records are missing, that is said instead of what was not found."""
    near = None
    if x.gaps:
        why = _missing(s, x.gaps)
    elif s.level in (Level.ORDER, Level.ALERT):
        status = "Order" if s.level is Level.ORDER else "Alert"
        near = next(n for n in s.inside if n.record.status == status)
        why = covering(s)
    elif s.level is Level.EVAC_NEARBY or (s.level is Level.FIRE_NEARBY and not s.fires):
        near = s.evacuations[0]
        who = near.record.issuer or "the local authority"
        why = f"An evacuation {near.record.status.lower()} from {who} is {km(near.km)} from {_spot(s)}."
    elif s.level is Level.FIRE_NEARBY:
        near = s.fires[0]
        edge = ", from its mapped edge" if near.from_perimeter else ""
        why = f"{near.record.name} ({near.record.status}) is {km(near.km)} from {_spot(s)}{edge}."
    else:
        loaded = min((v.retrieved_at for v in s.snapshot.layers.values() if v.retrieved_at), default=None)
        why = _missing(s, Layer) or f"Based on official wildfire records for {_spot(s)}, loaded {when(loaded)}."
    record = near.record if near else None
    return replace(x, why=why, ref=record.ref if record else None, link=x.link or (record.url if record else PREPARED))


def _missing(s: Situation, layers: Iterable[Layer]) -> str:
    """What could not be read, and what may therefore be missing. Empty when nothing was."""
    about = {
        Layer.EVACUATIONS: ("evacuation", f"so an order or alert for {_spot(s)} could be missing"),
        Layer.FIRES: ("wildfire", f"so a fire near {_spot(s)} could be missing"),
        Layer.PERIMETERS: ("fire perimeter", "so a fire could be closer than shown"),
    }
    layers = set(layers)
    for layer, (name, so) in about.items():  # the most serious one
        if layer in layers and layer in s.gaps:
            if s.gaps[layer] == "unavailable":
                return f"{name.capitalize()} records could not be loaded, {so}."
            return f"Some {name} records could not be read, {so}."
    return ""


def suggestion_json(x: Suggestion) -> dict[str, Any]:
    return {k: getattr(x, k) for k in ("id", "text", "why", "ref", "action", "label", "link")} | {"needs": list(x.needs)}
