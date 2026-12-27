"""The three /api/build routes of docs/BOARDS.md.

A draft opens only with its own token, one step of it runs at a time on whichever server, and
nothing reaches a board until it is approved. What the graph does is in builder.py.
"""

from __future__ import annotations

import asyncio
import json
import logging
import secrets
import traceback
from collections.abc import AsyncGenerator
from datetime import UTC, datetime
from typing import Annotated, Any

import psycopg
from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg_pool import AsyncConnectionPool
from pydantic import Field

from . import advice, builder
from .board import MAX_SITES, Board, Spot, Strict
from .boards import Boards, check_version, site_views
from .boards_api import NO_DATABASE, Admit, BoardRoute, bearer, refusal, small
from .db import Busy, DraftClaim, Drafts, Unavailable, hashed, without_nul
from .feeds import SnapshotStore
from .llm import DailyBudget, Model
from .places import Places
from .serving import TurnStream
from .settings import Settings

log = logging.getLogger(__name__)
MAX_TEXT = 4000
BUILD_SHARE = 0.5  # of the day's budget: drafting boards must not switch off answers about fires
NOT_NOW = "The builder cannot be used right now. Buildings can still be added one by one."
DATABASE_DOWN = (
    "The builder is unavailable because the database is. Try again shortly; "
    "then buildings can also be added one by one."
)
BROKEN = "Something went wrong, and nothing was saved. Try again, or add buildings one by one."
NO_DRAFT = "There is no draft here. It may have expired: start again."
WORKING = "Still working on this draft."
NOT_READY = "There is nothing to approve yet."
MOVED_ON = "This draft has changed since the preview you were looking at. Check it again before saving."
UNCHANGED = " What you saw before has not changed."


class Build(Strict):
    text: str = Field(min_length=1, max_length=MAX_TEXT)
    board: str | None = None
    version: int | None = Field(None, ge=1)


class Answer(Strict):
    """Answers to a question, by site name, and/or a correction in the person's words."""

    choices: dict[str, Spot | Annotated[str, Field(min_length=1, max_length=120)]] = Field(
        default={}, max_length=MAX_SITES
    )
    text: str | None = Field(None, min_length=1, max_length=MAX_TEXT)


class Approval(Strict):
    """Which preview they are looking at. A later one can be waiting that never reached them."""

    preview: str = Field(max_length=40)


def build_router(
    boards: Boards | None, drafts: Drafts | None, checkpoints: AsyncConnectionPool | None,
    snapshots: SnapshotStore, places: Places, model: Model | None, budget: DailyBudget,
    settings: Settings, admit: Admit,
) -> APIRouter:
    router = APIRouter(prefix="/api/build", route_class=BoardRoute, dependencies=[Depends(small)])
    hold = settings.build_seconds + 60  # a step whose server died frees its draft after this

    def configured() -> tuple[Boards, Drafts, AsyncConnectionPool]:
        if boards is None or drafts is None or checkpoints is None:
            raise refusal(503, NO_DATABASE)
        return boards, drafts, checkpoints

    async def able() -> Model:
        if model is None or not await budget.open(BUILD_SHARE):
            raise refusal(503, NOT_NOW, type="failed")
        return model

    def graph() -> Any:
        return builder.compiled(AsyncPostgresSaver(configured()[2]))  # type: ignore[arg-type]

    async def saved(draft_id: str) -> dict[str, Any]:
        try:
            return await builder.read(graph(), draft_id)
        except psycopg.Error:
            raise Unavailable from None

    async def claimed(draft_id: str, request: Request) -> tuple[DraftClaim, str]:
        store, token = configured()[1], bearer(request)
        claim = None
        if token and "\x00" not in draft_id:
            try:
                claim = await store.claim(draft_id, hashed(token), hold)
            except Busy:
                raise refusal(409, WORKING) from None
        if claim is None:  # missing, wrong token and expired are one thing to the caller
            raise refusal(404, NO_DRAFT)
        return claim, token

    async def let_go(claim: DraftClaim, keep: bool = True) -> bool:
        try:
            await (configured()[1].release(claim) if keep else configured()[1].delete(claim.id))
            return True
        except Unavailable:
            log.warning("draft not closed; it frees itself and expires")
            return False

    async def told(values: dict[str, Any], draft_id: str, token: str) -> dict[str, Any]:
        """The last event of a step."""
        shown = values["shown"]
        if values["failure"]:
            return {"type": "failed", "message": values["failure"] + (UNCHANGED if shown else "")}
        event = {"type": shown["type"], "draft": draft_id, "draft_token": token}
        if shown["type"] == "question":
            return {**event, "sites": shown["sites"], "note": shown["note"]}
        snapshot = await snapshots.get()
        board = Board.model_validate(shown["board"])
        return {
            **event, "preview": shown["id"], "board": shown["board"], "changes": shown["changes"], "note": shown["note"],
            "usd": values["usd"], "sites": await asyncio.to_thread(site_views, board, snapshot),
            "source": snapshot.source, "as_of": snapshot.taken_at.isoformat(),
            "as_of_text": advice.when(snapshot.taken_at),
        }

    def stream(
        active: Model | None, claim: DraftClaim, token: str, inputs: builder.State, first: bool
    ) -> TurnStream:
        closed = False

        async def close(keep: bool) -> None:
            nonlocal closed
            if not closed:
                closed = await let_go(claim, keep)

        async def events() -> AsyncGenerator[str, None]:
            keep = not first  # what was shown before stands, however this step goes
            try:
                steps = graph()
                # A step that needs no model (answering a question) never calls one.
                context = builder.Context(active, places, settings)  # type: ignore[arg-type]
                async for step in builder.run(steps, claim.id, inputs, context):
                    yield f"data: {json.dumps(step)}\n\n"
                values = await builder.read(steps, claim.id)
                keep = values["shown"] is not None
                event = await told(values, claim.id, token)
            except (psycopg.Error, Unavailable):
                event = {"type": "failed", "message": DATABASE_DOWN}
            except Exception as error:  # its message could quote the board, so only where it was
                where = "".join(traceback.format_tb(error.__traceback__))
                log.error("build failed: %s\n%s", type(error).__name__, where)
                event = {"type": "failed", "message": BROKEN}
            await close(keep)  # before the person can act on it
            yield f"data: {json.dumps(event)}\n\n"

        # A reader who leaves early cancels the step. A first step's draft then goes: nobody has its
        # token. A later step's draft stays as the person last saw it.
        return TurnStream(
            events(), lambda: close(not first), media_type="text/event-stream",
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        )

    @router.post("")
    async def build(body: Build, request: Request) -> StreamingResponse:
        store, pending, _ = configured()
        if not await admit(request, "build"):
            raise refusal(503, DATABASE_DOWN, type="failed")
        active = await able()
        board, version = None, None
        token = secrets.token_urlsafe(32)
        try:
            if body.board is not None:  # changing a board needs its edit token
                stored = await store.read(body.board, bearer(request), "edit")
                if body.version is not None:
                    check_version(body.version, stored.version)
                board, version = stored.board, stored.version
            claim = await pending.create(hashed(token), body.board, hold)
        except Unavailable:
            raise refusal(503, DATABASE_DOWN, type="failed") from None
        inputs = builder.start(without_nul(body.text), board, version)
        return stream(active, claim, token, inputs, first=True)

    @router.post("/{draft_id}/answer")
    async def answer(draft_id: str, body: Answer, request: Request) -> StreamingResponse:
        claim, token = await claimed(draft_id, request)
        try:
            shown = (await saved(draft_id)).get("shown")
            if not shown:
                raise refusal(404, NO_DRAFT)
            if not body.choices and body.text is None:
                raise refusal(422, "Send a choice or a correction.")
            if problem := builder.unanswerable(shown, body.choices):
                raise refusal(422, problem)
            active = model if body.text is None else await able()
        except BaseException:
            await let_go(claim)
            raise
        choices = {k: v if isinstance(v, str) else v.model_dump() for k, v in body.choices.items()}
        inputs: builder.State = {"text": without_nul(body.text), "choices": without_nul(choices) or None}
        return stream(active, claim, token, inputs, first=False)

    @router.post("/{draft_id}/approve", status_code=201)
    async def approve(draft_id: str, body: Approval, request: Request) -> dict[str, Any]:
        claim, token = await claimed(draft_id, request)
        store, pending, _ = configured()

        async def use_up(db: psycopg.AsyncConnection) -> None:
            if not await pending.use_up(db, claim):  # someone else got here first: save nothing
                raise refusal(404, NO_DRAFT)

        try:
            values = await saved(draft_id)
            shown = values.get("shown")
            if not shown or shown["type"] != "preview":
                raise refusal(409, NOT_READY)
            if shown["id"] != body.preview:
                raise refusal(409, MOVED_ON, preview=await told({**values, "failure": ""}, draft_id, token))
            if claim.board_id is None:
                board = Board.model_validate(shown["board"])
                board_id, edit_token, version = await store.create(board, first=use_up)
                return {"id": board_id, "edit_token": edit_token, "version": version}
            ops = builder.located(shown, Board.model_validate(values["base"]))
            changed = await store.apply_ops(
                claim.board_id, values["version"], ops, datetime.now(UTC), first=use_up
            )
            return {"id": changed.id, "version": changed.version}
        except BaseException:
            await let_go(claim)
            raise

    return router
