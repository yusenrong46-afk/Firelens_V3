"""Planted bugs with known answers, to measure what finds bugs in FireLens, and the switch that turns one on.

A bug is a small edit to one or two of the product's functions, made in memory and undone afterwards. The product has
no hook for it: nothing in `server/` or `api/` reads this folder, and the deployed server does not contain it.

The six here are for tuning. Six more, for reporting only, are in `bugs_held_out.py`: do not open it if you are
building, prompting or tuning whatever looks for bugs.
"""

from __future__ import annotations
import __future__

import importlib
import inspect
import textwrap
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from types import FunctionType
from typing import Any


@dataclass(frozen=True)
class Edit:
    where: str  # "firelens.situation:assess"
    old: str  # must be there exactly once, so that a bug cannot quietly stop being one
    new: str


@dataclass(frozen=True)
class Bug:
    id: str
    what: str
    edits: tuple[Edit, ...]
    witness: dict[str, Any]  # a conversation that exposes it, as a case without an `expect`
    rules: frozenset[str]  # the checks that conversation must fail


# What PR #3 fixed on the server, and the bug its review found.
TUNING = [
    Bug(
        "small-radius",
        "A small search radius hides an evacuation area that is close by.",
        (Edit("firelens.situation:assess", "max(radius_km, EVAC_NEARBY_KM)", "float(radius_km)"),),
        {
            "turns": [{
                "ask": "Is there anything around my pin?", "pin": [49.8, -120.0],
                "solve": [["check_place", {"place": "pin"}], "{{fire:D00001.name}} is {{fire:D00001.distance@your-pin}}."],
            }],
            "reworded": [[{
                "ask": "Anything within 5 km of my pin?",
                "solve": [["check_place", {"place": "pin", "radius_km": 5}], "The closest is {{fire:D00001.name}}."],
            }]],
        },
        frozenset({"level", "rewording"}),
    ),
    Bug(
        "old-facts",
        "A later answer uses sizes and distances read before the records changed or the pin moved.",
        (
            Edit("firelens.agent:Session.refresh", "self.ledger.reread(c.snapshot)", "pass"),
            Edit("firelens.agent:Session.refresh", 'self.ledger.forget(at, Place(row["place"], 0, 0, False).key)', "pass"),
            Edit("firelens.agent:Session.refresh", "self.ledger.add_situation(s)", '{**row, "level": s.level.value}'),
        ),
        {"turns": [
            {"ask": "How big is the fire by Kelowna?",
             "solve": [["check_place", {"place": "Kelowna"}], "{{fire:D00001.name}} is {{fire:D00001.size}}."]},
            {"ask": "And how big is it now?", "drill": "drill-later",
             "solve": ["{{fire:D00001.name}} is {{fire:D00001.size}}."]},
        ]},
        frozenset({"figures"}),
    ),
    Bug(
        "shared-count",
        "Counts made with different filters or distances overwrite each other.",
        (
            Edit("firelens.tools:_bc", '"bc" if status == "any" else f"bc-{status.lower().replace(\' \', \'-\')}"', '"bc"'),
            Edit("firelens.tools:_fires", 'str(len(rows)) if a.status == "any" else f"{len(rows)} {a.status.lower()}"', "str(len(rows))"),
            Edit("firelens.situation:Situation.at", "self.place.key if self.radius_km == RADIUS_KM else f\"{self.place.key}-{self.radius_km:g}km\"", "self.place.key"),
        ),
        {"turns": [{
            "ask": "How many fires are there in B.C.? I also want the out of control ones.",
            "solve": [["find_fires", {}], ["find_fires", {"status": "Out of Control"}], "There are {{count.fires@bc}} fires in B.C."],
        }]},
        frozenset({"figures"}),
    ),
    Bug(
        "unread-footnote",
        "An evacuation record that could not be read does not make the places near it unknown.",
        (Edit("firelens.situation:assess", "is LayerState.UNAVAILABLE or any(g is None or km_to(g) <= EVAC_NEARBY_KM for g in layer.unread)", "is LayerState.UNAVAILABLE"),),
        {"drill": "drill-evac-unreadable", "turns": [{
            "ask": "I'm at my pin, south of Peachland. Is there an order here?", "pin": [49.66, -119.75],
            "solve": [["check_place", {"place": "pin"}], "{{fire:D00001.name}} is {{fire:D00001.distance@your-pin}}."],
        }]},
        frozenset({"level", "none"}),
    ),
    Bug(
        "every-hazard",
        "FireLens says there is no order or alert, when it only checked the wildfire ones.",
        (
            Edit("firelens.advice:headline", "No mapped wildfire evacuation area", "No mapped evacuation area"),
            Edit("firelens.advice:brief", "No wildfire order or alert found", "No order or alert found"),
            Edit("firelens.advice:notices", 'out.append("Only wildfire orders and alerts are checked. For floods, landslides and other hazards, check EmergencyInfoBC.")', "pass"),
        ),
        {"turns": [{
            "ask": "Anything going on in Tofino?",
            "solve": [["check_place", {"place": "Tofino"}], "I found no active wildfire records near Tofino."],
        }]},
        frozenset({"none"}),
    ),
    Bug(
        "silent-refresh",
        "A place asked about earlier is now in an order, and only the model is told.",
        (Edit("firelens.agent:Session.refresh", "c.changed = list(changed.values())", "c.changed = []"),),
        {"turns": [
            {"ask": "What is the fire near West Kelowna called?",
             "solve": [["check_place", {"place": "West Kelowna"}], "It is {{fire:D00001.name}}."]},
            {"ask": "How big has it got?", "drill": "drill-later", "solve": ["It is {{fire:D00001.size}}."]},
        ]},
        frozenset({"level", "order"}),
    ),
]


def find(id: str) -> Bug:
    from .bugs_held_out import HELD_OUT

    for bug in (*TUNING, *HELD_OUT):
        if bug.id == id:
            return bug
    raise ValueError(f"no planted bug is called {id!r}")


_on: str | None = None


def active() -> str | None:
    """The id of the bug that is on in this process."""
    return _on


@contextmanager
def planted(id: str | None) -> Iterator[None]:
    """Turn one bug on for everything that runs inside. None: clean code, so that both arms read the same.

    It changes the whole process, so conversations under different bugs must not overlap.
    """
    global _on
    if _on:
        raise RuntimeError(f"{_on} is already on: one bug at a time")
    if id is None:
        yield
        return
    edits: dict[str, list[Edit]] = {}
    for e in find(id).edits:
        edits.setdefault(e.where, []).append(e)
    changed = [(f := _function(where), f.__code__, _edited(f, some)) for where, some in edits.items()]
    try:
        _on = id
        for function, _, code in changed:
            function.__code__ = code  # every module that imported the function sees it
        yield
    finally:
        for function, clean, _ in changed:
            function.__code__ = clean
        _on = None


def _function(where: str) -> FunctionType:
    module, _, path = where.partition(":")
    found: Any = importlib.import_module(module)
    for name in path.split("."):
        found = inspect.getattr_static(found, name)
    return _plain(found)


def _plain(found: Any) -> FunctionType:
    return found.fget if isinstance(found, property) else found


def _edited(function: FunctionType, edits: list[Edit]) -> Any:
    """The function's code after the edits, with the globals it already has."""
    source = textwrap.dedent(inspect.getsource(function))
    for e in edits:
        if source.count(e.old) != 1:
            raise RuntimeError(f"{e.where} no longer reads as this bug expects: {e.old!r}")
        source = source.replace(e.old, e.new)
    made: dict[str, Any] = {}
    code = compile(source, f"<planted in {edits[0].where}>", "exec", __future__.annotations.compiler_flag, True)
    exec(code, dict(function.__globals__), made)
    return _plain(made[function.__name__]).__code__
