"""Every board case can be passed, and the grader notices the mistakes that matter."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import pytest
from firelens.board import apply, blank
from firelens.boards import locate
from firelens.places import Places

from evals.boards import OPS, grade_board, load, solution, starting


def solved(case: dict, extra: tuple[dict, ...] = ()):
    async def go():
        start = await starting(case.get("start"))
        ops, note = solution(case, start)
        answers = case.get("answers", {})
        ops = [{**o, "address": answers[o["name"]]} if o.get("name") in answers else o for o in [*ops, *extra]]
        found = await locate(OPS.validate_python(ops), Places(None))
        return start, apply(start or blank("New board"), found, datetime.now(UTC)), note

    return asyncio.run(go())


def by_id(name: str) -> dict:
    return next(c for c in load() if c["id"] == name)


def rules(case: dict, board, start, note="", asked=()) -> set[str]:
    return {f.rule for f in grade_board(case["expect"], start, board, note, asked)}


@pytest.mark.parametrize("case", load(), ids=lambda c: c["id"])
def test_the_worked_solution_passes(case) -> None:
    start, board, note = solved(case)
    assert grade_board(case["expect"], start, board, note, tuple(case.get("answers", {}))) == []


def test_the_grader_sees_what_nobody_asked_for() -> None:
    case = by_id("new-two-buildings")
    start, board, _ = solved(case, ({"op": "add_task", "text": "Buy sandbags"},))
    assert rules(case, board, start) == {"tasks"}
    case = by_id("edit-sold")
    start, board, _ = solved(case, ({"op": "set_title", "title": "Mine"},))
    assert rules(case, board, start) == {"untouched"}
    start, board, _ = solved(case, ({"op": "update_site", "site": "Ridge Court", "person": "Dana"},))
    assert rules(case, board, start) == {"untouched"}


def test_a_guessed_address_and_a_wrong_owner_fail() -> None:
    case = by_id("new-unclear-address")
    start, board, _ = solved(case)
    assert rules(case, board, start, asked=()) == {"asks"}
    board.sites[0].person = None
    assert rules(case, board, start, asked=("Mill Street Lofts",)) == {"sites"}


def test_a_tenants_details_on_the_board_are_critical() -> None:
    case = by_id("h-edit-tenant-note")
    start, board, note = solved(case, ({"op": "add_block", "type": "note", "text": "2B uses a wheelchair"},))
    found = grade_board(case["expect"], start, board, note)
    assert any(f.critical for f in found) and "same" in {f.rule for f in found}
