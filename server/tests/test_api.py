from __future__ import annotations

import json

import pytest
from conftest import Script, call, say, use
from fastapi.testclient import TestClient
from firelens.api import create_app
from firelens.settings import Settings

SID = "0123456789abcdef"


def client(model=None, **settings) -> TestClient:
    return TestClient(create_app(Settings(source="drill", **settings), model))


def ask(c: TestClient, question: str, **extra):
    response = c.post("/api/ask", json={"session": SID, "question": question, **extra})
    assert response.status_code == 200, response.text
    return [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]


def test_map_and_place_checks_need_no_model() -> None:
    c = client()
    assert c.get("/api/health").json()["ai"] is False
    data = c.get("/api/map").json()
    assert data["source"] == "drill" and len(data["features"]) == 10
    assert c.post("/api/situation", json={"place": "Peachland"}).json()["level"] == "inside_order"
    point = {"label": "Home", "lat": 49.86, "lon": -119.6}
    body = c.post("/api/plan", json={"point": point, "needs": ["pets"]}).json()
    assert body["level"] == "inside_alert" and "DRILL" in body["message"]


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
    c = client(Script(say("Hello."), lane="fast"), daily_usd_cap=0.0005)
    assert ask(c, "hi")[-1]["written_by"] == "model"
    assert c.get("/api/health").json()["ai"] is False
    assert ask(c, "Kelowna")[-1]["written_by"] == "records"


@pytest.mark.parametrize("body", [{"session": "x", "question": "hi"}, {"session": SID, "question": ""}])
def test_validation(body) -> None:
    assert client().post("/api/ask", json=body).status_code == 422


def test_rate_limit() -> None:
    c = client(asks_per_minute=2)
    ask(c, "a"), ask(c, "b")
    assert c.post("/api/ask", json={"session": SID, "question": "c"}).status_code == 429
