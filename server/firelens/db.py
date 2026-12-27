"""The database, and the state that several servers must agree on.

Conversations, today's spend and rate limits live in Postgres when DATABASE_URL is set, so any
server can take the next request, and in this process's memory when it is not. A database that
cannot be reached raises `Unavailable`: callers degrade, and never guess. Boards being drafted
need the database: who may act on one is in `drafts`, the work itself in LangGraph's checkpoints.

  python -m firelens.db migrate    apply the SQL in migrations/, each file once, and LangGraph's
  python -m firelens.db cleanup    delete what has expired

Neon pools per transaction, so nothing here may outlive one: no session locks, LISTEN or SET.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import logging
import secrets
import sys
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from importlib import resources
from typing import Any, Protocol

import psycopg
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool

from .settings import Settings

log = logging.getLogger(__name__)

CONNECT_SECONDS = 5.0  # before the database counts as down; a sleeping Neon one wakes in this time
POOL_SIZE = 4  # per pool, per server: many short-lived servers share the database's pooler
IDLE_SECONDS = 30.0  # unused connections are closed, one each time this passes
BUSY_SECONDS = 60  # a turn that crashed frees its conversation after this
KEEP_CONVERSATION = timedelta(hours=24)
KEEP_BOARD = timedelta(days=180)  # since it was last opened
KEEP_LIMITS = timedelta(days=1)
KEEP_DRAFT = timedelta(hours=24)  # since it was started
MAX_IN_MEMORY = 500  # conversations
MIGRATION_LOCK = 4_607_001  # any fixed number; held only by the migrating transaction
CHECKPOINT_LOCK = 4_607_002  # likewise, for LangGraph's tables
CHECKPOINTS = ("checkpoints", "checkpoint_blobs", "checkpoint_writes")  # LangGraph's, keyed by thread_id

clock = time.time  # places rate-limit windows. A name, so tests can hold it still.


class Unavailable(RuntimeError):
    """The database is configured and did not answer."""


class Busy(RuntimeError):
    """Another request is answering in this conversation."""


def hashed(secret: str) -> str:
    """Tokens, session ids and addresses are stored only like this."""
    return hashlib.sha256(secret.encode()).hexdigest()


def without_nul(value: Any) -> Any:
    """Postgres cannot store the null character, and it never means anything."""
    if isinstance(value, str):
        return value.replace("\x00", "")
    if isinstance(value, dict):
        return {without_nul(k): without_nul(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [without_nul(v) for v in value]
    return value


def make_pool(url: str) -> AsyncConnectionPool:
    """Small, opened by the app. Nothing is prepared: a transaction pooler may change servers."""
    return _pool(url)


def make_checkpoint_pool(url: str) -> AsyncConnectionPool:
    """For LangGraph's checkpointer, which wants every statement committed and rows as dicts."""
    return _pool(url, autocommit=True, row_factory=dict_row)


def _pool(url: str, **connection: Any) -> AsyncConnectionPool:
    return AsyncConnectionPool(
        url, min_size=0, max_size=POOL_SIZE, max_idle=IDLE_SECONDS, open=False,
        timeout=CONNECT_SECONDS, reconnect_timeout=CONNECT_SECONDS,
        check=AsyncConnectionPool.check_connection,  # idle connections die between requests
        kwargs={**connection, "prepare_threshold": None, "connect_timeout": max(2, int(CONNECT_SECONDS))},
    )


@asynccontextmanager
async def transaction(pool: AsyncConnectionPool) -> AsyncIterator[psycopg.AsyncConnection]:
    """One transaction. Every database failure leaves here as `Unavailable`."""
    try:
        async with pool.connection() as connection:
            yield connection
    except psycopg.Error as error:  # the message can quote values, so only the kind is logged
        log.warning("database unavailable: %s", type(error).__name__)
        raise Unavailable from None


@dataclass(frozen=True)
class Claim:
    """One turn's hold on one conversation."""

    key: str
    state: dict[str, Any] | None
    until: Any  # release must match it, so a turn that overran cannot undo a newer one


class Store(Protocol):
    async def claim(self, key: str) -> Claim: ...
    async def release(self, claim: Claim, state: dict[str, Any]) -> None: ...
    async def spent(self) -> float: ...  # today, UTC
    async def add_spend(self, usd: float) -> None: ...
    async def hit(self, key: str, most: int, seconds: int) -> bool: ...  # False: over the limit


@dataclass
class _Talk:
    state: str = "null"  # as JSON, so memory and Postgres hand back the same thing
    until: float = 0.0
    used: float = 0.0


class MemoryStore:
    """For one process with no database."""

    def __init__(self) -> None:
        self._talks: dict[str, _Talk] = {}
        self._hits: dict[tuple[str, float], int] = {}  # (key, end of window)
        self._day, self._usd = datetime.now(UTC).date(), 0.0

    async def claim(self, key: str) -> Claim:
        now = time.monotonic()
        idle = {k: t.used for k, t in self._talks.items() if t.until <= now and k != key}
        for old in [k for k, used in idle.items() if now - used > KEEP_CONVERSATION.total_seconds()]:
            del self._talks[old], idle[old]
        if key not in self._talks and len(self._talks) >= MAX_IN_MEMORY and idle:
            del self._talks[min(idle, key=idle.__getitem__)]
        talk = self._talks.setdefault(key, _Talk())
        if talk.until > now:
            raise Busy
        talk.until, talk.used = now + BUSY_SECONDS, now
        return Claim(key, json.loads(talk.state), talk.until)

    async def release(self, claim: Claim, state: dict[str, Any]) -> None:
        talk = self._talks.get(claim.key)
        if talk and talk.until == claim.until:
            talk.state, talk.until, talk.used = json.dumps(state), 0.0, time.monotonic()

    def _today(self) -> None:
        if (today := datetime.now(UTC).date()) != self._day:
            self._day, self._usd = today, 0.0

    async def spent(self) -> float:
        self._today()
        return self._usd

    async def add_spend(self, usd: float) -> None:
        self._today()
        self._usd += usd

    async def hit(self, key: str, most: int, seconds: int) -> bool:
        now = clock()
        self._hits = {k: n for k, n in self._hits.items() if k[1] > now}
        window = (key, (now // seconds + 1) * seconds)
        self._hits[window] = self._hits.get(window, 0) + 1
        return self._hits[window] <= most


class PostgresStore:
    """The same, shared by every server. Each method is one atomic statement."""

    def __init__(self, pool: AsyncConnectionPool) -> None:
        self.pool = pool

    async def _one(self, sql: str, values: tuple[Any, ...] = ()) -> tuple[Any, ...] | None:
        async with transaction(self.pool) as db:
            cursor = await db.execute(sql, values)
            return await cursor.fetchone() if cursor.description else None

    async def claim(self, key: str) -> Claim:
        row = await self._one(
            "INSERT INTO conversations AS c (id_hash, busy_until)"
            " VALUES (%s, now() + make_interval(secs => %s))"
            " ON CONFLICT (id_hash) DO UPDATE SET busy_until = excluded.busy_until, used_at = now(),"
            " state = CASE WHEN c.used_at > now() - %s THEN c.state END"
            " WHERE c.busy_until IS NULL OR c.busy_until <= now()"
            " RETURNING state, busy_until",
            (key, BUSY_SECONDS, KEEP_CONVERSATION),
        )
        if row is None:
            raise Busy
        return Claim(key, row[0], row[1])

    async def release(self, claim: Claim, state: dict[str, Any]) -> None:
        await self._one(
            "UPDATE conversations SET state = %s, busy_until = NULL, used_at = now()"
            " WHERE id_hash = %s AND busy_until = %s",
            (Jsonb(without_nul(state)), claim.key, claim.until),
        )

    async def spent(self) -> float:
        row = await self._one("SELECT usd FROM spend WHERE day = (now() AT TIME ZONE 'utc')::date")
        return row[0] if row else 0.0

    async def add_spend(self, usd: float) -> None:
        await self._one(
            "INSERT INTO spend AS s (day, usd) VALUES ((now() AT TIME ZONE 'utc')::date, %s)"
            " ON CONFLICT (day) DO UPDATE SET usd = s.usd + excluded.usd",
            (usd,),
        )

    async def hit(self, key: str, most: int, seconds: int) -> bool:
        row = await self._one(
            "INSERT INTO rate_limits AS r (key_hash, window_start, hits) VALUES (%s, %s, 1)"
            " ON CONFLICT (key_hash, window_start) DO UPDATE SET hits = r.hits + 1 RETURNING hits",
            (key, datetime.fromtimestamp(clock() // seconds * seconds, UTC)),
        )
        assert row is not None
        return row[0] <= most


@dataclass(frozen=True)
class DraftClaim:
    """One step's hold on one draft."""

    id: str
    board_id: str | None  # the board being edited; None: a new one
    until: Any  # releasing or using up the draft must match it


class Drafts:
    """Who may act on a draft, and that only one step of it runs at a time, on whichever server."""

    def __init__(self, pool: AsyncConnectionPool) -> None:
        self.pool = pool

    async def create(self, token_hash: str, board_id: str | None, seconds: float) -> DraftClaim:
        """A new draft, already claimed for its first step."""
        draft_id = secrets.token_urlsafe(12)
        async with transaction(self.pool) as db:
            cursor = await db.execute(
                "INSERT INTO drafts (id, token_hash, board_id, busy_until)"
                " VALUES (%s, %s, %s, now() + make_interval(secs => %s)) RETURNING busy_until",
                (draft_id, token_hash, board_id, seconds),
            )
            row = await cursor.fetchone()
        assert row is not None
        return DraftClaim(draft_id, board_id, row[0])

    async def claim(self, draft_id: str, token_hash: str, seconds: float) -> DraftClaim | None:
        """None: no such draft, wrong token or expired. `Busy`: another step is running."""
        mine = " WHERE id = %s AND token_hash = %s AND created_at > now() - %s"
        values = (draft_id, token_hash, KEEP_DRAFT)
        async with transaction(self.pool) as db:
            cursor = await db.execute(
                "UPDATE drafts SET busy_until = now() + make_interval(secs => %s)" + mine
                + " AND (busy_until IS NULL OR busy_until <= now()) RETURNING board_id, busy_until",
                (seconds, *values),
            )
            if row := await cursor.fetchone():
                return DraftClaim(draft_id, row[0], row[1])
            if await (await db.execute("SELECT 1 FROM drafts" + mine, values)).fetchone():
                raise Busy
        return None

    async def release(self, claim: DraftClaim) -> None:
        async with transaction(self.pool) as db:
            await db.execute(
                "UPDATE drafts SET busy_until = NULL WHERE id = %s AND busy_until = %s", (claim.id, claim.until)
            )

    async def delete(self, draft_id: str) -> None:
        async with transaction(self.pool) as db:
            await db.execute("DELETE FROM drafts WHERE id = %s", (draft_id,))

    @staticmethod
    async def use_up(db: psycopg.AsyncConnection, claim: DraftClaim) -> bool:
        """Delete it inside the caller's transaction, so a draft is saved at most once. False: not ours."""
        cursor = await db.execute(
            "DELETE FROM drafts WHERE id = %s AND busy_until = %s", (claim.id, claim.until)
        )
        return bool(cursor.rowcount)


async def _checkpoint_tables(url: str) -> None:
    """LangGraph creates and upgrades its own tables; the app never does.

    Each of their rows is tied to its draft, so deleting a draft deletes its work, and a write that a
    hung-up step left running is refused however late it lands.

    Its setup builds indexes CONCURRENTLY, so it cannot run inside a transaction. One migrator at a
    time holds a transaction lock beside it. The index build waits for every snapshot, so nobody
    waits inside a statement, and the lock is asked for without parameters: a parameterised query
    keeps its snapshot until the transaction ends.
    """
    ask = f"SELECT pg_try_advisory_xact_lock({CHECKPOINT_LOCK})".encode()
    async with await psycopg.AsyncConnection.connect(url, prepare_threshold=None) as lock:
        while True:
            row = await (await lock.execute(ask)).fetchone()
            if row and row[0]:
                break
            await lock.rollback()
            await asyncio.sleep(0.1)
        async with await psycopg.AsyncConnection.connect(
            url, autocommit=True, prepare_threshold=None, row_factory=dict_row
        ) as db:
            await AsyncPostgresSaver(db).setup()
            for table in CHECKPOINTS:
                await db.execute(
                    f"DO $$ BEGIN ALTER TABLE {table} ADD CONSTRAINT of_a_draft FOREIGN KEY (thread_id)"
                    " REFERENCES drafts (id) ON DELETE CASCADE;"
                    " EXCEPTION WHEN duplicate_object THEN NULL; END $$".encode()
                )


async def migrate(url: str) -> list[str]:
    """Apply what has not been applied. One transaction, so a failed run changes nothing."""
    folder = resources.files("firelens") / "migrations"
    files = sorted((f for f in folder.iterdir() if f.name.endswith(".sql")), key=lambda f: f.name)
    applied = []
    async with await psycopg.AsyncConnection.connect(url, prepare_threshold=None) as db:
        await db.execute("SELECT pg_advisory_xact_lock(%s)", (MIGRATION_LOCK,))  # one at a time
        await db.execute(
            "CREATE TABLE IF NOT EXISTS migrations"
            " (name text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())"
        )
        done = {name for (name,) in await (await db.execute("SELECT name FROM migrations")).fetchall()}
        for file in files:
            if file.name not in done:
                await db.execute(file.read_bytes())
                await db.execute("INSERT INTO migrations (name) VALUES (%s)", (file.name,))
                applied.append(file.name)
    await _checkpoint_tables(url)
    return applied


async def cleanup(url: str) -> dict[str, int]:
    """Delete what has expired. A board's versions and links go with it."""
    expired = {
        "conversations": (
            "DELETE FROM conversations WHERE used_at < now() - %s"
            " AND (busy_until IS NULL OR busy_until < now())", KEEP_CONVERSATION),
        "boards": ("DELETE FROM boards WHERE opened_at < now() - %s", KEEP_BOARD),
        "rate_limits": ("DELETE FROM rate_limits WHERE window_start < now() - %s", KEEP_LIMITS),
        "drafts": ("DELETE FROM drafts WHERE created_at < now() - %s", KEEP_DRAFT),
    }
    wait = int(CONNECT_SECONDS)  # the daily call must end, also when nothing answers
    async with await psycopg.AsyncConnection.connect(url, prepare_threshold=None, connect_timeout=wait) as db:
        return {table: (await db.execute(sql, (age,))).rowcount for table, (sql, age) in expired.items()}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m firelens.db", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("command", choices=["migrate", "cleanup"])
    command = parser.parse_args(argv).command
    url = Settings().database_url
    if not url:
        print("DATABASE_URL is not set.", file=sys.stderr)
        return 2
    try:
        if command == "migrate":
            print("applied:", ", ".join(asyncio.run(migrate(url))) or "nothing new")
        else:
            print("deleted:", ", ".join(f"{n} {table}" for table, n in asyncio.run(cleanup(url)).items()))
    except psycopg.Error as error:
        # A client-side message can quote the connection string, which holds the password.
        print("database error:", error.diag.message_primary or type(error).__name__, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
