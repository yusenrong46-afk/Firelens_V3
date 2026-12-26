from __future__ import annotations

from datetime import UTC, datetime

import pytest
from firelens.board import (
    AddBlock,
    AddPerson,
    AddSite,
    AddTask,
    BoardError,
    MoveBlock,
    Op,
    RemovePerson,
    RemoveSite,
    Spot,
    UpdateBlock,
    UpdateSite,
    UpdateTask,
    apply,
    blank,
)
from pydantic import TypeAdapter, ValidationError

NOW = datetime(2026, 8, 14, 17, tzinfo=UTC)
SPOT = Spot(label="Peachland", lat=49.774, lon=-119.737, exact=False)


def start():
    return apply(blank("Okanagan Property Care"), [
        AddPerson(name="Dana"), AddSite(name="Lakeview", spot=SPOT, person="dana", detail="24 homes"),
        AddTask(text="Call tenants who need help", site="Lakeview", person="Dana"),
    ], NOW)


def test_names_and_ids_both_work_as_references() -> None:
    b = start()
    assert b.sites[0].person == b.tasks[0].person == b.people[0].id
    assert b.tasks[0].site == b.sites[0].id
    done = apply(b, [UpdateTask(task=b.tasks[0].id, done=True, done_by=b.people[0].id)], NOW)
    assert done.tasks[0].done_at == NOW and done.tasks[0].done_by == b.people[0].id
    assert apply(done, [UpdateTask(task=b.tasks[0].id, done=False)], NOW).tasks[0].done_by is None


def test_all_or_nothing_and_the_original_is_untouched() -> None:
    b = start()
    before = b.model_dump()
    with pytest.raises(BoardError, match="no site “Nowhere”"):
        apply(b, [AddPerson(name="Sam"), RemoveSite(site="Nowhere")], NOW)
    assert b.model_dump() == before


def test_removing_a_person_keeps_their_work_and_removing_a_site_does_not() -> None:
    b = apply(start(), [RemovePerson(person="Dana")], NOW)
    assert b.sites[0].person is None and b.tasks[0].person is None
    assert apply(b, [RemoveSite(site="lakeview")], NOW).tasks == []


def test_a_site_needs_a_location_and_an_empty_person_means_nobody() -> None:
    with pytest.raises(BoardError, match="no location"):
        apply(blank("x"), [AddSite(name="A", address="12 Main St")], NOW)
    with pytest.raises(BoardError, match="no location"):
        apply(start(), [UpdateSite(site="Lakeview", address="Vernon")], NOW)
    assert apply(start(), [UpdateSite(site="Lakeview", person="")], NOW).sites[0].person is None


def test_duplicates_and_limits_are_refused() -> None:
    with pytest.raises(BoardError, match="already on this board"):
        apply(start(), [AddPerson(name=" DANA ")], NOW)
    with pytest.raises(BoardError, match="at most 50 sites"):
        apply(blank("x"), [AddSite(name=f"S{i}", spot=SPOT) for i in range(51)], NOW)
    with pytest.raises(BoardError, match="already has a map"):
        apply(blank("x"), [AddBlock(type="map")], NOW)


def test_blocks_move_and_only_notes_have_text() -> None:
    b = apply(blank("x"), [MoveBlock(block="map", position=0), AddBlock(type="note", text="Gate code is at the office", position=1)], NOW)
    assert [x.type for x in b.blocks][:3] == ["map", "note", "summary"]
    with pytest.raises(BoardError, match="Only a note"):
        apply(b, [UpdateBlock(block="map", text="hi")], NOW)


def test_operations_parse_from_json_and_reject_the_unknown() -> None:
    ops = TypeAdapter(list[Op])
    assert isinstance(ops.validate_python([{"op": "add_person", "name": "Sam"}])[0], AddPerson)
    for bad in ({"op": "set_status", "site": "Lakeview"}, {"op": "add_site", "name": "A", "status": "safe"}):
        with pytest.raises(ValidationError):
            ops.validate_python([bad])
    with pytest.raises(ValidationError):  # outside B.C.
        Spot(label="Seattle", lat=40, lon=-122)
