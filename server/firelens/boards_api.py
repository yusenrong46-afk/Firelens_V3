"""The board routes of docs/BOARDS.md. Tokens arrive only in the Authorization header."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Coroutine
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.routing import APIRoute
from pydantic import Field

from .board import Board, BoardError, Name, Op, Strict, apply, blank
from .boards import Boards, Conflict, NotFound, Stored, check_version, locate, view
from .db import Unavailable
from .feeds import SnapshotStore
from .places import PlaceNotFound, Places

MAX_OPS, MAX_BYTES = 200, 1_000_000
NOT_FOUND = "There is no board at this link."
NO_DATABASE = "Boards are not set up on this server. The map and questions still work."
DATABASE_DOWN = "Boards are unavailable right now. The map and questions still work."

Admit = Callable[[Request, str], Awaitable[bool]]  # counts a request; False: database down


class Create(Strict):
    title: Name
    ops: list[Op] = Field(default=[], max_length=MAX_OPS)


class Change(Strict):
    version: int = Field(ge=1)
    ops: list[Op] = Field(min_length=1, max_length=MAX_OPS)


class Undo(Strict):
    version: int = Field(ge=1)


def refusal(status: int, message: str, **more: Any) -> HTTPException:
    return HTTPException(status, {"message": message, **more})


class BoardRoute(APIRoute):
    """One place that turns what can go wrong into an answer the page understands."""

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handle = super().get_route_handler()

        async def guarded(request: Request) -> Response:
            try:
                return await handle(request)
            except NotFound:
                raise refusal(404, NOT_FOUND) from None
            except Conflict as stale:
                raise refusal(409, str(stale), version=stale.version) from None
            except BoardError as bad:
                raise refusal(422, str(bad)) from None
            except PlaceNotFound as miss:
                message = (
                    "Place lookup is unavailable. Try again shortly." if miss.down
                    else f"No single B.C. match for “{miss.query}”."
                )
                raise refusal(
                    503 if miss.down else 422, message, candidates=[vars(p) for p in miss.candidates]
                ) from None
            except Unavailable:
                raise refusal(503, DATABASE_DOWN) from None

        return guarded


async def small(request: Request) -> None:
    if len(await request.body()) > MAX_BYTES:
        raise refusal(413, "That request is too large.")


def bearer(request: Request) -> str:
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    return token.strip() if scheme.lower() == "bearer" else ""


def boards_router(
    boards: Boards | None, snapshots: SnapshotStore, places: Places, admit: Admit
) -> APIRouter:
    router = APIRouter(prefix="/api/boards", route_class=BoardRoute, dependencies=[Depends(small)])

    def configured() -> Boards:
        if boards is None:
            raise refusal(503, NO_DATABASE)
        return boards

    async def shown(stored: Stored) -> dict[str, Any]:
        snapshot = await snapshots.get()
        return await asyncio.to_thread(view, stored, snapshot)  # many sites take a while

    async def editor(board_id: str, request: Request) -> Stored:
        return await configured().read(board_id, bearer(request), "edit")

    @router.post("", status_code=201)
    async def create(body: Create, request: Request) -> dict[str, Any]:
        store = configured()
        if not await admit(request, "create"):
            raise Unavailable
        board: Board = apply(blank(body.title), await locate(body.ops, places), datetime.now(UTC))
        board_id, token, version = await store.create(board)
        return {"id": board_id, "edit_token": token, "version": version}

    @router.get("/{board_id}")
    async def read(board_id: str, request: Request) -> dict[str, Any]:
        stored = await configured().read(board_id, bearer(request))
        await configured().opened(board_id)
        return await shown(stored)

    @router.post("/{board_id}/ops")
    async def change(board_id: str, body: Change, request: Request) -> dict[str, Any]:
        check_version(body.version, (await editor(board_id, request)).version)  # before any lookup
        ops = await locate(body.ops, places)
        saved = await configured().apply_ops(board_id, body.version, ops, datetime.now(UTC))
        return await shown(saved)

    @router.post("/{board_id}/undo")
    async def undo(board_id: str, body: Undo, request: Request) -> dict[str, Any]:
        await editor(board_id, request)
        return await shown(await configured().undo(board_id, body.version))

    @router.post("/{board_id}/view-link")
    async def view_link(board_id: str, request: Request) -> dict[str, str]:
        await editor(board_id, request)
        return {"view_token": await configured().new_view_link(board_id)}

    @router.delete("/{board_id}/view-link", status_code=204)
    async def revoke(board_id: str, request: Request) -> None:
        await editor(board_id, request)
        await configured().revoke_view_link(board_id)

    @router.delete("/{board_id}", status_code=204)
    async def delete(board_id: str, request: Request) -> None:
        await editor(board_id, request)
        await configured().delete(board_id)

    return router
