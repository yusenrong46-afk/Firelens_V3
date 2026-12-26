"""Boards in the database, who may open one, and what they are shown.

A stored board is only what a person put there. Situations are worked out on each view from
the same records the map shows. Every change goes through `board.apply`, and a write lands
only on the version it was made from.
"""

from __future__ import annotations

import asyncio
import hmac
import re
import secrets
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

from psycopg import AsyncConnection
from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool

from . import advice
from .board import MAX_SITES, AddSite, Board, BoardError, Op, Spot, UpdateSite, apply
from .db import hashed, transaction, without_nul
from .domain import Snapshot
from .places import Places
from .situation import assess
from .tools import situation_json

KEPT_VERSIONS = 50
_ID = re.compile(r"[A-Za-z0-9_-]{16}")
STALE = "This board has changed since you opened it. Load it again, then make your change."
Role = Literal["edit", "view"]
# Runs first in a write's transaction. If it raises, nothing is saved.
First = Callable[[AsyncConnection], Awaitable[None]]


class NotFound(LookupError):
    """Missing, wrong token and revoked link are one thing to the caller."""


class Conflict(RuntimeError):
    def __init__(self, message: str, version: int) -> None:
        super().__init__(message)
        self.version = version


def check_version(sent: int, latest: int) -> None:
    if sent != latest:
        raise Conflict(STALE, latest)


@dataclass(frozen=True)
class Stored:
    id: str
    version: int
    updated_at: datetime
    board: Board
    role: Role = "edit"


class Boards:
    def __init__(self, pool: AsyncConnectionPool) -> None:
        self.pool = pool

    async def create(self, board: Board, first: First | None = None) -> tuple[str, str, int]:
        """Save a new board. Returns its id, its edit token (never seen again) and version."""
        board_id, token = secrets.token_urlsafe(12), secrets.token_urlsafe(32)
        spec = _spec(board)
        async with transaction(self.pool) as db:
            if first:
                await first(db)
            await db.execute(
                "INSERT INTO boards (id, edit_hash, version, spec) VALUES (%s, %s, 1, %s)",
                (board_id, hashed(token), spec),
            )
            await _keep(db, board_id, 1, None, spec)
        return board_id, token, 1

    async def read(self, board_id: str, token: str, need: Role = "view") -> Stored:
        """The board, if this token allows `need`. Anything else is the same `NotFound`."""
        row = None
        if _ID.fullmatch(board_id):
            async with transaction(self.pool) as db:
                cursor = await db.execute(
                    "SELECT edit_hash, view_hash, version, updated_at, spec FROM boards WHERE id = %s",
                    (board_id,),
                )
                row = await cursor.fetchone()
        if row is None:
            raise NotFound
        edit_hash, view_hash, version, updated_at, spec = row
        given = hashed(token)
        if hmac.compare_digest(given, edit_hash):
            role: Role = "edit"
        elif need == "view" and view_hash and hmac.compare_digest(given, view_hash):
            role = "view"
        else:
            raise NotFound
        return Stored(board_id, version, updated_at, Board.model_validate(spec), role)

    async def opened(self, board_id: str) -> None:
        """Note that someone still uses it, so cleanup keeps it. At most one write an hour."""
        async with transaction(self.pool) as db:
            await db.execute(
                "UPDATE boards SET opened_at = now()"
                " WHERE id = %s AND opened_at < now() - interval '1 hour'",
                (board_id,),
            )

    async def apply_ops(
        self, board_id: str, version: int, ops: list[Op], now: datetime, first: First | None = None
    ) -> Stored:
        """All the operations or none, on exactly `version`. The caller has checked the token."""
        async with transaction(self.pool) as db:
            if first:
                await first(db)
            board = await _at(db, board_id, version)
            return await _save(db, board_id, version, apply(board, ops, now), before=version)

    async def undo(self, board_id: str, version: int) -> Stored:
        """The version before, saved as a new one. Undoing again keeps going back; it never redoes."""
        async with transaction(self.pool) as db:
            await _at(db, board_id, version)
            cursor = await db.execute(
                "SELECT past.spec, past.before FROM board_versions AS current JOIN board_versions AS past"
                " ON past.board_id = current.board_id AND past.version = current.before"
                " WHERE current.board_id = %s AND current.version = %s",
                (board_id, version),
            )
            row = await cursor.fetchone()
            if row is None:
                raise Conflict("There is nothing to undo on this board.", version)
            return await _save(db, board_id, version, Board.model_validate(row[0]), before=row[1])

    async def new_view_link(self, board_id: str) -> str:
        token = secrets.token_urlsafe(32)
        await self._run("UPDATE boards SET view_hash = %s WHERE id = %s", (hashed(token), board_id))
        return token

    async def revoke_view_link(self, board_id: str) -> None:
        await self._run("UPDATE boards SET view_hash = NULL WHERE id = %s", (board_id,))

    async def delete(self, board_id: str) -> None:
        await self._run("DELETE FROM boards WHERE id = %s", (board_id,))

    async def _run(self, sql: str, values: tuple[Any, ...]) -> None:
        async with transaction(self.pool) as db:
            if not (await db.execute(sql, values)).rowcount:
                raise NotFound


def _spec(board: Board) -> Jsonb:
    data = board.model_dump(mode="json")
    if without_nul(data) != data:
        raise BoardError("Text on a board cannot contain the null character.")
    return Jsonb(data)


async def _at(db: AsyncConnection, board_id: str, version: int) -> Board:
    cursor = await db.execute("SELECT version, spec FROM boards WHERE id = %s", (board_id,))
    row = await cursor.fetchone()
    if row is None:
        raise NotFound
    check_version(version, row[0])
    return Board.model_validate(row[1])


async def _save(db: AsyncConnection, board_id: str, version: int, board: Board, before: int | None) -> Stored:
    spec = _spec(board)
    cursor = await db.execute(
        "UPDATE boards SET spec = %s, version = version + 1, updated_at = now(), opened_at = now()"
        " WHERE id = %s AND version = %s RETURNING version, updated_at",
        (spec, board_id, version),
    )
    row = await cursor.fetchone()
    if row is None:  # another writer landed between our read and our write
        await _at(db, board_id, version)
        raise Conflict(STALE, version)
    await _keep(db, board_id, row[0], before, spec)
    return Stored(board_id, row[0], row[1], board)


async def _keep(db: AsyncConnection, board_id: str, version: int, before: int | None, spec: Jsonb) -> None:
    await db.execute(
        "INSERT INTO board_versions (board_id, version, before, spec) VALUES (%s, %s, %s, %s)",
        (board_id, version, before, spec),
    )
    await db.execute(
        "DELETE FROM board_versions WHERE board_id = %s AND version <= %s",
        (board_id, version - KEPT_VERSIONS),
    )


async def locate(ops: list[Op], places: Places) -> list[Op]:
    """Give every new address its point. All are found, or `PlaceNotFound` and nothing is saved."""
    wanted = {
        i: o.address for i, o in enumerate(ops)
        if isinstance(o, AddSite | UpdateSite) and o.spot is None and o.address
    }
    if len(wanted) > MAX_SITES:
        raise BoardError(f"A board holds at most {MAX_SITES} sites.")
    gate = asyncio.Semaphore(5)  # be polite to the geocoder

    async def spot(address: str) -> Spot:
        async with gate:
            p = await places.resolve(address)
        return Spot(label=p.label[:120], lat=p.lat, lon=p.lon, exact=p.exact)

    spots = dict(zip(wanted, await asyncio.gather(*map(spot, wanted.values())), strict=True))
    return [o.model_copy(update={"spot": spots[i]}) if i in spots else o for i, o in enumerate(ops)]


def site_views(board: Board, snapshot: Snapshot) -> dict[str, Any]:
    """What official records say about each site, now. Code writes every word."""
    out = {}
    for site in board.sites:
        s = assess(snapshot, site.spot.place())
        out[site.id] = {
            "situation": situation_json(s), "steps": advice.plan_json(s, []), "message": advice.message(s),
        }
    return out


def view(stored: Stored, snapshot: Snapshot) -> dict[str, Any]:
    """The BoardView of docs/BOARDS.md. Viewers do not get phone numbers."""
    board = stored.board
    if stored.role != "edit":
        board = board.model_copy(update={"people": [p.model_copy(update={"phone": ""}) for p in board.people]})
    return {
        "id": stored.id, "role": stored.role, "version": stored.version,
        "updated_at": stored.updated_at.isoformat(), "board": board.model_dump(mode="json"),
        "source": snapshot.source, "as_of": snapshot.taken_at.isoformat(),
        "as_of_text": advice.when(snapshot.taken_at), "sites": site_views(board, snapshot),
    }
