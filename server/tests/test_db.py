# ruff: noqa: F811  (fixtures imported from pg.py are named again as parameters)
"""Migrations, and the shared state in both its forms."""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from collections.abc import Awaitable, Callable
from pathlib import Path

import pytest
from firelens import db
from firelens.db import Busy, MemoryStore, PostgresStore, Store, Unavailable, hashed
from pg import database, empty_database, query, unreachable  # noqa: F401

FIRST = "001_boards_and_shared_state.sql"
FILES = [FIRST, "002_drafts.sql"]


def on_postgres[T](url: str, body: Callable[[Store], Awaitable[T]]) -> T:
    async def go() -> T:
        pool = db.make_pool(url)
        await pool.open()
        try:
            return await body(PostgresStore(pool))
        finally:
            await pool.close()

    return asyncio.run(go())


@pytest.fixture(params=["memory", "postgres"])
def on_store(request: pytest.FixtureRequest) -> Callable:
    if request.param == "memory":
        return lambda body: asyncio.run(body(MemoryStore()))
    url = request.getfixturevalue("database")
    return lambda body: on_postgres(url, body)


def test_migrations_apply_once(empty_database) -> None:
    assert asyncio.run(db.migrate(empty_database)) == FILES
    assert asyncio.run(db.migrate(empty_database)) == []
    assert query(empty_database, "SELECT name FROM migrations ORDER BY 1") == [(f,) for f in FILES]
    assert query(empty_database, "SELECT count(*) FROM boards") == [(0,)]
    assert query(empty_database, "SELECT count(*) FROM checkpoints") == [(0,)]  # LangGraph's own


def test_migrations_apply_once_when_run_together(empty_database) -> None:
    async def together() -> list[list[str]]:
        return await asyncio.gather(*(db.migrate(empty_database) for _ in range(4)))

    assert sorted(asyncio.run(together())) == [[], [], [], FILES]


def test_the_commands_from_two_processes(empty_database) -> None:
    env = os.environ | {"DATABASE_URL": empty_database, "PYTHONPATH": str(Path(db.__file__).parents[1])}

    def command(name: str) -> subprocess.Popen[str]:
        return subprocess.Popen(
            [sys.executable, "-m", "firelens.db", name], env=env, text=True, stdout=subprocess.PIPE
        )

    both = [command("migrate"), command("migrate")]
    said = sorted(p.communicate(timeout=30)[0].strip() for p in both)
    assert said == [f"applied: {', '.join(FILES)}", "applied: nothing new"]
    assert [p.returncode for p in both] == [0, 0]
    tidy = command("cleanup")
    assert "0 boards" in tidy.communicate(timeout=30)[0] and tidy.returncode == 0


def test_commands_need_a_database_and_never_print_its_password(monkeypatch, capsys) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert db.main(["migrate"]) == 2
    for url in (unreachable(), "postgresql://u:s3cret@[broken", "password=s3cret nonsense"):
        monkeypatch.setenv("DATABASE_URL", url)
        assert db.main(["migrate"]) == 1
    out = capsys.readouterr()
    assert "s3cret" not in out.out + out.err


def test_cleanup_deletes_only_what_has_expired(database) -> None:
    query(database, "INSERT INTO conversations (id_hash, used_at) VALUES"
                    " ('old', now() - interval '25 hours'), ('new', now() - interval '23 hours')")
    query(database, "INSERT INTO conversations (id_hash, used_at, busy_until) VALUES"
                    " ('answering', now() - interval '25 hours', now() + interval '30 seconds')")
    query(database, "INSERT INTO boards (id, edit_hash, version, spec, opened_at) VALUES"
                    " ('old', 'h', 1, '{}', now() - interval '181 days'),"
                    " ('new', 'h', 1, '{}', now() - interval '179 days')")
    query(database, "INSERT INTO board_versions (board_id, version, spec) VALUES ('old', 1, '{}'), ('new', 1, '{}')")
    query(database, "INSERT INTO rate_limits VALUES ('old', now() - interval '2 days', 1), ('new', now(), 1)")
    assert asyncio.run(db.cleanup(database)) == {"conversations": 1, "boards": 1, "rate_limits": 1, "drafts": 0}
    assert query(database, "SELECT id_hash FROM conversations ORDER BY 1") == [("answering",), ("new",)]
    assert query(database, "SELECT board_id FROM board_versions") == [("new",)]
    assert query(database, "SELECT key_hash FROM rate_limits") == [("new",)]


def test_one_turn_at_a_time_and_the_state_comes_back(on_store) -> None:
    async def body(store: Store) -> None:
        first = await store.claim("k")
        assert first.state is None
        with pytest.raises(Busy):
            await store.claim("k")
        assert (await store.claim("other")).state is None
        await store.release(first, {"history": ["hi"]})
        second = await store.claim("k")
        assert second.state == {"history": ["hi"]}
        await store.release(first, {"history": ["late"]})  # an overrun turn holds nothing now
        with pytest.raises(Busy):
            await store.claim("k")
        await store.release(second, {"history": ["hi", "again"]})
        assert (await store.claim("k")).state == {"history": ["hi", "again"]}

    on_store(body)


def test_a_turn_that_never_ended_frees_its_conversation(on_store, monkeypatch) -> None:
    monkeypatch.setattr(db, "BUSY_SECONDS", 0)

    async def body(store: Store) -> None:
        await store.claim("k")
        await store.claim("k")

    on_store(body)


def test_spend_adds_up(on_store) -> None:
    async def body(store: Store) -> None:
        assert await store.spent() == 0
        await asyncio.gather(*(store.add_spend(0.25) for _ in range(8)))
        assert await store.spent() == pytest.approx(2.0)

    on_store(body)


def test_limits_count_fixed_windows(on_store, monkeypatch) -> None:
    now = [1_000_020.0]  # the start of a minute
    monkeypatch.setattr(db, "clock", lambda: now[0])

    async def body(store: Store) -> None:
        assert [await store.hit("a", 2, 60) for _ in range(3)] == [True, True, False]
        assert await store.hit("b", 2, 60)
        now[0] += 59
        assert not await store.hit("a", 2, 60)
        now[0] += 1
        assert await store.hit("a", 2, 60)
        counted = await asyncio.gather(*(store.hit("c", 5, 3600) for _ in range(12)))
        assert sum(counted) == 5

    on_store(body)


def test_yesterdays_spend_and_old_conversations_do_not_carry_over(database) -> None:
    query(database, "INSERT INTO spend VALUES ((now() AT TIME ZONE 'utc')::date - 1, 99)")
    query(database, "INSERT INTO conversations (id_hash, state, used_at) VALUES"
                    " ('k', '{\"history\": []}', now() - interval '25 hours')")

    async def body(store: Store) -> None:
        assert await store.spent() == 0
        assert (await store.claim("k")).state is None

    on_postgres(database, body)


def test_a_null_character_does_not_lose_the_conversation(database) -> None:
    async def body(store: Store) -> None:
        await store.release(await store.claim("k"), {"history": [{"content": "a\x00b"}]})
        assert (await store.claim("k")).state == {"history": [{"content": "ab"}]}

    on_postgres(database, body)


def test_a_database_that_is_down_is_unavailable_not_empty(monkeypatch) -> None:
    monkeypatch.setattr(db, "CONNECT_SECONDS", 0.2)

    async def body(store: Store) -> None:
        for call in (store.claim("k"), store.spent(), store.add_spend(1), store.hit("k", 1, 60)):
            with pytest.raises(Unavailable):
                await call

    on_postgres(unreachable(), body)


def test_secrets_are_stored_as_hashes() -> None:
    assert hashed("token") != "token" and len(hashed("token")) == 64
