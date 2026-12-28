# ruff: noqa: F811  (fixtures imported from pg.py are named again as parameters)
from __future__ import annotations

import asyncio
import json
from contextlib import AsyncExitStack

import anyio
import httpx
import pytest
from conftest import Script, call, say, use
from fastapi.testclient import TestClient
from firelens import db
from firelens.api import create_app
from firelens.llm import DailyBudget, Metered, Reply, Truncated
from firelens.settings import Settings
from pg import database, empty_database, query, unreachable  # noqa: F401

SID = "0123456789abcdef"
BUSY = "Still answering your last question."


def client(model=None, **settings) -> TestClient:
    return TestClient(create_app(Settings(source="drill", **{"database_url": "", **settings}), model))


def ask(c: TestClient, question: str, **extra):
    response = c.post("/api/ask", json={"session": SID, "question": question, **extra})
    assert response.status_code == 200, response.text
    return [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]


@pytest.fixture
def still_clock(monkeypatch) -> None:
    """Rate-limit windows are fixed: without this a test could straddle two."""
    monkeypatch.setattr(db, "clock", lambda: 6000.0)


def test_map_and_place_checks_need_no_model() -> None:
    c = client()
    health = c.get("/api/health").json()
    assert health["ai"] is False and health["boards"] is False
    data = c.get("/api/map").json()
    assert data["source"] == "drill" and len(data["features"]) == 10
    assert c.post("/api/situation", json={"place": "Peachland"}).json()["level"] == "inside_order"
    point = {"label": "Home", "lat": 49.86, "lon": -119.6}
    body = c.post("/api/plan", json={"point": point, "needs": ["pets"]}).json()
    assert body["level"] == "inside_alert" and "DRILL" in body["message"]


def test_board_addresses_open_the_page(tmp_path, monkeypatch) -> None:
    (tmp_path / "index.html").write_text("<title>FireLens</title>")
    monkeypatch.setattr("firelens.api.WEB", tmp_path)
    c = client()
    for path in ("/", "/boards", "/b/AbC_123-xyz"):
        assert c.get(path).text == "<title>FireLens</title>"
    assert c.get("/api/nothing").status_code == 404 and c.get("/b/a/b").status_code == 404


def test_bad_places() -> None:
    c = client()
    assert c.post("/api/situation", json={"place": "Atlantis"}).status_code == 404
    assert c.post("/api/situation", json={}).status_code == 422
    assert c.post("/api/situation", json={"point": {"label": "x", "lat": 10, "lon": 10}}).status_code == 422


def test_saved_place_by_name_and_session_memory() -> None:
    model = Script(use(call("check_place", place="Mum's house")), say("Follow the alert."), say("Yes."))
    c = client(model)
    saved = [{"label": "Mum's house", "lat": 49.86, "lon": -119.6}]
    events = ask(c, "How is mum's house?", saved=saved)
    assert events[-1]["situation"]["level"] == "inside_alert"
    ask(c, "Should she pack?", saved=saved)
    assert any("Follow the alert." in str(m) for m in model.seen[-1][1])


def test_daily_cap_turns_ai_off_but_not_the_map() -> None:
    c = client(Script(say("Hello.")), daily_usd_cap=0.0005)
    assert ask(c, "hi")[-1]["written_by"] == "model"
    assert c.get("/api/health").json()["ai"] is False
    assert ask(c, "Kelowna")[-1]["written_by"] == "records"


@pytest.mark.parametrize("body", [{"session": "x", "question": "hi"}, {"session": SID, "question": ""}])
def test_validation(body) -> None:
    assert client().post("/api/ask", json=body).status_code == 422


def test_rate_limit(still_clock) -> None:
    c = client(asks_per_minute=2)
    ask(c, "a"), ask(c, "b")
    refused = c.post("/api/ask", json={"session": SID, "question": "c"})
    assert refused.status_code == 429
    assert refused.json() == {"detail": "Too many questions in a minute. The map still works."}


# Several servers, one database.


def test_the_spend_cap_is_seen_by_every_server(database) -> None:
    other = Script()
    with client(Script(say("Hello.")), database_url=database, daily_usd_cap=0.0005) as a:
        with client(other, database_url=database, daily_usd_cap=0.0005) as b:
            health = b.get("/api/health").json()
            assert health["ai"] is True and health["boards"] is True
            assert ask(a, "hi")[-1]["written_by"] == "model"
            assert b.get("/api/health").json()["ai"] is False
            assert ask(b, "Kelowna")[-1]["written_by"] == "records" and other.seen == []
    assert query(database, "SELECT usd FROM spend")[0][0] == pytest.approx(0.0011)


def test_the_rate_limit_is_shared_by_every_server(database, still_clock) -> None:
    with client(database_url=database, asks_per_minute=2) as a:
        with client(database_url=database, asks_per_minute=2) as b:
            ask(a, "a"), ask(b, "b")
            for c in (a, b):
                assert c.post("/api/ask", json={"session": SID, "question": "c"}).status_code == 429


def test_a_conversation_moves_between_servers(database) -> None:
    towns = ("Vernon", "Kelowna", "Penticton", "Kamloops")  # the latest three are offered, in order
    first = Script(use(*[call("check_place", place=t) for t in towns]), say("Looked at all of them: {{fire:D00001.name}}."))
    second = Script(say("Yes."))
    with client(first, database_url=database) as a, client(second, database_url=database) as b:
        ask(a, "Where are fires?")
        ask(b, "And now?")
    messages = second.seen[-1][1]
    assert any(m.get("content") == "Looked at all of them: Drill Ridge." for m in messages)
    about = json.loads(messages[-1]["content"].split("<context>")[1].removesuffix("</context>"))
    assert [r["place"] for r in about["looked_up_earlier"]] == list(towns[1:])
    [(key, busy)] = query(database, "SELECT id_hash, busy_until FROM conversations")
    assert key == db.hashed(SID) and busy is None


class Slow:
    """Triages at once, then holds the answer until told to finish."""

    def __init__(self) -> None:
        self.calling, self.finish = asyncio.Event(), asyncio.Event()

    async def complete(self, tier, *_, **__) -> Reply:
        if tier.name == "triage":
            return Reply(text='{"lane": "fast"}', usd=0.001)
        self.calling.set()
        await self.finish.wait()
        return Reply(tool_calls=say("Done.").tool_calls, usd=0.25)


@pytest.mark.parametrize("leave", ["while the model thinks", "while an event is sent", "dropped"])
@pytest.mark.parametrize("kind", ["memory", "postgres"])
def test_hanging_up_frees_the_conversation_and_the_call_is_still_paid(kind, leave, request) -> None:
    url = request.getfixturevalue("database") if kind == "postgres" else ""
    body = json.dumps({"session": SID, "question": "Kelowna?"}).encode()
    scope = {
        "type": "http", "asgi": {"version": "3.0", "spec_version": "2.3"}, "http_version": "1.1",
        "method": "POST", "scheme": "http", "path": "/api/ask", "raw_path": b"/api/ask",
        "query_string": b"", "root_path": "", "headers": [(b"content-type", b"application/json")],
        "client": ("10.0.0.1", 1), "server": ("test", 80),
    }

    async def go() -> None:
        model, sending = Slow(), asyncio.Event()
        settings = Settings(source="drill", database_url=url)
        app = create_app(settings, model)
        other = create_app(settings, Slow()) if url else app  # memory is one process
        if leave == "while an event is sent":
            model.finish.set()
        requests = [{"type": "http.request", "body": body, "more_body": False}]

        whole = anyio.CancelScope()  # "dropped": the server gives up on the whole request

        async def receive():
            if requests:
                return requests.pop()
            await (sending if leave == "while an event is sent" else model.calling).wait()
            async with httpx.AsyncClient(transport=httpx.ASGITransport(other), base_url="http://test") as c:
                refused = await c.post("/api/ask", content=body, headers={"Content-Type": "application/json"})
            assert (refused.status_code, refused.json()) == (409, {"detail": BUSY})
            if leave == "dropped":
                whole.cancel()
                await anyio.sleep_forever()
            return {"type": "http.disconnect"}

        async def send(message) -> None:
            if leave == "while an event is sent" and message["type"] == "http.response.body":
                sending.set()
                await asyncio.Event().wait()  # a reader who has stopped reading

        async with AsyncExitStack() as stack, asyncio.timeout(10):
            await stack.enter_async_context(app.router.lifespan_context(app))
            if other is not app:
                await stack.enter_async_context(other.router.lifespan_context(other))
            with whole:
                await app(scope, receive, send)
            if url:  # free at once, though the model may still be answering
                assert query(url, "SELECT busy_until FROM conversations") == [(None,)]
            model.finish.set()
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://test") as c:
                again = await c.post("/api/ask", content=body, headers={"Content-Type": "application/json"})
                assert again.status_code == 200
            if url:
                while query(url, "SELECT usd FROM spend")[0][0] < 0.25:
                    await asyncio.sleep(0.01)

    asyncio.run(go())


def test_a_reply_is_booked_when_cut_short_or_abandoned() -> None:
    async def go() -> None:
        store = db.MemoryStore()
        settings = Settings()
        tier = settings.tiers["main"]

        class Cut:
            async def complete(self, *_, **__) -> Reply:
                raise Truncated(Reply(usd=0.5))

        with pytest.raises(Truncated):
            await Metered(Cut(), DailyBudget(9, store)).complete(tier, [], [], timeout=1, max_tokens=1)
        assert await store.spent() == 0.5

        slow = Slow()
        metered = Metered(slow, DailyBudget(9, store))
        caller = asyncio.create_task(metered.complete(tier, [], [], timeout=1, max_tokens=1))
        await slow.calling.wait()
        caller.cancel()
        with pytest.raises(asyncio.CancelledError):
            await caller
        slow.finish.set()
        async with asyncio.timeout(5):
            while await store.spent() < 0.75:
                await asyncio.sleep(0.01)

    asyncio.run(go())


def test_spend_that_cannot_be_written_closes_the_budget_and_is_not_lost() -> None:
    class Flaky(db.MemoryStore):
        down = True

        async def add_spend(self, usd: float) -> None:
            if self.down:
                raise db.Unavailable
            await super().add_spend(usd)

    async def go() -> None:
        store = Flaky()
        budget = DailyBudget(1.0, store)
        await budget.add(0.4)
        await budget.add(0.4)
        assert not await budget.open()  # an unknown total buys nothing
        store.down = False
        assert await budget.open() and await store.spent() == pytest.approx(0.8)

    asyncio.run(go())


def test_with_the_database_down_records_answer_and_nothing_is_paid(monkeypatch, still_clock) -> None:
    monkeypatch.setattr(db, "CONNECT_SECONDS", 0.2)
    model = Script()
    with client(model, database_url=unreachable(), asks_per_minute=2) as c:
        assert c.get("/api/map").status_code == 200
        for path in ("/api/situation", "/api/plan"):
            assert c.post(path, json={"place": "Peachland"}).status_code == 200
        assert c.get("/api/health").json()["ai"] is False
        for _ in range(2):
            answer = ask(c, "Peachland?")[-1]
            assert answer["written_by"] == "records" and answer["usd"] == 0
            assert answer["situation"]["level"] == "inside_order"
        assert c.post("/api/ask", json={"session": SID, "question": "c"}).status_code == 429
    assert model.seen == []


def test_forwarding_headers_count_only_behind_vercel(monkeypatch, still_clock) -> None:
    monkeypatch.delenv("VERCEL", raising=False)
    c = client(asks_per_minute=1)

    def status(**headers) -> int:
        return c.post("/api/ask", json={"session": SID, "question": "hi"}, headers=headers).status_code

    assert status(**{"x-vercel-forwarded-for": "1.1.1.1"}) == 200
    assert status(**{"x-vercel-forwarded-for": "2.2.2.2", "x-forwarded-for": "3.3.3.3"}) == 429
    monkeypatch.setenv("VERCEL", "1")
    assert status(**{"x-vercel-forwarded-for": "4.4.4.4, 10.0.0.1"}) == 200
    assert status(**{"x-vercel-forwarded-for": "4.4.4.4"}) == 429
    assert status(**{"x-vercel-forwarded-for": "5.5.5.5"}) == 200
