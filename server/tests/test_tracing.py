"""What may leave for LangSmith, and what a trace holds. A local server stands in for LangSmith."""

from __future__ import annotations

import asyncio
import dataclasses
import json
import threading
import time
from collections.abc import Iterator
from email import message_from_bytes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest
from conftest import Script, call, say, turn, use
from fastapi.testclient import TestClient
from firelens import api, tracing
from firelens.api import create_app
from firelens.db import hashed
from firelens.feeds import DrillSource
from firelens.llm import ModelError
from firelens.settings import Settings
from langchain_core.runnables import RunnableLambda
from langchain_core.tracers.langchain import wait_for_all_tracers
from langsmith import run_trees
from langsmith.utils import get_env_var, tracing_is_enabled

from evals import run as evals

KEY = "lsv2_pt_fake000000000000"


class LangSmith(ThreadingHTTPServer):
    """Accepts what the SDK sends and keeps it."""

    daemon_threads = True

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _Handler)
        self.requests: list[tuple[str, str, bytes]] = []  # path, content type, body
        self.answering = threading.Event()  # cleared: take requests and say nothing
        self.answering.set()
        self.url = f"http://127.0.0.1:{self.server_port}"

    @property
    def sent(self) -> str:
        return b"".join(body for _, _, body in self.requests).decode()

    def runs(self) -> list[dict[str, Any]]:
        """Each run, put together from the parts it was posted and patched in."""
        found: dict[str, dict[str, Any]] = {}
        for path, content_type, body in self.requests:
            if path != "/runs/multipart":
                continue
            message = message_from_bytes(f"Content-Type: {content_type}\r\n\r\n".encode() + body)
            for part in message.get_payload():
                _, run_id, *field = part.get_param("name", header="content-disposition").split(".")
                data = json.loads(part.get_payload(decode=True))
                record = found.setdefault(run_id, {})
                record.update({field[0]: data} if field else data)
        return sorted(found.values(), key=lambda r: r["dotted_order"])

    def named(self, name: str) -> list[dict[str, Any]]:
        return [r for r in self.runs() if r["name"] == name]


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *args: Any) -> None:
        pass

    def _take(self) -> None:
        server: LangSmith = self.server  # type: ignore[assignment]
        body = self.rfile.read(int(self.headers.get("content-length") or 0))
        server.requests.append((self.path, self.headers.get("content-type", ""), body))
        server.answering.wait(10)
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.end_headers()
        self.wfile.write(b"{}")

    do_GET = do_POST = do_PATCH = _take


@pytest.fixture
def langsmith() -> Iterator[LangSmith]:
    server = LangSmith()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


def switched_on(monkeypatch, url: str) -> None:
    """Every variable that would normally start tracing."""
    for name, value in {
        "LANGSMITH_TRACING": "true", "LANGSMITH_TRACING_V2": "true", "LANGCHAIN_TRACING_V2": "true",
        "LANGSMITH_API_KEY": KEY, "LANGSMITH_ENDPOINT": url,
    }.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(run_trees, "_CLIENT", None)  # the SDK's own client, made from these
    get_env_var.cache_clear()


def looks_up(place: str = "Peachland") -> Script:
    """Looks a place up, writes a draft that fails the checks, then one that passes."""
    return Script(use(call("check_place", place=place)), say("There are 5 fires."), say("See the card above."))


def test_with_live_records_nothing_is_sent_whatever_the_environment_says(monkeypatch, langsmith) -> None:
    switched_on(monkeypatch, langsmith.url)
    monkeypatch.setenv("FIRELENS_SOURCE", "live")
    records = DrillSource("drill")
    records.name = "live"  # official records, as far as anything downstream can tell
    monkeypatch.setattr(api, "LiveSource", lambda client: records)
    assert tracing_is_enabled()
    with TestClient(create_app(Settings(database_url=""), looks_up())) as c:
        body = {"session": "sess-abcdefgh12345678", "question": "We live at 1435 Water St in Peachland"}
        assert "See the card above." in c.post("/api/ask", json=body).text  # boards: see test_builder.py
    wait_for_all_tracers()
    assert langsmith.requests == []
    RunnableLambda(str).invoke(1)  # the control: these variables alone do send
    wait_for_all_tracers()
    assert langsmith.requests


@pytest.mark.parametrize("source,records,on,key", [
    ("live", "drill", True, KEY),  # FIRELENS_SOURCE says live
    ("drill", "live", True, KEY),  # the records in hand are live
    ("drill", "drill", False, KEY),  # tracing not turned on
    ("drill", "drill", True, ""),  # no key
])
def test_every_condition_is_needed(monkeypatch, langsmith, drill, source, records, on, key) -> None:
    switched_on(monkeypatch, langsmith.url)
    snapshot = dataclasses.replace(drill, source=records)
    answer, _ = turn(
        "Peachland?", looks_up(), snapshot, source=source, tracing=on, langsmith_key=key,
        langsmith_endpoint=langsmith.url,
    )
    wait_for_all_tracers()
    assert answer["written_by"] == "model" and langsmith.requests == []


def test_a_drill_turn_shows_the_route_calls_tools_checks_and_ending(monkeypatch, langsmith, drill) -> None:
    answer, _ = turn(
        "Peachland?", looks_up(), drill, source="drill", tracing=True, langsmith_key=KEY,
        langsmith_endpoint=langsmith.url,
    )
    runs = {r["id"]: r for r in langsmith.runs()}
    (root,) = [r for r in runs.values() if not r.get("parent_run_id")]
    assert (root["name"], root["inputs"]["question"]) == ("turn", "Peachland?")
    assert all(r["trace_id"] == root["id"] and r["end_time"] for r in runs.values())

    nodes = [r["name"] for r in runs.values() if r["extra"]["metadata"].get("langgraph_node") == r["name"]
             and r["name"] != "__start__"]
    assert nodes == ["front", "model", "tools", "model", "check", "model", "check", "publish"]

    calls = [r for r in runs.values() if r["run_type"] == "llm"]
    assert [r["name"] for r in calls] == ["front model", "main model", "main model", "main model"]
    for hop, traced in zip(answer["route"], calls, strict=True):
        assert traced["extra"]["metadata"]["ls_model_name"] == hop["model"]
        usage = traced["outputs"]["usage_metadata"]
        assert (usage["input_tokens"], usage["output_tokens"]) == (hop["tokens_in"], hop["tokens_out"])
        assert usage["total_cost"] == hop["usd"] and traced["start_time"] <= traced["end_time"]
        assert runs[traced["parent_run_id"]]["name"] in ("front", "model")

    (tool,) = [r for r in runs.values() if r["run_type"] == "tool"]
    assert (tool["name"], json.loads(tool["inputs"]["arguments"])) == ("check_place", {"place": "Peachland"})
    assert tool["outputs"]["result"]["level"] == "inside_order"
    assert runs[tool["parent_run_id"]]["name"] == "tools"

    checks = [r["outputs"]["problems"] for r in runs.values() if r["name"] == "checks"]
    assert checks[0] and "typed by hand" in checks[0][0] and checks[1] == []

    ended = root["outputs"]
    assert (ended["written_by"], ended["level"], ended["place"]) == ("model", "inside_order", "Peachland")
    assert [h["tier"] for h in ended["route"]] == ["front", "main", "main", "main"] and not root.get("error")


def test_a_trace_holds_no_keys_session_or_addresses(monkeypatch, langsmith) -> None:
    for name, value in {"VERCEL": "1", "LANGSMITH_TRACING": "true", "LANGSMITH_API_KEY": KEY,
                        "LANGSMITH_ENDPOINT": langsmith.url}.items():
        monkeypatch.setenv(name, value)
    secrets = ["sk-or-v1-0123456789abcdef", "postgresql://someone:hunter2@db.invalid/firelens", "cron-s3cret-value"]
    model = Script(
        use(call("check_place", place="1435 Water St, Kelowna")), ModelError(f"401 for key {secrets[0]} at {secrets[1]}"),
        say("See the card above. {{fire:D00001.name}} is nearby."),
    )
    settings = Settings(
        source="drill", database_url="", api_key=secrets[0], cron_secret=secrets[2], hosted=False
    )
    home = {"label": "1435 Water St, Kelowna", "lat": 49.88123, "lon": -119.49456, "exact": True}
    body = {
        "session": "sess-abcdefgh12345678",
        "question": "I am at 1435 Water Street, V1Y 1J4. Text 250-555-0199 or me@example.org. Key " + secrets[2],
        "saved": [home], "pin": {"label": "my pin", "lat": 49.77001, "lon": -119.73002},
    }
    with TestClient(create_app(settings, model)) as c:
        answer = c.post("/api/ask", json=body, headers={"x-vercel-forwarded-for": "203.0.113.77"})
        assert "See the card above." in answer.text and "1435-water-st-kelowna" not in langsmith.sent
    (tool,) = langsmith.named("check_place")
    assert tool["outputs"]["result"]["place"] == "[hidden], Kelowna" and "[hidden]" in langsmith.sent
    for leak in [
        *secrets, "hunter2", KEY, body["session"], hashed(body["session"]), "203.0.113.77",
        hashed("ask:203.0.113.77"), "1435 Water", "V1Y 1J4", "555-0199", "me@example.org",
        "49.88123", "119.49456", "49.77001", "119.73002",
    ]:
        assert leak not in langsmith.sent, leak


def test_a_trace_holds_no_earlier_coordinates(monkeypatch, langsmith) -> None:
    switched_on(monkeypatch, langsmith.url)
    settings = Settings(source="drill", database_url="", hosted=False)
    model = Script(say("Ask about a place in B.C."))
    body = {
        "session": "sess-earlier12345678",
        "question": "How big is the fire?",
        "earlier": [{"label": "1 Drill Rd, West Kelowna, BC", "lat": 49.86123, "lon": -119.60456, "exact": True}],
    }
    with TestClient(create_app(settings, model)) as c:
        response = c.post("/api/ask", json=body)
        assert response.status_code == 200
    for leak in ("49.86123", "119.60456"):
        assert leak not in langsmith.sent, leak


def test_a_street_address_is_hidden_as_typed_and_in_a_place_key() -> None:
    hidden = tracing._mask(
        {"1435-water-st-kelowna": ["at 12-1435 water st.", "{{count.fires@1435-water-st-kelowna}}"]}, ()
    )
    assert "water" not in json.dumps(hidden)
    for kept in ("Drill Ridge is 12.4 km from Peachland", "Records from Aug 14, 2026, 10:00", "Highway 97 is open"):
        assert tracing._mask(kept, ()) == kept


def test_a_phone_number_is_hidden_however_written_and_a_commit_id_is_kept() -> None:
    for number in ("250-555-0199", "(250) 555-0199", "2505550199", "+12505550199", "1 250 555 0199", "at250.555.0199"):
        assert "0199" not in tracing._mask(f"Text {number}.", ()), number
    commit = "c5982505550199af03d1e6b7a8c9d0e1f2a3b4c5"
    assert tracing._mask(commit, ()) == commit


def test_an_eval_case_carries_what_was_tested_and_a_failed_one_can_be_opened(monkeypatch, langsmith) -> None:
    switched_on(monkeypatch, langsmith.url)
    monkeypatch.delenv("FIRELENS_SOURCE", raising=False)  # as when run by hand
    monkeypatch.setattr(evals, "OpenRouter", lambda client, key: None)  # no model: records answer, nothing paid
    case = evals.load_cases("dev")[0]
    done = asyncio.run(evals.live("routed", [case], 1, 0.01, 1))
    (result,) = done["results"]
    assert not result["passed"]
    (root,) = langsmith.named("case")
    assert result["trace"] == root["id"]
    about, mark = root["extra"]["metadata"], done["fingerprint"]
    assert {k: about[k] for k in ("case_id", "split", "policy", "commit", "passed")} == {
        "case_id": case["id"], "split": "dev", "policy": "routed", "commit": mark["commit"], "passed": False,
    }
    assert root["outputs"]["findings"] and not root["outputs"]["passed"]
    turns = langsmith.named("turn")
    assert len(turns) == len(case["turns"]) and all(t["parent_run_id"] == root["id"] for t in turns)


def test_a_langsmith_that_does_not_answer_delays_a_turn_only_briefly(monkeypatch, langsmith, drill) -> None:
    monkeypatch.setattr(tracing, "FLUSH_SECONDS", 0.5)
    langsmith.answering.clear()
    on = {"source": "drill", "tracing": True, "langsmith_key": KEY, "langsmith_endpoint": langsmith.url}
    started = time.monotonic()
    answer, _ = turn("Peachland?", looks_up(), drill, **on)
    assert answer["written_by"] == "model" and time.monotonic() - started < 5
    langsmith.answering.set()  # let the client finish before the server goes
    tracing.client_for(Settings(**on), "drill").flush(10)
