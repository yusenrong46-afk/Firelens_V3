"""What FireLens knows about: official records, and how trustworthy each layer is now."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from shapely.geometry.base import BaseGeometry


class Layer(StrEnum):
    FIRES = "fires"
    PERIMETERS = "perimeters"
    EVACUATIONS = "evacuations"


class LayerState(StrEnum):
    OK = "ok"
    STALE = "stale"  # last good copy, refresh failed
    UNAVAILABLE = "unavailable"  # nothing usable: never the same as "no records"


@dataclass(frozen=True)
class Record:
    ref: str  # "fire:K51490", "perimeter:K51490", "evac:104"
    layer: Layer
    name: str
    status: str
    geometry: BaseGeometry
    url: str
    size_ha: float | None = None
    updated_at: datetime | None = None
    issuer: str | None = None
    fire_number: str | None = None
    fire_of_note: bool = False


@dataclass(frozen=True)
class LayerView:
    state: LayerState
    records: tuple[Record, ...] = ()
    retrieved_at: datetime | None = None
    unread: tuple[BaseGeometry | None, ...] = ()  # where each record that could not be read is, if even that is known

    @property
    def skipped(self) -> int:
        return len(self.unread)


@dataclass(frozen=True)
class Snapshot:
    source: str  # "live" or a drill name
    taken_at: datetime
    layers: dict[Layer, LayerView]

    def records(self, layer: Layer) -> tuple[Record, ...]:
        return self.layers[layer].records

    def missing(self) -> list[Layer]:
        return [k for k, v in self.layers.items() if v.state is LayerState.UNAVAILABLE]

    def find(self, ref: str) -> Record | None:
        return next((r for v in self.layers.values() for r in v.records if r.ref == ref), None)


@dataclass(frozen=True)
class Place:
    label: str
    lat: float
    lon: float
    exact: bool  # a pin or civic address, rather than the centre of a community

    @property
    def key(self) -> str:
        return "-".join("".join(c if c.isalnum() else " " for c in self.label.lower()).split())
