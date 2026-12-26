# ruff: noqa: F811  (fixtures imported from pg.py are named again as parameters)
"""Boards over HTTP, against a real database."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime

import psycopg
import pytest
from fastapi.testclient import TestClient
from firelens import db
from firelens.api import create_app
from firelens.board import SetTitle, blank
from firelens.boards import Boards, Conflict, Stored
from firelens.domain import Place
from firelens.places import PlaceNotFound, Places
from firelens.settings import Settings
from pg import database, empty_database, query, unreachable  # noqa: F401

NOW = datetime(2026, 8, 14, 17, tzinfo=UTC)
PHONE = "250-555-0100"
STARTER = [
    {"op": "add_person", "name": "Dana", "role": "Manager", "phone": PHONE},
    {"op": "add_site", "name": "Lakeview", "address": "Peachland", "person": "Dana", "detail": "24 homes"},
    {"op": "add_task", "text": "Check the gate key", "site": "Lakeview"},
]
RENAME = {"op": "set_title", "title": "Renamed"}


def app(url: str) -> TestClient:
    return TestClient(create_app(Settings(source="drill", database_url=url, ai_enabled=False)))


@pytest.fixture
def c(database) -> Iterator[TestClient]:
    with app(database) as client:
        yield client


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def make(c: TestClient, ops: list | None = None) -> tuple[str, str]:
    r = c.post("/api/boards", json={"title": "Property Care", "ops": STARTER if ops is None else ops})
    assert r.status_code == 201, r.text
    assert r.json()["version"] == 1
    return r.json()["id"], r.json()["edit_token"]


def view(c: TestClient, board: str, token: str) -> dict:
    r = c.get(f"/api/boards/{board}", headers=auth(token))
    assert r.status_code == 200, r.text
    return r.json()


def change(c: TestClient, board: str, token: str, version: int, *ops: dict):
    return c.post(f"/api/boards/{board}/ops", headers=auth(token), json={"version": version, "ops": ops})


def undo(c: TestClient, board: str, token: str, version: int):
    return c.post(f"/api/boards/{board}/undo", headers=auth(token), json={"version": version})


def share(c: TestClient, board: str, token: str) -> str:
    r = c.post(f"/api/boards/{board}/view-link", headers=auth(token))
    assert r.status_code == 200, r.text
    return r.json()["view_token"]


def every_route(board: str, version: int = 1) -> list[tuple[str, str, dict | None]]:
    base = f"/api/boards/{board}"
    return [
        ("GET", base, None),
        ("POST", f"{base}/ops", {"version": version, "ops": [RENAME]}),
        ("POST", f"{base}/undo", {"version": version}),
        ("POST", f"{base}/view-link", None),
        ("DELETE", f"{base}/view-link", None),
        ("DELETE", base, None),
    ]


def test_a_new_board_shows_what_records_say_now(c, database) -> None:
    board, token = make(c)
    seen = view(c, board, token)
    assert (seen["id"], seen["role"], seen["version"]) == (board, "edit", 1)
    assert seen["source"] == "drill" and "B.C. time" in seen["as_of_text"] and seen["as_of"]
    assert seen["updated_at"] and seen["board"]["title"] == "Property Care"
    site = seen["board"]["sites"][0]
    assert site["spot"] == {"label": "Peachland", "lat": site["spot"]["lat"], "lon": site["spot"]["lon"], "exact": False}
    records = seen["sites"][site["id"]]
    assert records["situation"]["level"] == "inside_order" and records["steps"][0]["id"] == "leave"
    assert "DRILL, NOT REAL" in records["message"]
    stored = json.dumps(query(database, "SELECT spec FROM boards")[0][0])
    assert not any(w in stored for w in ("inside_order", "level", "situation", "fire", "km"))


def test_tokens_are_stored_only_as_hashes(c, database) -> None:
    board, token = make(c)
    viewer = share(c, board, token)
    assert token != viewer and len(token) >= 43 and len(viewer) >= 43
    row = str(query(database, "SELECT * FROM boards"))
    assert token not in row and viewer not in row and db.hashed(token) in row


def test_refusals_are_identical_and_editing_needs_the_edit_token(c, database) -> None:
    board, token = make(c)
    viewer, revoked = share(c, board, token), None
    refused = []
    for method, path, body in every_route(board):
        for headers in ({}, auth("wrong"), auth(""), {"Authorization": token}):
            refused.append(c.request(method, path, json=body, headers=headers))
        if method != "GET":
            refused.append(c.request(method, path, json=body, headers=auth(viewer)))
    for method, path, body in every_route("AAAAAAAAAAAAAAAA"):
        refused.append(c.request(method, path, json=body, headers=auth(token)))
    for odd in ("short", "%00" * 16, "x" * 200):
        refused.append(c.get(f"/api/boards/{odd}", headers=auth(token)))
    revoked, viewer = viewer, share(c, board, token)
    refused.append(c.get(f"/api/boards/{board}", headers=auth(revoked)))
    assert {r.status_code for r in refused} == {404}
    assert len({r.content for r in refused}) == 1
    assert len({tuple(sorted(r.headers.items())) for r in refused}) == 1
    assert refused[0].json() == {"detail": {"message": "There is no board at this link."}}
    assert view(c, board, token)["version"] == 1  # nothing above changed it


def test_viewers_read_without_phone_numbers(c) -> None:
    board, token = make(c)
    viewer = share(c, board, token)
    seen = view(c, board, viewer)
    assert seen["role"] == "view" and seen["board"]["people"][0]["name"] == "Dana"
    assert seen["board"]["people"][0]["phone"] == "" and PHONE not in json.dumps(seen)
    assert view(c, board, token)["board"]["people"][0]["phone"] == PHONE


def test_a_view_link_can_be_replaced_and_revoked(c) -> None:
    board, token = make(c)
    first, second = share(c, board, token), share(c, board, token)
    assert c.get(f"/api/boards/{board}", headers=auth(first)).status_code == 404
    assert view(c, board, second)["role"] == "view"
    r = c.delete(f"/api/boards/{board}/view-link", headers=auth(token))
    assert r.status_code == 204 and not r.content
    assert c.get(f"/api/boards/{board}", headers=auth(second)).status_code == 404
    assert view(c, board, token)["role"] == "edit"


def test_delete_removes_the_board_its_versions_and_links(c, database) -> None:
    board, token = make(c)
    viewer = share(c, board, token)
    assert change(c, board, token, 1, RENAME).status_code == 200
    r = c.delete(f"/api/boards/{board}", headers=auth(token))
    assert r.status_code == 204 and not r.content
    for t in (token, viewer):
        assert c.get(f"/api/boards/{board}", headers=auth(t)).status_code == 404
    assert query(database, "SELECT count(*) FROM boards") == [(0,)]
    assert query(database, "SELECT count(*) FROM board_versions") == [(0,)]


def test_changes_are_versioned_and_a_stale_one_is_refused(c) -> None:
    board, token = make(c)
    done = change(c, board, token, 1, RENAME)
    assert done.status_code == 200 and done.json()["version"] == 2 and done.json()["role"] == "edit"
    assert done.json()["board"]["title"] == "Renamed" and done.json()["sites"]
    for stale in (change(c, board, token, 1, RENAME), undo(c, board, token, 1), change(c, board, token, 9, RENAME)):
        assert stale.status_code == 409 and stale.json()["detail"]["version"] == 2
        assert "changed" in stale.json()["detail"]["message"]
    assert view(c, board, token)["version"] == 2


def test_a_refused_operation_saves_nothing(c) -> None:
    board, token = make(c)
    r = change(c, board, token, 1, RENAME, {"op": "remove_site", "site": "Nowhere"})
    assert r.status_code == 422 and r.json() == {"detail": {"message": "There is no site “Nowhere” on this board."}}
    r = change(c, board, token, 1, {"op": "add_site", "name": "Unplaced"})
    assert r.status_code == 422 and "no location" in r.json()["detail"]["message"]
    seen = view(c, board, token)
    assert seen["version"] == 1 and seen["board"]["title"] == "Property Care"


def test_an_address_that_cannot_be_placed_saves_nothing(c, database, monkeypatch) -> None:
    lost = {"op": "add_site", "name": "Far", "address": "Atlantis"}
    r = c.post("/api/boards", json={"title": "x", "ops": [*STARTER, lost]})
    assert r.status_code == 422
    assert r.json()["detail"] == {"message": "No single B.C. match for “Atlantis”.", "candidates": []}
    assert query(database, "SELECT count(*) FROM boards") == [(0,)]
    board, token = make(c)
    assert change(c, board, token, 1, RENAME, lost).status_code == 422
    assert view(c, board, token)["version"] == 1

    options = [Place("1 Main St, Vernon, BC", 50.26, -119.27, True), Place("1 Main St, Lumby, BC", 50.25, -118.96, True)]

    for down, status in ((False, 422), (True, 503)):
        async def unsure(self, query_: str, down: bool = down) -> Place:
            raise PlaceNotFound(query_, [] if down else options, down=down)

        monkeypatch.setattr(Places, "resolve", unsure)
        r = change(c, board, token, 1, {"op": "update_site", "site": "Lakeview", "address": "1 Main St"})
        assert r.status_code == status
        assert [x["label"] for x in r.json()["detail"]["candidates"]] == ([] if down else [p.label for p in options])


def test_sites_move_by_address_or_by_point(c) -> None:
    board, token = make(c)
    moved = change(c, board, token, 1, {"op": "update_site", "site": "Lakeview", "address": "Vernon"})
    assert moved.json()["board"]["sites"][0]["spot"]["label"] == "Vernon"
    spot = {"label": "Back gate", "lat": 49.86, "lon": -119.6}
    added = change(c, board, token, 2, {"op": "add_site", "name": "Gate", "spot": spot})
    assert added.json()["board"]["sites"][1]["spot"] == {**spot, "exact": True}


def test_undo_saves_the_version_before_as_a_new_one(c) -> None:
    board, token = make(c)
    first = undo(c, board, token, 1)
    assert first.status_code == 409 and "nothing to undo" in first.json()["detail"]["message"]
    assert change(c, board, token, 1, RENAME, {"op": "remove_site", "site": "Lakeview"}).status_code == 200
    back = undo(c, board, token, 2)
    assert back.status_code == 200 and back.json()["version"] == 3
    assert back.json()["board"]["title"] == "Property Care" and back.json()["board"]["sites"][0]["name"] == "Lakeview"


def test_undoing_again_keeps_going_back(c) -> None:
    board, token = make(c)
    for version, title in ((1, "One"), (2, "Two")):
        assert change(c, board, token, version, {"op": "set_title", "title": title}).status_code == 200
    titles = [undo(c, board, token, v).json()["board"]["title"] for v in (3, 4)]
    assert titles == ["One", "Property Care"]
    assert undo(c, board, token, 5).status_code == 409
    assert change(c, board, token, 5, {"op": "set_title", "title": "Three"}).status_code == 200
    assert undo(c, board, token, 6).json()["board"]["title"] == "Property Care"


@asynccontextmanager
async def stored_boards(url: str) -> AsyncIterator[Boards]:
    pool = db.make_pool(url)
    await pool.open()
    try:
        yield Boards(pool)
    finally:
        await pool.close()


def test_only_the_last_fifty_versions_are_kept(database) -> None:
    async def go() -> None:
        async with stored_boards(database) as boards:
            board, _, _ = await boards.create(blank("x"))
            for version in range(1, 56):
                await boards.apply_ops(board, version, [SetTitle(title=f"v{version + 1}")], NOW)
            assert (await boards.undo(board, 56)).board.title == "v55"

    asyncio.run(go())
    assert query(database, "SELECT min(version), max(version), count(*) FROM board_versions") == [(8, 57, 50)]


def test_of_two_writers_at_once_one_wins(database) -> None:
    async def go() -> None:
        async with stored_boards(database) as one, stored_boards(database) as two:
            board, _, _ = await one.create(blank("x"))
            for version in range(1, 6):
                results = await asyncio.gather(
                    one.apply_ops(board, version, [SetTitle(title="one")], NOW),
                    two.apply_ops(board, version, [SetTitle(title="two")], NOW),
                    return_exceptions=True,
                )
                assert sorted(type(r).__name__ for r in results) == [Conflict.__name__, Stored.__name__]

    asyncio.run(go())
    assert query(database, "SELECT version FROM boards") == [(6,)]


def test_a_write_lands_only_on_the_version_it_was_made_from(database) -> None:
    """Another writer's change is held uncommitted, so ours reads the old version, then waits."""
    waiting = "SELECT count(*) FROM pg_stat_activity WHERE wait_event_type = 'Lock'"

    async def go() -> None:
        async with stored_boards(database) as boards:
            board, _, _ = await boards.create(blank("x"))
            async with await psycopg.AsyncConnection.connect(database) as other:
                await other.execute("UPDATE boards SET version = 2 WHERE id = %s", (board,))
                ours = asyncio.create_task(boards.apply_ops(board, 1, [SetTitle(title="late")], NOW))
                async with asyncio.timeout(5):
                    while query(database, waiting) == [(0,)]:
                        await asyncio.sleep(0.01)
                await other.commit()
            with pytest.raises(Conflict) as stale:
                await ours
            assert stale.value.version == 2

    asyncio.run(go())
    assert query(database, "SELECT version, spec->>'title' FROM boards") == [(2, "x")]


def test_opening_is_noted_at_most_hourly(c, database) -> None:
    board, token = make(c)
    age = "SELECT extract(epoch FROM now() - opened_at)::int FROM boards"
    query(database, "UPDATE boards SET opened_at = now() - interval '10 minutes'")
    view(c, board, token)
    assert query(database, age)[0][0] >= 600
    query(database, "UPDATE boards SET opened_at = now() - interval '2 days'")
    view(c, board, token)
    assert query(database, age)[0][0] < 60


def test_new_boards_are_limited_per_address(c, monkeypatch) -> None:
    monkeypatch.setattr(db, "clock", lambda: 7200.0)
    for _ in range(10):
        make(c, [])
    r = c.post("/api/boards", json={"title": "x", "ops": []})
    assert r.status_code == 429 and "Try again" in r.json()["detail"]["message"]


def test_requests_are_limited_in_size_and_content(c, database) -> None:
    def create(**body):
        return c.post("/api/boards", json={"title": "x", "ops": [], **body})

    assert create(ops=[RENAME] * 201).status_code == 422
    assert create(ops=[{"op": "remove_task", "task": "t" * 1_100_000}]).status_code == 413
    assert create(title="a\x00b").status_code == 422
    sites = [{"op": "add_site", "name": f"S{i}", "address": "Vernon"} for i in range(51)]
    assert create(ops=sites).json()["detail"]["message"] == "A board holds at most 50 sites."
    assert create(extra=1).status_code == 422
    assert query(database, "SELECT count(*) FROM boards") == [(0,)]
    board, token = make(c)
    assert change(c, board, token, 1).status_code == 422  # no operations: no new version


def test_nothing_about_a_board_is_cached_or_referred(c) -> None:
    board, token = make(c)
    for r in (c.get(f"/api/boards/{board}", headers=auth(token)), c.get("/api/boards/nothing"),
              c.post("/api/boards", json={}), c.delete(f"/api/boards/{board}", headers=auth(token))):
        assert r.headers["cache-control"] == "no-store" and r.headers["referrer-policy"] == "no-referrer"
    other = c.get("/api/map")
    assert other.headers["referrer-policy"] == "no-referrer" and "cache-control" not in other.headers


@pytest.mark.parametrize(("url", "words"), [("", "not set up"), ("down", "unavailable right now")])
def test_without_a_working_database_boards_say_so_and_the_rest_works(url, words, monkeypatch) -> None:
    monkeypatch.setattr(db, "CONNECT_SECONDS", 0.2)
    with app(unreachable() if url else "") as c:
        refused = [c.post("/api/boards", json={"title": "x", "ops": []})]
        refused += [c.request(m, p, json=b, headers=auth("t")) for m, p, b in every_route("A" * 16)]
        for r in refused:
            assert r.status_code == 503 and words in r.json()["detail"]["message"]
        assert c.get("/api/map").status_code == 200
        assert c.post("/api/situation", json={"place": "Peachland"}).status_code == 200
        assert c.post("/api/plan", json={"place": "Peachland"}).status_code == 200


def test_tokens_never_reach_a_log_or_an_error(c, database, caplog) -> None:
    caplog.set_level(logging.DEBUG)
    board, token = make(c)
    viewer = share(c, board, token)
    view(c, board, viewer)
    bodies = [change(c, board, viewer, 1, RENAME).text, change(c, board, token, 7, RENAME).text,
              change(c, board, token, 1, {"op": "remove_site", "site": "no"}).text,
              c.post(f"/api/boards/{board}/ops", headers=auth(token), json={"nonsense": 1}).text]
    query(database, "ALTER TABLE boards RENAME TO hidden")  # a database error, with a token in hand
    broken = c.get(f"/api/boards/{board}", headers=auth(token))
    assert broken.status_code == 503
    said = caplog.text + "".join(str(r.args) for r in caplog.records) + "".join(bodies) + broken.text
    assert "database unavailable" in said and token not in said and viewer not in said
