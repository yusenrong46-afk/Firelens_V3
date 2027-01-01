"""Write the invented drill scenarios. `python evals/make_drills.py`

Every fire and evacuation here is made up. Places are real so the map is usable.
Features use the publisher's field names so drills go through the live parser.
"""

from __future__ import annotations

import copy
import json
import random
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

OUT = Path(__file__).resolve().parents[1] / "server" / "firelens" / "data"
URL = "https://wildfiresituation.nrs.gov.bc.ca/map"


def ms(text: str) -> int:
    return int(datetime.fromisoformat(text).replace(tzinfo=UTC).timestamp() * 1000)


def fire(number: str, name: str, status: str, ha: float, lat: float, lon: float, note: str = "N") -> dict[str, Any]:
    return {"type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]}, "properties": {
        "FIRE_NUMBER": number, "INCIDENT_NAME": name, "GEOGRAPHIC_DESCRIPTION": name, "FIRE_STATUS": status,
        "CURRENT_SIZE": ha, "FIRE_URL": URL, "FIRE_OF_NOTE_IND": note}}


def ring(points: list[tuple[float, float]]) -> dict[str, Any]:
    return {"type": "Polygon", "coordinates": [[[lon, lat] for lat, lon in [*points, points[0]]]]}


# One seed per shape, chosen so that every community keeps the status and the distances it had when
# these were straight-edged boxes.
SEEDS: dict[str | int, int] = {"D00001": 781, "D00004": 21, 901: 654, 902: 109, 903: 293}


def natural(corners: list[tuple[float, float]], seed: int, depth: int, rough: float) -> list[tuple[float, float]]:
    """The corners, with each edge broken up by midpoint displacement: invented, but shaped like
    country rather than a box. The same seed draws the same outline every time."""
    rng = random.Random(seed)
    outline: list[tuple[float, float]] = []
    for start, end in zip(corners, [*corners[1:], corners[0]], strict=True):
        edge = [start, end]
        for _ in range(depth):
            finer = [edge[0]]
            for (lat1, lon1), (lat2, lon2) in zip(edge, edge[1:], strict=False):
                off = rng.uniform(-rough, rough)  # sideways, as a share of the segment's length
                finer += [((lat1 + lat2) / 2 + (lon2 - lon1) * off, (lon1 + lon2) / 2 - (lat2 - lat1) * off), (lat2, lon2)]
            edge = finer
        outline += edge[:-1]
    return [(round(lat, 5), round(lon, 5)) for lat, lon in outline]


def perimeter(number: str, status: str, ha: float, points: list[tuple[float, float]], when: str) -> dict[str, Any]:
    edges = natural(points, SEEDS[number], depth=5, rough=0.24)  # a burn edge is ragged
    return {"type": "Feature", "geometry": ring(edges), "properties": {
        "FIRE_NUMBER": number, "FIRE_STATUS": status, "FIRE_SIZE_HECTARES": ha, "FIRE_URL": URL, "TRACK_DATE": ms(when)}}


def evac(i: int, event: str, status: str, issuer: str, points: list[tuple[float, float]], when: str) -> dict[str, Any]:
    edges = natural(points, SEEDS[i], depth=4, rough=0.22)  # an area drawn by people is coarser
    return {"type": "Feature", "geometry": ring(edges), "properties": {
        "EMRG_OAA_SYSID": i, "EVENT_NAME": event, "ORDER_ALERT_NAME": event, "ORDER_ALERT_STATUS": status,
        "ISSUING_AGENCY": issuer, "DATE_MODIFIED": ms(when)}}


ORDER = [(49.80, -119.80), (49.80, -119.70), (49.74, -119.69), (49.73, -119.79)]
ALERT = [(49.90, -119.66), (49.90, -119.55), (49.82, -119.56), (49.81, -119.66)]
DRILL: dict[str, Any] = {
    "note": "INVENTED. Not wildfire information.",
    "now": "2026-08-14T17:00:00+00:00",
    "layers": {
        "fires": [
            fire("D00001", "Drill Ridge", "Out of Control", 4210.5, 49.835, -119.865, "Y"),
            fire("D00002", "Drill Lake", "Being Held", 312, 50.330, -119.480),
            fire("D00003", "Drill Creek", "Under Control", 12.5, 50.760, -120.420),
            fire("D00004", "Drill Pass", "Out of Control", 890, 52.260, -122.420, "Y"),
            fire("D00005", "Drill Flats", "Out of Control", 0.4, 53.700, -123.200),
        ],
        "perimeters": [
            perimeter("D00001", "Out of Control", 4180.2,
                      [(49.87, -119.92), (49.87, -119.82), (49.81, -119.81), (49.80, -119.90)], "2026-08-14T05:00"),
            perimeter("D00004", "Out of Control", 870,
                      [(52.275, -122.45), (52.275, -122.40), (52.245, -122.40), (52.245, -122.45)], "2026-08-13T21:00"),
        ],
        "evacuations": [
            evac(901, "Drill Ridge Wildfire", "Order", "Drill Regional District", ORDER, "2026-08-14T15:10"),
            evac(902, "Drill Ridge Wildfire", "Alert", "Drill Regional District", ALERT, "2026-08-14T15:10"),
            evac(903, "Drill Pass Wildfire", "Alert", "Drill Cariboo District",
                 [(52.29, -122.48), (52.29, -122.36), (52.22, -122.36), (52.22, -122.48)], "2026-08-13T22:30"),
        ],
    },
}


def later() -> dict[str, Any]:
    d = copy.deepcopy(DRILL)
    d["now"] = "2026-08-15T01:00:00+00:00"
    d["layers"]["fires"][0]["properties"]["CURRENT_SIZE"] = 6120
    d["layers"]["evacuations"][1]["properties"] |= {"ORDER_ALERT_STATUS": "Order", "DATE_MODIFIED": ms("2026-08-15T00:20")}
    return d


def evac_down() -> dict[str, Any]:
    d = copy.deepcopy(DRILL)
    d["layers"]["evacuations"] = None
    return d


def evac_unreadable() -> dict[str, Any]:
    d = copy.deepcopy(DRILL)
    d["layers"]["evacuations"][0]["properties"]["ORDER_ALERT_STATUS"] = None  # the order over Peachland
    return d


def quiet() -> dict[str, Any]:
    d = copy.deepcopy(DRILL)
    d["layers"] = {"fires": [], "perimeters": [], "evacuations": []}
    return d


if __name__ == "__main__":
    drills = {"drill": DRILL, "drill-later": later(), "drill-evac-down": evac_down(),
              "drill-evac-unreadable": evac_unreadable(), "drill-quiet": quiet()}
    for name, data in drills.items():
        (OUT / f"{name}.json").write_text(json.dumps(data, indent=1) + "\n")
