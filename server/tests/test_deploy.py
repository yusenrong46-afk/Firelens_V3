# ruff: noqa: F811  (fixtures imported from pg.py are named again as parameters)
"""What a deployment relies on: vercel.json, the function's entry file, the daily call, the build step."""

from __future__ import annotations

import importlib.util
import json
import os
import re
import stat
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import Script
from fastapi.testclient import TestClient
from firelens import api, db
from firelens.api import create_app
from firelens.settings import Settings
from pg import database, empty_database, query, unreachable  # noqa: F401

ROOT = Path(__file__).resolve().parents[2]
VERCEL = json.loads((ROOT / "vercel.json").read_text())
FUNCTION = VERCEL["functions"]["api/index.py"]


def app(**settings) -> TestClient:
    return TestClient(create_app(Settings(source="drill", **{"database_url": "", **settings})))


def ruled(path: str, key: str) -> list[str]:
    """The values vercel.json's header rules give `path`. Its sources are also plain regexes."""
    return [
        h["value"] for rule in VERCEL["headers"] if re.fullmatch(rule["source"], path)
        for h in rule["headers"] if h["key"] == key
    ]


@pytest.mark.parametrize("path", ["/", "/index.html", "/boards", "/b/AbC_1-x", "/assets/index-1.js", "/api/map"])
def test_this_server_and_the_cdn_send_the_same_security_headers(path) -> None:
    sent = app().get(path).headers
    for key in ("Content-Security-Policy", "X-Content-Type-Options", "X-Frame-Options", "Referrer-Policy"):
        (value,) = ruled(path, key)
        assert sent[key] == value


def test_hashed_files_are_kept_for_good_and_the_page_is_asked_for_again() -> None:
    assert ruled("/assets/index-1.js", "Cache-Control") == ["public, max-age=31536000, immutable"]
    for page in ("/", "/index.html", "/boards", "/b/AbC_1-x"):
        assert ruled(page, "Cache-Control") == ["no-cache"]
    assert ruled("/api/boards/x", "Cache-Control") == []  # the function says


def test_the_policy_allows_the_map_its_hosts_and_no_others() -> None:
    policy = dict(part.split(" ", 1) for part in ruled("/", "Content-Security-Policy")[0].split("; "))
    used = re.findall(r'(?:https|fonts)://([a-z0-9.-]+)', (ROOT / "web/src/mapStyle.ts").read_text())
    allowed = {re.sub(r"^https://([^/]+).*", r"\1", s) for s in policy["connect-src"].split() if s != "'self'"}
    assert allowed == set(used) - {"www.w3.org"}
    assert policy["default-src"] == policy["frame-ancestors"] == "'none'"
    assert "unsafe" not in json.dumps(policy) and "*" not in json.dumps(policy)


def test_the_function_runs_in_montreal_for_long_enough_to_build_a_board_and_save_it() -> None:
    assert VERCEL["regions"] == ["yul1"]
    held = Settings().build_seconds + 60  # build_api.py: how long one step may hold its draft
    assert held <= FUNCTION["maxDuration"] <= 300  # the most the free plan allows


def test_the_cdn_serves_the_pages_and_the_function_the_api() -> None:
    rewrites = {r["source"]: r["destination"] for r in VERCEL["rewrites"]}
    assert rewrites == {"/api/(.*)": "/api/index", "/boards": "/index.html", "/b/:id": "/index.html"}
    assert VERCEL["outputDirectory"] == "web/dist" and VERCEL["buildCommand"] == "make vercel-build"
    paths = app().app.openapi()["paths"]
    assert all(path.startswith("/api/") for path in paths)  # nothing else would reach the function


def test_the_function_leaves_out_only_what_it_does_not_read() -> None:
    patterns = FUNCTION["excludeFiles"].strip("{}").split(",")

    def left_out(path: str) -> bool:
        return any(
            f"/{p[3:-3]}/" in f"/{path}" if p.startswith("**/") else path.startswith(p.removesuffix("**"))
            for p in patterns
        )

    assert FUNCTION["includeFiles"] == "vercel.json"  # serving.py reads the security headers from it
    needed = ["api/index.py", "vercel.json", "pyproject.toml", "uv.lock"]
    needed += [str(f.relative_to(ROOT)) for f in (ROOT / "server/firelens").rglob("*")
               if f.is_file() and "__pycache__" not in f.parts]
    assert [p for p in needed if left_out(p)] == []
    for path in ("evals/run.py", "web/node_modules/a/b.js", "web/dist/index.html", "server/tests/pg.py",
                 "docs/BOARDS.md", "server/firelens/__pycache__/api.pyc"):
        assert left_out(path), path


def test_the_entry_file_is_the_app(monkeypatch) -> None:
    monkeypatch.setenv("VERCEL", "")  # so that what the file sets is undone afterwards
    monkeypatch.delenv("VERCEL")
    monkeypatch.setenv("FIRELENS_SOURCE", "drill")
    monkeypatch.setenv("DATABASE_URL", "")
    monkeypatch.setattr(sys, "path", list(sys.path))
    spec = importlib.util.spec_from_file_location("vercel_entry", ROOT / "api" / "index.py")
    assert spec and spec.loader
    entry = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(entry)
    with TestClient(entry.app) as c:
        assert c.get("/api/health").json()["source"] == "drill"
    assert os.environ["VERCEL"] == "1"


def test_on_vercel_there_is_no_paid_call_without_a_database_to_count_it(database) -> None:
    for hosted, url, on in [(True, "", False), (True, database, True), (False, "", True)]:
        settings = Settings(source="drill", database_url=url, hosted=hosted)
        with TestClient(create_app(settings, Script())) as c:
            assert c.get("/api/health").json()["ai"] is on, (hosted, bool(url))


def call(client: TestClient, authorization: str | None):
    headers = {} if authorization is None else {"Authorization": authorization}
    return client.get("/api/cron/cleanup", headers=headers)


@pytest.mark.parametrize("secret,sent", [
    ("", None), ("", "Bearer "), ("", "Bearer anything"),
    ("s3cret", None), ("s3cret", "Bearer wrong"), ("s3cret", "s3cret"), ("s3cret", "Bearer s3cret "),
    ("s3cret", "bearer s3cret"), ("s3cret", "Bearer s3cré"),
])
def test_without_the_secret_there_is_no_cleanup_route(monkeypatch, secret, sent) -> None:
    async def never(url: str) -> None:
        raise AssertionError("cleaned up")

    monkeypatch.setattr(api, "cleanup", never)
    c = app(cron_secret=secret, database_url=unreachable())
    headers = {} if sent is None else {"Authorization": sent.encode("latin-1")}
    response = c.get("/api/cron/cleanup", headers=headers)
    assert (response.status_code, response.json()) == (404, c.get("/api/nothing").json())


def test_the_daily_call_cleans_up_and_answers_with_counts(database) -> None:
    query(database, "INSERT INTO rate_limits VALUES ('old', now() - interval '2 days', 1), ('new', now(), 1)")
    with app(cron_secret="s3cret", database_url=database) as c:
        response = call(c, "Bearer s3cret")
    assert response.json() == {"conversations": 0, "boards": 0, "rate_limits": 1, "drafts": 0}
    assert query(database, "SELECT key_hash FROM rate_limits") == [("new",)]


def test_a_cleanup_that_cannot_run_says_so_and_no_more(monkeypatch, caplog) -> None:
    monkeypatch.setattr(db, "CONNECT_SECONDS", 2)
    assert call(app(cron_secret="s3cret"), "Bearer s3cret").status_code == 503  # no database: not "0 deleted"
    response = call(app(cron_secret="s3cret", database_url=unreachable()), "Bearer s3cret")
    assert (response.status_code, response.json()) == (503, {"detail": "The database is unavailable."})
    assert "s3cret" not in caplog.text and "127.0.0.1" not in caplog.text


@pytest.fixture
def build_step(tmp_path):
    """`make vercel-migrate` with a stand-in for uv that notes how it was called."""
    stand_in = tmp_path / "uv"
    stand_in.write_text('#!/bin/sh\necho "$@" >> "$0.calls"\nexit "${UV_EXIT:-0}"\n')
    stand_in.chmod(stand_in.stat().st_mode | stat.S_IEXEC)

    def run(**env: str) -> tuple[subprocess.CompletedProcess[str], str]:
        clean = {k: v for k, v in os.environ.items() if k not in ("DATABASE_URL", "MAKEFLAGS")}
        done = subprocess.run(
            ["make", "vercel-migrate"], cwd=ROOT, capture_output=True, text=True, timeout=30,
            env={**clean, "PATH": f"{tmp_path}:{os.environ['PATH']}", **env},
        )
        calls = tmp_path / "uv.calls"
        return done, calls.read_text() if calls.exists() else ""

    return run


def test_with_no_database_the_build_skips_migrations_and_says_so(build_step) -> None:
    done, calls = build_step()
    assert done.returncode == 0 and "DATABASE_URL is not set: skipping migrations." in done.stdout
    assert calls == ""


def test_the_build_migrates_and_fails_when_that_does(build_step) -> None:
    url = "postgresql://someone:s3cret@db.invalid/firelens"
    done, calls = build_step(DATABASE_URL=url)
    assert done.returncode == 0 and calls == "run --frozen --no-dev python -m firelens.db migrate\n"
    failed, _ = build_step(DATABASE_URL=url, UV_EXIT="1")
    assert failed.returncode != 0
    assert "s3cret" not in done.stdout + done.stderr + failed.stdout + failed.stderr
