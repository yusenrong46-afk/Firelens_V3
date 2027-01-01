"""The core judgement, with no model involved: what do official records say about a point?"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum

from pyproj import CRS, Transformer
from shapely import transform
from shapely.geometry import Point
from shapely.geometry.base import BaseGeometry

from .domain import Layer, LayerState, Place, Record, Snapshot

RADIUS_KM = 50.0  # how far a place is checked unless asked otherwise
EVAC_NEARBY_KM = 15.0


class Level(StrEnum):
    ORDER = "inside_order"
    ALERT = "inside_alert"
    UNKNOWN = "unknown"  # an order here could have been missed: say so before anything else
    EVAC_NEARBY = "evacuation_nearby"
    FIRE_NEARBY = "fire_nearby"
    NOTHING_FOUND = "nothing_found"


URGENT = (Level.ORDER, Level.ALERT, Level.UNKNOWN)  # most serious first; code states these above the model's words


@dataclass(frozen=True)
class Near:
    record: Record
    km: float  # 0 when the point is inside the record's area
    from_perimeter: bool = False


@dataclass(frozen=True)
class Situation:
    place: Place
    radius_km: float
    level: Level
    evacuations: tuple[Near, ...]
    fires: tuple[Near, ...]
    snapshot: Snapshot
    evacuations_unknown: bool = False  # the layer is missing, or a record here or nearby could not be read
    gaps: dict[Layer, str] = field(default_factory=dict)  # layers this check could not read, or not read in full

    @property
    def at(self) -> str:
        """Names this check: the same place within another distance has other counts."""
        return self.place.key if self.radius_km == RADIUS_KM else f"{self.place.key}-{self.radius_km:g}km"

    @property
    def inside(self) -> tuple[Near, ...]:
        return tuple(n for n in self.evacuations if n.km == 0)


def ruler(place: Place) -> Callable[[BaseGeometry], float]:
    """Measures km to the nearest edge, on a projection centred on the place. Costly to make, cheap to use."""
    local = CRS.from_proj4(f"+proj=aeqd +lat_0={place.lat} +lon_0={place.lon} +ellps=WGS84 +units=m")
    to_local = Transformer.from_crs("EPSG:4326", local, always_xy=True).transform
    here = Point(0, 0)
    return lambda geometry: transform(geometry, to_local, interleaved=False).distance(here) / 1000


def assess(snapshot: Snapshot, place: Place, radius_km: float = RADIUS_KM) -> Situation:
    """Never looks closer than an evacuation area counts as nearby: a small radius must not hide an order."""
    radius_km = max(radius_km, EVAC_NEARBY_KM)
    km_to = ruler(place)
    perimeters = {r.fire_number: r for r in snapshot.records(Layer.PERIMETERS)}
    fires: list[Near] = []
    for fire in snapshot.records(Layer.FIRES):
        perimeter = perimeters.get(fire.fire_number)
        km = km_to(fire.geometry)
        near = Near(fire, km)
        if perimeter is not None:
            edge = km_to(perimeter.geometry)
            if edge < km:
                near = Near(fire, edge, from_perimeter=True)
        if near.km <= radius_km:
            fires.append(near)
    evacuations = [
        near
        for r in snapshot.records(Layer.EVACUATIONS)
        if (near := Near(r, km_to(r.geometry))).km <= radius_km
    ]
    fires.sort(key=lambda n: n.km)
    evacuations.sort(key=lambda n: (n.km, n.record.status != "Order"))

    layer = snapshot.layers[Layer.EVACUATIONS]
    unknown = layer.state is LayerState.UNAVAILABLE or any(g is None or km_to(g) <= EVAC_NEARBY_KM for g in layer.unread)
    gaps = {
        name: "unavailable" if view.state is LayerState.UNAVAILABLE else "unreadable"
        for name, view in snapshot.layers.items()
        if view.state is LayerState.UNAVAILABLE or any(g is None or km_to(g) <= radius_km for g in view.unread)
    }
    inside = {n.record.status for n in evacuations if n.km == 0}
    if "Order" in inside:
        level = Level.ORDER
    elif "Alert" in inside:
        level = Level.ALERT
    elif unknown:
        level = Level.UNKNOWN
    elif any(n.km <= EVAC_NEARBY_KM for n in evacuations):
        level = Level.EVAC_NEARBY
    elif fires or evacuations:
        level = Level.FIRE_NEARBY
    elif snapshot.layers[Layer.FIRES].state is LayerState.UNAVAILABLE:
        level = Level.UNKNOWN
    else:
        level = Level.NOTHING_FOUND
    return Situation(place, radius_km, level, tuple(evacuations), tuple(fires), snapshot, unknown, gaps)
