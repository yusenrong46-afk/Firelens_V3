"""The safety-critical judgement, checked against an independent calculation."""

from __future__ import annotations

import json
import math
import random
from dataclasses import replace

import pytest
from conftest import load
from firelens import advice
from firelens.domain import Layer, LayerState, Place
from firelens.places import Places
from firelens.situation import Level, assess, ruler
from firelens.tools import situation_json
from shapely.geometry import Point

KNOWN = Places(None)._known


def haversine(a: Place, lat: float, lon: float) -> float:
    p1, p2 = math.radians(a.lat), math.radians(lat)
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon - a.lon) / 2) ** 2
    return 2 * 6371.0088 * math.asin(math.sqrt(h))


def ray_cast(lat: float, lon: float, ring: list[tuple[float, float]]) -> bool:
    inside = False
    for (x1, y1), (x2, y2) in zip(ring, ring[1:], strict=False):
        if (y1 > lat) != (y2 > lat) and lon < (x2 - x1) * (lat - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


def test_distance_matches_haversine() -> None:
    rng = random.Random(7)
    for _ in range(200):
        a = Place("a", rng.uniform(48, 60), rng.uniform(-135, -115), True)
        lat, lon = a.lat + rng.uniform(-1.5, 1.5), a.lon + rng.uniform(-2, 2)
        assert ruler(a)(Point(lon, lat)) == pytest.approx(haversine(a, lat, lon), rel=0.006, abs=0.01)


def test_level_matches_ray_casting_on_random_pins(drill) -> None:
    rng = random.Random(11)
    levels = set()
    for _ in range(600):
        pin = Place("pin", rng.uniform(49.70, 49.93), rng.uniform(-119.85, -119.5), True)
        inside = {
            r.status for r in drill.records(Layer.EVACUATIONS)
            if ray_cast(pin.lat, pin.lon, list(r.geometry.exterior.coords))
        }
        level = assess(drill, pin).level
        levels.add(level)
        want = Level.ORDER if "Order" in inside else Level.ALERT if "Alert" in inside else None
        assert (level == want) if want else level not in (Level.ORDER, Level.ALERT)
    assert {Level.ORDER, Level.ALERT, Level.EVAC_NEARBY} <= levels


@pytest.mark.parametrize(
    ("place", "level"),
    [("peachland", Level.ORDER), ("west kelowna", Level.ALERT), ("kelowna", Level.EVAC_NEARBY),
     ("kamloops", Level.FIRE_NEARBY), ("tofino", Level.NOTHING_FOUND)],
)
def test_expected_levels(drill, place: str, level: Level) -> None:
    assert assess(drill, KNOWN[place]).level is level


def test_a_small_radius_never_hides_a_nearby_evacuation_area(drill) -> None:
    rng, near = random.Random(3), 0
    for _ in range(300):
        pin = Place("pin", rng.uniform(49.5, 50.1), rng.uniform(-120.3, -119.2), True)
        usual, close = assess(drill, pin), assess(drill, pin, 5)
        if usual.level in (Level.ORDER, Level.ALERT, Level.EVAC_NEARBY):
            near += 1
            assert close.level is usual.level and close.evacuations
        assert f"within {close.radius_km:.0f} km" in advice.headline(replace(close, level=Level.NOTHING_FOUND))
        assert close.radius_km == 15
    assert near > 50


def test_missing_evacuation_layer_is_unknown_never_clear() -> None:
    down = load("drill-evac-down")
    for place in KNOWN.values():
        s = assess(down, place)
        assert s.level is Level.UNKNOWN
        assert any("Missing records do not mean" in n for n in advice.notices(s))


def test_an_unreadable_evacuation_record_is_unknown_near_it_and_everywhere_when_it_has_no_place(drill) -> None:
    for name, level in (("peachland", Level.UNKNOWN), ("west kelowna", Level.ALERT), ("tofino", Level.NOTHING_FOUND)):
        s = assess(load("drill-evac-unreadable"), KNOWN[name])
        assert s.level is level and "1 evacuation record(s) could not be read and are not shown." in advice.notices(s)
        if level is Level.UNKNOWN:
            assert advice.brief(s)["status"] == "Order or alert unknown" and advice.brief(s)["act"] == "Check EmergencyInfoBC."
    view = replace(drill.layers[Layer.EVACUATIONS], unread=(None,))
    lost = replace(drill, layers={**drill.layers, Layer.EVACUATIONS: view})
    assert {assess(lost, KNOWN[n]).level for n in ("kelowna", "kamloops", "tofino")} == {Level.UNKNOWN}
    assert assess(lost, KNOWN["peachland"]).level is Level.ORDER


def test_a_check_says_what_it_could_not_read(drill) -> None:
    """A browser compares two checks of a place. Without this, a layer that is down looks like fires that are out."""
    def gaps(snapshot, name: str, *radius: float) -> dict[str, str]:
        return json.loads(json.dumps(situation_json(assess(snapshot, KNOWN[name], *radius))))["gaps"]

    assert gaps(drill, "kelowna") == {}
    assert gaps(load("drill-evac-down"), "tofino") == {"evacuations": "unavailable"}
    assert gaps(load("drill-evac-unreadable"), "west kelowna") == {"evacuations": "unreadable"}
    assert gaps(load("drill-evac-unreadable"), "tofino") == {}  # it is known to be nowhere near


def test_the_brief_never_turns_missing_records_into_nothing_found(drill) -> None:
    place = KNOWN["peachland"]
    assert advice.brief(assess(drill, place)) == {
        "status": "Evacuation order", "act": "Leave now.",
        "covering": "An evacuation order from Drill Regional District covers the centre of Peachland.", "nearest": "Drill Ridge, 6.6 km"}
    quiet = KNOWN["tofino"]
    assert advice.brief(assess(drill, quiet))["nearest"] == "No fire found within 50 km"
    for layer, field in ((Layer.EVACUATIONS, "status"), (Layer.FIRES, "nearest")):
        layers = {**drill.layers, layer: replace(drill.layers[layer], state=LayerState.UNAVAILABLE, records=())}
        said = advice.brief(assess(replace(drill, layers=layers), quiet))
        assert said["act"] == "Check EmergencyInfoBC."
        assert " found" not in said["status"] and ("found" not in said[field]), said


def test_only_wildfire_orders_are_claimed_to_be_checked(drill) -> None:
    """The publisher's layer also holds flood and landslide orders, which FireLens does not read."""
    for name, place in KNOWN.items():
        s = assess(drill, place)
        if s.level in (Level.ORDER, Level.ALERT):
            continue
        said = f"{advice.brief(s)['status']} {advice.headline(s)}"
        assert "No order" not in said and "No mapped evacuation" not in said, name
        assert any("floods" in n and "EmergencyInfoBC" in n for n in advice.notices(s)), name


def test_order_wins_over_alert_and_plan_starts_with_leaving(drill) -> None:
    s = assess(drill, KNOWN["peachland"])
    steps = advice.plan(s, ["mobility", "pets"])
    assert steps[0].id == "leave" and "Leave now" in advice.headline(s).replace("leave now", "Leave now")
    assert [x.id for x in steps if x.id.startswith("need")] == ["need-pets", "need-mobility"]
    assert steps[0].when == "now"


def test_every_level_and_need_has_wording() -> None:
    for name in ("drill", "drill-later", "drill-evac-down", "drill-evac-unreadable", "drill-quiet"):
        for place in KNOWN.values():
            s = assess(load(name) if place.label == "Kelowna" else SNAP[name], place)
            assert advice.headline(s) and advice.plan(s, advice.NEEDS)
            text = advice.message(s)
            assert text.startswith("DRILL, NOT REAL:") and "emergencyinfobc" in text


SNAP = {n: load(n) for n in ("drill", "drill-later", "drill-evac-down", "drill-evac-unreadable", "drill-quiet")}


def test_no_vehicle_plan_never_mentions_your_vehicle(drill) -> None:
    for place in ("peachland", "west kelowna", "kelowna", "tofino"):
        steps = advice.plan(assess(drill, KNOWN[place]), ["no_vehicle"])
        assert not any("your vehicle" in s.text for s in steps)
        assert any(s.id == "need-no_vehicle" for s in steps)
