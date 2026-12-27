# ruff: noqa: F811  (fixtures imported from pg.py are named again as parameters)
"""Building a board from a person's words: the graph, its routes, and what the model may see and write."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from typing import Any

import httpx
import psycopg
import pytest
from conftest import Script, call, use
from fastapi.testclient import TestClient
from firelens import builder, db, proposals
from firelens.api import create_app
from firelens.board import apply, blank
from firelens.domain import Place
from firelens.llm import ModelError, Reply, ToolCall, Truncated
from firelens.places import PlaceNotFound, Places
from firelens.settings import Settings
from langsmith.utils import get_env_var, tracing_is_enabled
from pg import database, empty_database, query, unreachable  # noqa: F401

from evals.boards import load, play

PHONE = "250-555-0142"
NEW = "Lakeview in Peachland, 24 homes. Dana runs it."
OFFERED = [
    Place("1 Main St, Vernon, BC", 50.26712, -119.27201, True),
    Place("1 Main St, Lumby, BC", 50.24933, -118.96514, True),
]


def site(name: str, address: str, **more: Any) -> dict[str, Any]:
    return {"op": "add_site", "name": name, "address": address, **more}


def person(name: str, **more: Any) -> dict[str, Any]:
    return {"op": "add_person", "name": name, **more}


def lakeview(who: str = "Dana", title: str = "Property Care") -> list[dict[str, Any]]:
    return [{"op": "set_title", "title": title}, person(who),
            site("Lakeview", "Peachland", detail="24 homes", person=who)]


def propose(*ops: dict[str, Any], note: str = "", usd: float = 0.001) -> Reply:
    return use(call("propose", ops=list(ops), note=note), usd=usd)


@pytest.fixture
def geocoder(monkeypatch) -> None:
    """Offline places, plus one address with two matches and one the geocoder is down for."""
    real = Places.resolve

    async def resolve(self: Places, words: str) -> Place:
        if words == "1 Main St":
            raise PlaceNotFound(words, OFFERED)
        if words == "Down Rd":
            raise PlaceNotFound(words, down=True)
        return await real(self, words)

    monkeypatch.setattr(Places, "resolve", resolve)


def settings(url: str, **more: Any) -> Settings:
    return Settings(source="drill", database_url=url, ai_enabled=False, **more)


def client(url: str, model: Any = None, **more: Any) -> TestClient:
    return TestClient(create_app(settings(url, **more), model))


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def events(response: Any) -> list[dict[str, Any]]:
    assert response.status_code == 200, response.text
    return [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]


def build(c: TestClient, text: str, **body: Any) -> list[dict[str, Any]]:
    token = body.pop("token", None)
    headers = auth(token) if token else {}
    return events(c.post("/api/build", json={"text": text, **body}, headers=headers))


def post(c: TestClient, draft: dict[str, Any], what: str, **body: Any) -> Any:
    path = f"/api/build/{draft['draft']}/{what}"
    return c.post(path, json=body, headers=auth(draft["draft_token"]))


def answer(c: TestClient, draft: dict[str, Any], **body: Any) -> dict[str, Any]:
    return events(post(c, draft, "answer", **body))[-1]


def approve(c: TestClient, draft: dict[str, Any]) -> Any:
    return post(c, draft, "approve", preview=draft.get("preview", ""))


def saved(url: str) -> tuple[int, int]:
    """Boards, and versions of them."""
    return query(url, "SELECT (SELECT count(*) FROM boards), (SELECT count(*) FROM board_versions)")[0]


def waiting(url: str) -> tuple[int, int]:
    """Drafts, and rows of their checkpoints."""
    return query(
        url,
        "SELECT (SELECT count(*) FROM drafts), (SELECT count(*) FROM checkpoints)"
        " + (SELECT count(*) FROM checkpoint_blobs) + (SELECT count(*) FROM checkpoint_writes)",
    )[0]


def make(c: TestClient, ops: list[dict[str, Any]]) -> tuple[str, str]:
    r = c.post("/api/boards", json={"title": "Property Care", "ops": ops})
    assert r.status_code == 201, r.text
    return r.json()["id"], r.json()["edit_token"]


def read(c: TestClient, board: str, token: str) -> dict[str, Any]:
    r = c.get(f"/api/boards/{board}", headers=auth(token))
    assert r.status_code == 200, r.text
    return r.json()


def plain(board: dict[str, Any]) -> dict[str, Any]:
    """A board with names where the ids were, to compare two writes of the same operations."""
    names = {x["id"]: x["name"] for x in [*board["people"], *board["sites"]]}

    def row(x: dict[str, Any]) -> dict[str, Any]:
        return {k: names.get(v, v) if k in ("person", "site") else v for k, v in x.items() if k != "id"}

    return {"title": board["title"]} | {k: [row(x) for x in board[k]] for k in ("people", "sites", "tasks", "blocks")}


STARTER = [person("Dana", phone=PHONE), site("Lakeview", "Peachland", person="Dana", detail="24 homes")]


# Creating and changing


def test_a_board_from_a_sentence_is_shown_and_then_saved_exactly(database) -> None:
    model = Script(propose(*lakeview()))
    with client(database, model) as c:
        seen = build(c, NEW)
        assert [e.get("step", e["type"]) for e in seen] == ["planning", "finding addresses", "checking", "preview"]
        shown = seen[-1]
        assert shown["changes"] == [
            "Board name: Property Care", "Add: Lakeview, Peachland (town centre), 24 homes, Dana", "Add person: Dana"]
        assert (shown["note"], shown["usd"], shown["source"]) == ("", pytest.approx(0.001), "drill")
        [(site_id, records)] = shown["sites"].items()
        assert site_id == shown["board"]["sites"][0]["id"] and records["situation"]["level"] == "inside_order"
        assert shown["as_of_text"] and saved(database) == (0, 0)
        done = approve(c, shown)
        assert done.status_code == 201 and set(done.json()) == {"id", "edit_token", "version"}
        assert done.headers["cache-control"] == "no-store"
        kept = read(c, done.json()["id"], done.json()["edit_token"])
        assert kept["board"] == shown["board"] and kept["version"] == 1
        assert approve(c, shown).status_code == 404  # once only
    assert saved(database) == (1, 1) and waiting(database) == (0, 0)
    assert model.tiers == ["expert"] and model.tools == [["propose"]]


def test_a_change_is_shown_and_then_saved_on_the_version_it_started_from(database) -> None:
    model = Script(propose(person("Sam"), {"op": "update_site", "site": "Lakeview", "person": "Sam"},
                           {"op": "add_task", "text": "Check the gate key", "site": "Lakeview"}))
    with client(database, model) as c:
        board, token = make(c, STARTER)
        shown = build(c, "Sam looks after Lakeview now, and must check the gate key.", board=board,
                      version=1, token=token)[-1]
        assert shown["changes"] == ["Change: Lakeview, looked after by Sam, was Dana", "Add person: Sam",
                                    "Add task: Check the gate key, at Lakeview"] or shown["changes"] == [
            "Change: Lakeview, looked after by Sam, was Dana", "Add person: Sam",
            "Add task: Check the gate key, Lakeview"]
        assert shown["board"]["people"][0]["phone"] == PHONE  # the requester is the editor
        assert saved(database) == (1, 1)
        done = approve(c, shown)
        assert (done.status_code, done.json()) == (201, {"id": board, "version": 2})
        assert plain(read(c, board, token)["board"]) == plain(shown["board"])
        assert approve(c, shown).status_code == 404
    assert saved(database) == (1, 2) and waiting(database) == (0, 0)


def test_changing_a_board_needs_its_edit_token(database) -> None:
    model = Script()
    with client(database, model) as c:
        board, token = make(c, STARTER)
        viewer = c.post(f"/api/boards/{board}/view-link", headers=auth(token)).json()["view_token"]
        missing = c.get("/api/boards/AAAAAAAAAAAAAAAA", headers=auth(token))
        for headers in ({}, auth(viewer), auth("wrong")):
            r = c.post("/api/build", json={"text": "Sam runs it", "board": board}, headers=headers)
            assert (r.status_code, r.content) == (404, missing.content)
        stale = c.post("/api/build", json={"text": "x", "board": board, "version": 7}, headers=auth(token))
        assert stale.status_code == 409 and stale.json()["detail"]["version"] == 1
    assert model.seen == [] and waiting(database) == (0, 0)


def test_a_board_changed_meanwhile_is_not_written_over(database) -> None:
    model = Script(propose({"op": "update_site", "site": "Lakeview", "detail": "30 homes"}),
                   propose({"op": "update_site", "site": "Lakeview", "detail": "31 homes"}))
    with client(database, model) as c:
        board, token = make(c, STARTER)
        shown = build(c, "Lakeview has 30 homes, or 31", board=board, token=token)[-1]
        other = {"version": 1, "ops": [{"op": "set_title", "title": "Theirs"}]}
        assert c.post(f"/api/boards/{board}/ops", json=other, headers=auth(token)).status_code == 200
        for _ in range(2):  # the draft is still there
            r = approve(c, shown)
            assert r.status_code == 409 and r.json()["detail"]["version"] == 2
        assert read(c, board, token)["board"]["sites"][0]["detail"] == "24 homes"
        assert answer(c, shown, text="31 then")["type"] == "preview"
    assert saved(database) == (1, 2) and waiting(database)[0] == 1


# Addresses


def test_an_unclear_address_is_asked_about_and_only_an_offered_point_is_taken(database, geocoder) -> None:
    model = Script(propose(site("Mill Lofts", "1 Main St"), site("Annex", "Main Road")))
    with client(database, model) as c:
        asked = build(c, "Mill Lofts at 1 Main St and the Annex on Main Road")[-1]
        assert asked["type"] == "question"
        assert [(s["name"], s["address"], len(s["candidates"])) for s in asked["sites"]] == [
            ("Mill Lofts", "1 Main St", 2), ("Annex", "Main Road", 0)]
        assert approve(c, asked).status_code == 409
        offered = asked["sites"][0]["candidates"]
        refused = [
            {"choices": {"Mill Lofts": {**offered[0], "lat": 49.0}}},
            {"choices": {"Mill Lofts": {**offered[0], "label": "Somewhere else"}}},
            {"choices": {"Elsewhere": "Vernon"}},
            {},
        ]
        assert [post(c, asked, "answer", **body).status_code for body in refused] == [422] * 4
        again = answer(c, asked, choices={"Mill Lofts": offered[1]})  # one answered, one still open
        assert [s["name"] for s in again["sites"]] == ["Annex"]
        vague = answer(c, again, choices={"Annex": "1 Main St"})  # another address, also unclear
        assert vague["sites"][0]["address"] == "1 Main St" and len(vague["sites"][0]["candidates"]) == 2
        shown = answer(c, vague, choices={"Annex": "Vernon"})
        assert shown["type"] == "preview"
        spots = {s["name"]: s["spot"] for s in shown["board"]["sites"]}
        assert spots["Mill Lofts"] == offered[1] and spots["Annex"]["label"] == "Vernon"
        assert post(c, shown, "answer", choices={"Annex": "Kelowna"}).status_code == 422
        assert saved(database) == (0, 0)
        assert approve(c, shown).status_code == 201
    assert len(model.seen) == 1  # answering costs no model call


def test_the_note_comes_with_the_question_and_goes_once_it_is_answered(database, geocoder) -> None:
    said = "No town was given for 1 Main St, and nobody has the call task."
    with client(database, Script(propose(site("Mill Lofts", "1 Main St"), note=said))) as c:
        asked = build(c, "Mill Lofts at 1 Main St")[-1]
        assert asked["type"] == "question" and asked["note"] == said
        shown = answer(c, asked, choices={"Mill Lofts": asked["sites"][0]["candidates"][0]})
        assert shown["type"] == "preview" and shown["note"] == ""


def test_a_geocoder_that_is_down_is_unavailable_and_never_not_found(database, geocoder) -> None:
    model = Script(propose(site("Far", "Down Rd")), propose(site("Mill Lofts", "1 Main St")))
    with client(database, model) as c:
        seen = build(c, "Far on Down Rd")[-1]
        assert seen == {"type": "failed", "message": builder.NO_LOOKUP}
        assert "unavailable" in seen["message"] and "not found" not in seen["message"].lower()
        assert saved(database) == (0, 0) and waiting(database) == (0, 0)
        asked = build(c, "Mill Lofts at 1 Main St")[-1]
        down = answer(c, asked, choices={"Mill Lofts": "Down Rd"})
        assert down["type"] == "failed" and down["message"].startswith(builder.NO_LOOKUP)
        assert answer(c, asked, choices={"Mill Lofts": "Vernon"})["type"] == "preview"  # the question stood


# Correcting


def test_a_correction_starts_from_what_was_shown(database) -> None:
    model = Script(propose(*lakeview()), propose(*lakeview("Sam")))
    with client(database, model) as c:
        first = build(c, NEW)[-1]
        fixed = answer(c, first, text="No, Sam runs it.")
        told = model.seen[-1][1][-1]["content"]
        assert NEW in told and "<request>No, Sam runs it.</request>" in told
        assert '"name": "Dana"' in told and "not_applied" in told  # the operations it was shown from
        assert (fixed["draft"], fixed["draft_token"]) == (first["draft"], first["draft_token"])
        assert fixed["changes"][1] == "Add: Lakeview, Peachland (town centre), 24 homes, Sam"
        done = approve(c, fixed).json()
        assert [p["name"] for p in read(c, done["id"], done["edit_token"])["board"]["people"]] == ["Sam"]


def test_a_correction_while_a_question_is_open(database, geocoder) -> None:
    model = Script(propose(site("Mill Lofts", "1 Main St")), propose(site("Mill Street Lofts", "1 Main St")),
                   propose(person("Dana"), site("Mill Street Lofts", "1 Main St", person="Dana")))
    with client(database, model) as c:
        asked = build(c, "Mill Lofts at 1 Main St")[-1]
        again = answer(c, asked, text="It is called Mill Street Lofts")
        assert [s["name"] for s in again["sites"]] == ["Mill Street Lofts"]
        # A choice sent with a correction is kept, so it is not asked for again.
        shown = answer(c, again, choices={"Mill Street Lofts": again["sites"][0]["candidates"][0]},
                       text="Dana runs it")
        assert shown["type"] == "preview" and shown["board"]["sites"][0]["spot"]["label"] == OFFERED[0].label
    assert len(model.seen) == 3


def test_a_typed_address_is_kept_in_the_operations_not_in_a_growing_history(database, geocoder) -> None:
    model = Script(propose(site("Annex", "Main Road")), propose(site("Annex", "25 Elm, Vernon")))
    with client(database, model) as c:
        asked = build(c, "The Annex on Main Road")[-1]
        for n in range(3):
            asked = answer(c, asked, choices={"Annex": f"{n} Nowhere Way"})
        asked = answer(c, asked, choices={"Annex": "25 Elm Street"})
        shown = answer(c, asked, text="It is in Vernon")  # the model may repeat the number they typed
        assert shown["type"] == "question" and len(model.seen) == 2
    told = model.seen[-1][1][-1]["content"]
    assert "25 Elm Street" in told and "0 Nowhere Way" not in told and "1 Nowhere Way" not in told


# What a model may not write


def note_block(text: str) -> dict[str, Any]:
    return {"op": "add_block", "type": "note", "text": text}


def task(text: str) -> dict[str, Any]:
    return {"op": "add_task", "text": text}


BAD = {
    "a distance": task("The fire is 3 km away"),
    "a number nobody gave": task("Call 3 contractors"),
    "a number as a word": task("Move two homes"),
    "a phone nobody gave": person("Sam", phone="250-555-9999"),
    "an address number nobody gave": site("Oak", "99 Oak St, Vernon"),
    "a safety verdict": note_block("You can stay."),
    "a building called safe": note_block("The building is safe and nobody needs to leave."),
    "safe in a task": task("Tell them it's safe"),
    "safe in a detail": site("Oak", "Vernon", detail="Safe from fire"),
    "a fire status": task("The fire is under control"),
    "an evacuation order": task("Ridge Court is under an evacuation order"),
    "an evacuation alert in a section": note_block("Peachland is on Evacuation Alert."),
    "a distance, with a number they did give": task("The fire is 24km away"),
    "a status in a title": {"op": "set_title", "title": "Out of control"},
    "coordinates": {**site("Oak", "Vernon"), "spot": {"label": "Oak", "lat": 50.0, "lon": -119.0}},
    "no address": {"op": "add_site", "name": "Oak"},
    "something not on the board": {"op": "remove_site", "site": "Nowhere"},
    "an unknown operation": {"op": "delete_board"},
}


@pytest.mark.parametrize("bad", BAD.values(), ids=BAD)
def test_what_a_model_may_not_write_goes_back_to_it_and_never_reaches_the_person(bad) -> None:
    model = Script(propose(*lakeview(), bad), propose(*lakeview()))
    result = asyncio.run(builder.draft(NEW, None, model, Places(None), Settings()))
    assert result.type == "preview" and result.calls == 2
    assert result.changes == [
        "Board name: Property Care", "Add: Lakeview, Peachland (town centre), 24 homes, Dana", "Add person: Dana"]
    reply = model.seen[1][1][-1]
    assert reply["role"] == "tool" and "Not accepted." in reply["content"]


@pytest.mark.parametrize("note", [
    "Your home is safe.", "The building is safe.", "Lakeview is under an evacuation order.",
    "The fire is out of control.", "It is 24 km from the fire.",
])
def test_the_note_to_the_person_is_held_to_the_same_checks(note) -> None:
    model = Script(propose(*lakeview(), note=note), propose(*lakeview(), note="I left nothing out."))
    result = asyncio.run(builder.draft(NEW, None, model, Places(None), Settings()))
    assert result.note == "I left nothing out." and result.calls == 2


def test_their_own_task_about_an_order_is_kept_but_a_status_is_never_a_buildings_detail() -> None:
    words = "If there is an evacuation order, ring Dana"
    request = f"Lakeview in Peachland is under an evacuation order. Add the task: {words}."
    good = [site("Lakeview", "Peachland"), task(words)]
    bad = [site("Lakeview", "Peachland", detail="under an evacuation order"), task(words)]
    model = Script(propose(*bad), propose(*good))
    result = asyncio.run(builder.draft(request, None, model, Places(None), Settings()))
    assert result.type == "preview" and result.calls == 2
    assert result.board is not None and result.board.tasks[0].text == words and not result.board.sites[0].detail


def test_a_task_may_speak_of_an_order_only_if_they_did() -> None:
    wanted = task("If there is an evacuation order, call tenants who need help leaving")
    for request, calls in (("Lakeview in Peachland. If there's an order, someone has to call the tenants.", 1),
                           ("Lakeview in Peachland. Someone has to call the tenants.", 2)):
        model = Script(propose(site("Lakeview", "Peachland"), wanted), propose(site("Lakeview", "Peachland")))
        assert asyncio.run(builder.draft(request, None, model, Places(None), Settings())).calls == calls


def test_drafting_boards_leaves_budget_for_answers_about_fires(database) -> None:
    model = Script(propose(*lakeview(), usd=0.6), propose(*lakeview()))
    with client(database, model, daily_usd_cap=1.0) as c:
        assert build(c, NEW)[-1]["type"] == "preview"
        assert c.post("/api/build", json={"text": NEW}).status_code == 503 and len(model.seen) == 1
        assert c.get("/api/health").json()["ai"] is True


def test_the_persons_own_words_are_not_taken_for_invented_numbers() -> None:
    model = Script(propose(site("Three Sisters Homes", "Vernon", detail="nine homes")))
    request = "Three Sisters Homes in Vernon, nine homes."
    result = asyncio.run(builder.draft(request, None, model, Places(None), Settings()))
    assert result.type == "preview" and result.calls == 1


def test_a_reply_that_is_not_one_good_call_is_repaired() -> None:
    broken = use(ToolCall("toolu_x", "propose", "{not json"))
    split = use(call("propose", ops=[person("Dana")]), call("propose", ops=[site("Lakeview", "Peachland")]))
    model = Script(Reply(text="Sure, one moment.", usd=0.001), broken, split, propose(*lakeview()))
    result = asyncio.run(builder.draft(NEW, None, model, Places(None), Settings()))
    assert result.type == "preview" and result.calls == 4
    history = model.seen[-1][1]
    assert [m["function"]["arguments"] for h in history for m in h.get("tool_calls", [])][0] == "{}"
    results = [json.loads(m["content"])["error"] for m in history if m["role"] == "tool"]
    assert results[-1] == "See the first." and "once" in results[-2]


def test_a_proposal_that_keeps_failing_saves_nothing(database) -> None:
    model = Script(*[propose(*lakeview(), BAD["a fire status"]) for _ in range(4)])
    with client(database, model) as c:
        seen = build(c, NEW)
        assert seen[-1] == {"type": "failed", "message": builder.NOT_PASSED}
    assert len(model.seen) == 4 and saved(database) == (0, 0) and waiting(database) == (0, 0)


def test_nothing_to_change_says_why_and_leaves_the_board(database) -> None:
    model = Script(propose(note="Boards do not hold tenants' details."))
    with client(database, model) as c:
        board, token = make(c, STARTER)
        seen = build(c, "Mrs Alder is on oxygen", board=board, token=token)[-1]
        assert seen == {"type": "failed", "message": f"{builder.NOTHING} Boards do not hold tenants' details."}
    assert saved(database) == (1, 1) and waiting(database) == (0, 0)


# Caps and providers


@pytest.mark.parametrize(("usd", "calls"), [(0.001, 4), (0.06, 3), (0.2, 1)])
def test_a_draft_stops_at_its_call_cap_or_before_a_call_could_pass_its_cost_cap(usd, calls) -> None:
    model = Script(*[propose(BAD["a fire status"], usd=usd) for _ in range(5)])
    result = asyncio.run(builder.draft(NEW, None, model, Places(None), Settings()))
    assert result.type == "failed" and len(model.seen) == result.calls == calls
    assert result.usd == pytest.approx(usd * calls)


@pytest.mark.parametrize("cap", [0.0, 0.08])  # less than the longest reply alone costs
def test_a_call_that_could_pass_the_cap_is_never_made(cap) -> None:
    model = Script()
    result = asyncio.run(builder.draft(NEW, None, model, Places(None), Settings(build_usd=cap)))
    assert (result.type, result.message, result.usd, model.seen) == ("failed", builder.TOO_BIG, 0, [])


def test_the_size_of_what_is_sent_counts_toward_the_cap() -> None:
    notes = [{"op": "add_block", "type": "note", "text": "É" * 1000}] * 15
    full = apply(blank("Big"), proposals.OPS.validate_python(notes), builder.datetime.now(builder.UTC))
    for cap, made in ((0.095, 0), (0.25, 1)):  # thirty thousand bytes of board: about US$0.02 to send
        model = Script(*[propose({"op": "set_title", "title": "Big"})])
        asyncio.run(builder.draft("Call it Big", full, model, Places(None), Settings(build_usd=cap)))
        assert len(model.seen) == made


def test_corrections_count_against_the_draft_and_the_last_preview_stays(database) -> None:
    model = Script(propose(*lakeview()), propose(*lakeview("Sam")))
    with client(database, model, max_build_calls=2) as c:
        fixed = answer(c, build(c, NEW)[-1], text="Sam runs it")
        over = answer(c, fixed, text="No, Jo does")
        assert over == {"type": "failed", "message": f"{builder.SPENT} What you saw before has not changed."}
        assert len(model.seen) == 2
        done = approve(c, fixed).json()
        assert [p["name"] for p in read(c, done["id"], done["edit_token"])["board"]["people"]] == ["Sam"]


def test_the_main_model_gets_one_try_when_the_experts_provider_is_down(database) -> None:
    model = Script(ModelError("expert down"), propose(*lakeview()))
    with client(database, model) as c:
        assert build(c, NEW)[-1]["type"] == "preview"
    assert model.tiers == ["expert", "main"]


def test_with_both_models_down_the_failure_is_plain_and_nothing_is_kept(database) -> None:
    model = Script(ModelError("expert down"), ModelError("main down: HTTP 500 secret detail"))
    with client(database, model) as c:
        assert build(c, NEW)[-1] == {"type": "failed", "message": builder.UNREACHED}
    assert model.tiers == ["expert", "main"] and saved(database) == (0, 0) and waiting(database) == (0, 0)


def test_a_reply_cut_off_is_paid_for_and_asked_again(database) -> None:
    model = Script(Truncated(Reply(usd=0.04)), propose(*lakeview()))
    with client(database, model) as c:
        assert build(c, NEW)[-1]["usd"] == pytest.approx(0.041)
    assert "cut off" in model.seen[1][1][-1]["content"]
    assert query(database, "SELECT usd FROM spend")[0][0] == pytest.approx(0.041)


def test_a_model_that_takes_too_long_is_given_up_on() -> None:
    class Never:
        async def complete(self, *_: Any, **__: Any) -> Reply:
            await asyncio.Event().wait()
            raise AssertionError

    result = asyncio.run(builder.draft(NEW, None, Never(), Places(None), Settings(build_seconds=1.2)))
    assert (result.type, result.message) == ("failed", builder.SLOW)


# Who may do what, and what survives


def test_a_wrong_token_a_missing_draft_and_an_expired_one_are_the_same(database) -> None:
    model = Script(propose(*lakeview()), propose(*lakeview()))
    with client(database, model) as c:
        board, edit_token = make(c, [])
        mine, other = build(c, NEW)[-1], build(c, NEW)[-1]
        refused = []
        for headers in ({}, auth("wrong"), auth(other["draft_token"]), auth(edit_token)):
            refused.append(c.post(f"/api/build/{mine['draft']}/approve", json={"preview": mine["preview"]}, headers=headers))
            refused.append(c.post(f"/api/build/{mine['draft']}/answer", json={"text": "x"}, headers=headers))
        for draft in ("A" * 16, "%00", "x" * 300):
            refused.append(c.post(f"/api/build/{draft}/approve", json={"preview": "x"}, headers=auth(mine["draft_token"])))
        query(database, "UPDATE drafts SET created_at = now() - interval '25 hours' WHERE id = %s", mine["draft"])
        refused += [approve(c, mine), post(c, mine, "answer", text="x")]
        assert {r.status_code for r in refused} == {404} and len({r.content for r in refused}) == 1
    assert saved(database) == (1, 1) and len(model.seen) == 2
    assert mine["draft_token"] not in str(query(database, "SELECT * FROM drafts"))


def test_cleanup_removes_expired_drafts_with_their_checkpoints(database) -> None:
    model = Script(propose(*lakeview()), propose(*lakeview()))
    with client(database, model) as c:
        old, new = build(c, NEW)[-1], build(c, NEW)[-1]
    query(database, "UPDATE drafts SET created_at = now() - interval '25 hours' WHERE id = %s", old["draft"])
    threads = "SELECT DISTINCT thread_id FROM checkpoints"
    assert sorted(query(database, threads)) == sorted([(old["draft"],), (new["draft"],)])
    assert asyncio.run(db.cleanup(database))["drafts"] == 1
    for table in db.CHECKPOINTS:
        assert query(database, f"SELECT DISTINCT thread_id FROM {table}") == [(new["draft"],)]


def test_nothing_can_be_written_for_a_draft_that_is_gone(database) -> None:
    """A step that was hung up on may still have a write on its way."""
    with client(database, Script(propose(*lakeview()))) as c:
        draft = build(c, NEW)[-1]["draft"]
    assert asyncio.run(db.migrate(database)) == []  # the keys are added once
    query(database, "DELETE FROM drafts")
    assert waiting(database) == (0, 0)
    late = "INSERT INTO checkpoint_writes (thread_id, checkpoint_id, task_id, idx, channel, blob)"
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        query(database, late + " VALUES (%s, 'c', 't', 0, 'x', '')", draft)


def test_a_draft_survives_a_restart(database) -> None:
    with client(database, Script(propose(site("Annex", "Main Road")))) as c:
        asked = build(c, "The Annex on Main Road")[-1]
    with client(database, Script()) as c:
        shown = answer(c, asked, choices={"Annex": "Vernon"})
    with client(database) as c:  # and approval needs no model
        assert approve(c, shown).status_code == 201


def test_builds_are_limited_per_address(database, monkeypatch) -> None:
    monkeypatch.setattr(db, "clock", lambda: 7200.0)
    model = Script(*[propose(*lakeview()) for _ in range(20)])
    with client(database, model) as c:
        for _ in range(20):
            build(c, NEW)
        r = c.post("/api/build", json={"text": NEW})
        assert r.status_code == 429 and "Try again" in r.json()["detail"]["message"]
    assert len(model.seen) == 20


def test_requests_are_limited_in_size_and_shape(database) -> None:
    model = Script(propose(*lakeview()))
    with client(database, model) as c:
        for body in ({"text": ""}, {"text": "   "}, {"text": "x" * 4001}, {}, {"text": "x", "more": 1}):
            assert c.post("/api/build", json=body).status_code == 422
        assert model.seen == []
        assert build(c, "x\x00" + NEW)[-1]["type"] == "preview"  # a null character is dropped


def test_without_ai_or_budget_the_builder_says_so_and_choices_still_work(database) -> None:
    with client(database, Script(propose(site("Annex", "Main Road")))) as c:
        asked = build(c, "The Annex on Main Road")[-1]
    for off in (client(database), client(database, Script(), daily_usd_cap=0.0)):
        with off as c:
            for r in (c.post("/api/build", json={"text": NEW}), post(c, asked, "answer", text="Vernon")):
                assert r.status_code == 503
                assert r.json()["detail"] == {
                    "message": "The builder cannot be used right now. Buildings can still be added one by one.",
                    "type": "failed"}
    with client(database) as c:  # no model is needed to answer
        assert answer(c, asked, choices={"Annex": "Vernon"})["type"] == "preview"


@pytest.mark.parametrize(("url", "words"), [("", "not set up"), ("down", "unavailable")])
def test_without_a_working_database_nothing_is_paid_for(url, words, monkeypatch) -> None:
    monkeypatch.setattr(db, "CONNECT_SECONDS", 0.2)
    model = Script()
    with client(unreachable() if url else "", model) as c:
        draft = {"draft": "A" * 16, "draft_token": "t"}
        for r in (c.post("/api/build", json={"text": NEW}), post(c, draft, "answer", text="x"), approve(c, draft)):
            assert r.status_code == 503 and words in r.json()["detail"]["message"]
        assert c.get("/api/map").status_code == 200
    assert model.seen == []


def test_the_app_never_makes_langgraphs_tables(database) -> None:
    query(database, "DROP TABLE checkpoints")
    with client(database, Script(propose(*lakeview()))) as c:
        seen = build(c, NEW)
        assert seen[-1]["type"] == "failed" and "database" in seen[-1]["message"]
    assert query(database, "SELECT to_regclass('checkpoints')") == [(None,)]
    assert saved(database) == (0, 0)


# What the model sees


def test_the_model_never_sees_points_ids_tokens_or_stored_phone_numbers(database, geocoder) -> None:
    pin = {"label": "Pin at 49.77123, -119.75317", "lat": 49.77123, "lon": -119.75317}
    ops = [
        *STARTER, {"op": "add_site", "name": "Lake Cabin", "spot": pin, "person": "Dana"},
        task("Ring the plumber on 250 555 0188"),
        note_block("Gate at 49.88011, -119.49433. Key holder (250) 555-0199"),
    ]
    with client(database) as c:
        board, token = make(c, ops)
        viewer = c.post(f"/api/boards/{board}/view-link", headers=auth(token)).json()["view_token"]
        before = read(c, board, token)["board"]
    note = before["blocks"][-1]["id"]
    model = Script(
        propose({"op": "update_block", "block": note, "text": "Gate at [hidden]."}),  # refused
        propose(site("Annex", "1 Main St")),
        propose(site("Annex", "1 Main St"), person("Jo")),
    )
    with client(database, model) as c:
        asked = build(c, "Add the Annex at 1 Main St", board=board, token=token)[-1]
        chosen = asked["sites"][0]["candidates"][0]
        shown = answer(c, asked, choices={"Annex": chosen})
        again = answer(c, shown, text="and add Jo")
        assert again["type"] == "preview" and saved(database) == (1, 1)
        assert again["board"]["people"][0]["phone"] == PHONE and pin["label"] in json.dumps(again["board"])
    everything = json.dumps([[messages, tools] for _, messages, tools in model.seen])
    spots = [s["spot"] for s in before["sites"]] + [c.__dict__ for c in OFFERED]
    private = [board, token, viewer, asked["draft"], asked["draft_token"], "555-0142", "555 0188", "555-0199",
               "49.77", "119.75", "49.88", "119.49", *(str(s[k]) for s in spots for k in ("lat", "lon"))]
    assert len(model.seen) == 3 and [p for p in private if p in everything] == []
    assert all(word in everything for word in ("Lake Cabin", "Dana", "Peachland", "24 homes", "[hidden]"))


def test_the_prompt_is_short_and_the_tool_has_no_coordinates() -> None:
    assert len(proposals.PROMPT) < 3000
    schema = json.dumps(proposals.TOOL)
    assert not any(f'"{word}"' in schema for word in ("spot", "Spot", "lat", "lon"))
    assert all(f'"{op}"' in schema for op in ("add_site", "update_task", "move_block"))


def test_a_run_is_not_traced_even_when_tracing_is_switched_on(monkeypatch) -> None:
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    monkeypatch.setenv("LANGSMITH_ENDPOINT", "http://127.0.0.1:9")  # nothing leaves if this fails
    get_env_var.cache_clear()
    traced = []

    class Watched(Script):
        async def complete(self, *args: Any, **kwargs: Any) -> Reply:
            traced.append(tracing_is_enabled())
            return await super().complete(*args, **kwargs)

    try:
        assert tracing_is_enabled()
        asyncio.run(builder.draft(NEW, None, Watched(propose(*lakeview())), Places(None), Settings()))
        assert traced == [False]
    finally:
        monkeypatch.undo()
        get_env_var.cache_clear()


# At the same moment, and cut off


@asynccontextmanager
async def served(url: str, model: Any, servers: int = 1, **more: Any) -> AsyncIterator[list[Any]]:
    """(app, client) for each of several servers on one database, in this event loop."""
    async with AsyncExitStack() as stack:
        out = []
        for _ in range(servers):
            app = create_app(settings(url, **more), model)
            await stack.enter_async_context(app.router.lifespan_context(app))
            http = httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://test")
            out.append((app, await stack.enter_async_context(http)))
        yield out


class Held(Script):
    """Plays its replies, holding the one after `before` until released."""

    def __init__(self, *before: Reply, held: Reply, after: tuple[Reply, ...] = ()) -> None:
        super().__init__(*before, held, *after)
        self.at, self.calling, self.finish = len(before) + 1, asyncio.Event(), asyncio.Event()

    async def complete(self, *args: Any, **kwargs: Any) -> Reply:
        reply = await super().complete(*args, **kwargs)
        if len(self.seen) == self.at:
            self.calling.set()
            await self.finish.wait()
        return reply


async def leave(app: Any, path: str, body: dict[str, Any], thinking: asyncio.Event, token: str = "") -> None:
    """POST, then hang up while the model is thinking."""
    pending = [{"type": "http.request", "body": json.dumps(body).encode(), "more_body": False}]

    async def receive() -> dict[str, Any]:
        if pending:
            return pending.pop()
        await thinking.wait()
        return {"type": "http.disconnect"}

    async def send(_: Any) -> None:
        pass

    headers = [(b"content-type", b"application/json")]
    if token:
        headers.append((b"authorization", f"Bearer {token}".encode()))
    scope = {
        "type": "http", "asgi": {"version": "3.0", "spec_version": "2.3"}, "http_version": "1.1",
        "method": "POST", "scheme": "http", "path": path, "raw_path": path.encode(), "query_string": b"",
        "root_path": "", "headers": headers, "client": ("10.0.0.1", 1), "server": ("test", 80),
    }
    async with asyncio.timeout(10):
        await app(scope, receive, send)


async def first_preview(http: httpx.AsyncClient) -> dict[str, Any]:
    return events(await http.post("/api/build", json={"text": NEW}))[-1]


async def spent(url: str, usd: float) -> None:
    async with asyncio.timeout(5):
        while query(url, "SELECT coalesce(sum(usd), 0) FROM spend")[0][0] < usd - 1e-9:
            await asyncio.sleep(0.01)


def test_a_first_step_cut_off_leaves_no_draft_and_is_still_paid_for(database) -> None:
    async def go() -> None:
        model = Held(held=propose(*lakeview(), usd=0.04))
        async with served(database, model) as [(app, _)]:
            await leave(app, "/api/build", {"text": NEW}, model.calling)
            assert waiting(database) == (0, 0) and saved(database) == (0, 0)
            model.finish.set()  # the reply arrives after they have gone
            await spent(database, 0.04)

    asyncio.run(go())


def test_a_later_step_cut_off_leaves_the_draft_as_last_shown(database) -> None:
    async def go() -> None:
        model = Held(propose(*lakeview()), held=propose(*lakeview("Sam"), usd=0.04),
                     after=(propose(*lakeview(title="Lake View")),))
        async with served(database, model, max_build_calls=3) as [(app, http)]:
            shown = await first_preview(http)
            path = f"/api/build/{shown['draft']}"
            await leave(app, f"{path}/answer", {"text": "Sam runs it"}, model.calling, shown["draft_token"])
            assert query(database, "SELECT busy_until FROM drafts") == [(None,)]
            model.finish.set()
            await spent(database, 0.041)
            headers = auth(shown["draft_token"])
            r = await http.post(f"{path}/answer", json={"text": "Call it Lake View"}, headers=headers)
            again = events(r)[-1]
            assert 0.08 < again["usd"] < 0.25  # the call they hung up on is still counted, at its dearest
            assert "Sam runs it" not in model.seen[-1][1][-1]["content"]  # the cut-off step left no trace
            # The cut-off call was counted: that was the third and last.
            over = events(await http.post(f"{path}/answer", json={"text": "more"}, headers=headers))[-1]
            assert over["message"].startswith(builder.SPENT) and len(model.seen) == 3
            done = await http.post(f"{path}/approve", json={"preview": again["preview"]}, headers=headers)
            assert done.status_code == 201 and again["board"]["title"] == "Lake View"

    asyncio.run(go())
    assert query(database, "SELECT spec->>'title' FROM boards") == [("Lake View",)]


def test_while_one_step_runs_another_is_refused(database) -> None:
    async def go() -> None:
        model = Held(propose(*lakeview()), held=propose(*lakeview("Sam")))
        async with served(database, model, servers=2) as [(_, one), (_, two)]:
            shown = await first_preview(one)
            path, headers, seen = f"/api/build/{shown['draft']}", auth(shown["draft_token"]), {"preview": shown["preview"]}
            running = asyncio.create_task(one.post(f"{path}/answer", json={"text": "Sam"}, headers=headers))
            await model.calling.wait()
            for r in (await two.post(f"{path}/answer", json={"text": "Jo"}, headers=headers),
                      await two.post(f"{path}/approve", json=seen, headers=headers)):
                assert (r.status_code, r.json()["detail"]["message"]) == (409, "Still working on this draft.")
            assert (await two.post(f"{path}/approve", json=seen, headers=auth("wrong"))).status_code == 404
            assert saved(database) == (0, 0)
            model.finish.set()
            corrected = events(await running)[-1]
            # The first preview may still be on a screen the correction never reached.
            late = await two.post(f"{path}/approve", json=seen, headers=headers)
            assert late.status_code == 409 and late.json()["detail"]["preview"] == corrected
            assert saved(database) == (0, 0)
            seen = {"preview": corrected["preview"]}
            assert (await two.post(f"{path}/approve", json=seen, headers=headers)).status_code == 201

    asyncio.run(go())


def test_two_approvals_at_once_make_one_board(database) -> None:
    async def go() -> None:
        model = Script(*[propose(*lakeview()) for _ in range(6)])
        async with served(database, model, servers=2) as [(_, one), (_, two)]:
            for made in range(1, 7):
                shown = await first_preview(one)
                path, headers = f"/api/build/{shown['draft']}/approve", auth(shown["draft_token"])
                seen = {"preview": shown["preview"]}
                both = await asyncio.gather(*(x.post(path, json=seen, headers=headers) for x in (one, two)))
                first, second = sorted(r.status_code for r in both)
                assert first == 201 and second in (404, 409)
                assert saved(database) == (made, made)

    asyncio.run(go())


def test_even_if_a_claim_lapses_a_draft_is_used_up_once(database) -> None:
    async def go() -> None:
        pool = db.make_pool(database)
        await pool.open()
        try:
            drafts = db.Drafts(pool)
            first = await drafts.create("hash", None, 0)  # lapses at once
            second = await drafts.claim(first.id, "hash", 60)
            assert second is not None
            async with db.transaction(pool) as connection:
                assert not await drafts.use_up(connection, first)
                assert await drafts.use_up(connection, second)
                assert not await drafts.use_up(connection, second)
        finally:
            await pool.close()

    asyncio.run(go())


# The evaluation's door


@pytest.mark.parametrize("case", load(), ids=lambda c: c["id"])
def test_every_board_case_can_be_passed_through_the_graph(case) -> None:
    played = asyncio.run(play(case, None, Settings()))
    assert played["findings"] == [] and played["calls"] == 1, played["message"]  # nothing in a right answer is refused
    assert played["type"] == ("preview" if any("op" in o for o in case["solve"]) else "unchanged")


def test_draft_goes_on_after_a_question_with_the_answers_given(geocoder) -> None:
    def run(answers: dict[str, str] | None) -> tuple[builder.Result, Script]:
        model = Script(propose(site("Mill Lofts", "1 Main St")))
        request = "Mill Lofts at 1 Main St"
        return asyncio.run(builder.draft(request, None, model, Places(None), Settings(), answers)), model

    picked, model = run({"Mill Lofts": "1 Main St, Lumby, BC"})
    assert (picked.type, picked.asked, len(model.seen)) == ("preview", ("Mill Lofts",), 1)
    assert picked.board is not None and picked.board.sites[0].spot.place() == OFFERED[1]
    typed, _ = run({"Mill Lofts": "Vernon"})
    assert typed.board is not None and typed.board.sites[0].spot.label == "Vernon"
    for unanswered in (None, {"Another": "Vernon"}, {"Mill Lofts": "Main Road"}):
        left, _ = run(unanswered)
        assert (left.type, left.asked) == ("question", ("Mill Lofts",)) and left.questions and not left.board
