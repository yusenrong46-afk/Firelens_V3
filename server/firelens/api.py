"""HTTP. The map and place checks work with no model configured, and with no database."""

from __future__ import annotations

import asyncio
import hmac
import json
import logging
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal

import httpx
import psycopg
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from shapely.geometry import mapping

from . import advice, suggest
from .agent import run_turn
from .boards import Boards
from .boards_api import boards_router
from .build_api import build_router
from .db import (
    Busy,
    Drafts,
    MemoryStore,
    PostgresStore,
    Store,
    Unavailable,
    cleanup,
    hashed,
    make_checkpoint_pool,
    make_pool,
)
from .domain import Layer, Place, Snapshot
from .feeds import DrillSource, LiveSource, SnapshotStore
from .llm import DailyBudget, Metered, Model, OpenRouter
from .places import PlaceNotFound, Places
from .serving import Headers, TurnStream, client_address, packed, unpacked
from .settings import Settings
from .situation import EVAC_NEARBY_KM, RADIUS_KM, Situation, assess
from .tools import PIN, situation_json

log = logging.getLogger(__name__)
WEB = Path(__file__).resolve().parents[2] / "web" / "dist"
NEW_BOARDS_PER_HOUR = 10  # per address; questions per minute are in settings
BUILDS_PER_HOUR = 20


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Point(Body):
    label: str = Field(min_length=1, max_length=120)
    lat: float = Field(ge=47, le=61)
    lon: float = Field(ge=-140, le=-113)
    exact: bool = True


class Where(Body):
    """Either words to look up, or a point."""

    place: str | None = Field(None, min_length=1, max_length=120)
    point: Point | None = None
    needs: list[advice.Need] = []


class Ask(Body):
    session: str = Field(pattern=r"^[A-Za-z0-9-]{16,64}$")
    question: str = Field(min_length=1, max_length=1000)
    pin: Point | None = None
    saved: list[Point] = Field(default=[], max_length=10)
    earlier: list[Point] = Field(default=[], max_length=20)


class Suggest(Body):
    """The place a turn was about, then the others looked at in the conversation: one may be under an order."""

    points: list[Point] = Field(min_length=1, max_length=10)
    radius_km: float = Field(RADIUS_KM, ge=EVAC_NEARBY_KM, le=200)  # how far the first was checked
    question: str = Field("", max_length=1000)
    have: list[Literal["plan", "message", "save"]] = Field([], max_length=3)  # done already for the first


def map_json(s: Snapshot) -> dict[str, Any]:
    def feature(r: Any) -> dict[str, Any]:
        shape = r.geometry if r.geometry.geom_type == "Point" else r.geometry.simplify(0.0005)
        return {
            "type": "Feature", "geometry": mapping(shape),
            "properties": {
                "ref": r.ref, "layer": r.layer.value, "name": r.name, "status": r.status,
                "size": advice.hectares(r.size_ha) if r.size_ha is not None else None,
                "updated": advice.when(r.updated_at) if r.updated_at else None,
                "issuer": r.issuer, "url": r.url, "of_note": r.fire_of_note,
            },
        }

    return {
        "source": s.source,
        "taken_at": s.taken_at.isoformat(),
        "taken_at_text": advice.when(s.taken_at),
        "layers": {k.value: {"state": v.state.value, "count": len(v.records), "unread": v.skipped} for k, v in s.layers.items()},
        "features": [feature(r) for layer in Layer for r in s.records(layer)],
    }


def create_app(settings: Settings | None = None, model: Model | None = None) -> FastAPI:
    settings = settings or Settings()
    client = httpx.AsyncClient(follow_redirects=False)
    source = LiveSource(client) if settings.source == "live" else DrillSource(settings.source)
    store = SnapshotStore(source, settings.feed_ttl_seconds, settings.feed_max_stale_seconds)
    places = Places(client if settings.source == "live" else None)
    if model is None and settings.ai_enabled and settings.api_key:
        model = OpenRouter(client, settings.api_key)
    if model and settings.hosted and not settings.database_url:
        log.warning("AI is off: without a database, servers cannot share the daily spending cap")
        model = None
    pool = make_pool(settings.database_url) if settings.database_url else None
    checkpoints = make_checkpoint_pool(settings.database_url) if settings.database_url else None
    local = MemoryStore()  # all there is without a database, and the rate limit while it is down
    state: Store = PostgresStore(pool) if pool else local
    budget = DailyBudget(settings.daily_usd_cap, state)
    if model is not None:
        model = Metered(model, budget)
    limits: dict[str, tuple[int, int, Any]] = {  # most, seconds, what to say
        "ask": (settings.asks_per_minute, 60, "Too many questions in a minute. The map still works."),
        "create": (NEW_BOARDS_PER_HOUR, 3600, {"message": "Too many new boards. Try again in an hour."}),
        "suggest": (settings.asks_per_minute, 60, "Too many suggestions in a minute."),
        "build": (BUILDS_PER_HOUR, 3600, {"message": "Too many builds. Try again in an hour."}),
    }

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        for p in filter(None, (pool, checkpoints)):
            await p.open()  # does not wait: a database that is down must not stop the map
        yield
        for p in filter(None, (pool, checkpoints)):
            await p.close()
        await client.aclose()

    app = FastAPI(title="FireLens", version="3.0.0a1", lifespan=lifespan)
    app.add_middleware(GZipMiddleware, minimum_size=1000)  # the map's code is 1 MB; streams are left alone
    app.add_middleware(Headers)

    async def admit(request: Request, kind: str) -> bool:
        """Count this request. False: the database is down, so only this server counted it."""
        most, seconds, refusal = limits[kind]
        key = hashed(f"{kind}:{client_address(request)}")
        try:
            within, shared = await state.hit(key, most, seconds), True
        except Unavailable:
            within, shared = await local.hit(key, most, seconds), False
        if not within:
            raise HTTPException(429, refusal)
        return shared

    async def locate(where: Where) -> Situation:
        if where.point:
            place = Place(**where.point.model_dump())
        elif where.place:
            try:
                place = await places.resolve(where.place)
            except PlaceNotFound as miss:
                raise HTTPException(
                    503 if miss.down else 404,
                    {"message": "Place lookup is unavailable. Drop a pin instead." if miss.down
                     else f"No single B.C. match for “{where.place}”.",
                     "candidates": [vars(p) for p in miss.candidates]},
                ) from miss
        else:
            raise HTTPException(422, "Send a place or a point.")
        return assess(await store.get(), place)

    @app.get("/api/health")
    async def health() -> dict[str, Any]:
        return {
            "source": settings.source,
            "ai": model is not None and await budget.open(),
            "boards": bool(settings.database_url),
            "policy": settings.policy, "suggest": settings.suggest,
            "models": {k: t.model for k, t in settings.tiers.items()},
        }

    @app.get("/api/map")
    async def map_data() -> dict[str, Any]:
        return map_json(await store.get())

    @app.post("/api/situation")
    async def situation(where: Where) -> dict[str, Any]:
        return situation_json(await locate(where))

    @app.post("/api/plan")
    async def plan(where: Where) -> dict[str, Any]:
        s = await locate(where)
        return {
            "place": s.place.label, "level": s.level.value,
            "steps": advice.plan_json(s, where.needs), "message": advice.message(s),
        }

    @app.post("/api/suggestions")
    async def suggestions(body: Suggest, request: Request) -> dict[str, Any]:
        """Asked for once the answer is on screen, so that it never waits for these."""
        snapshot = await store.get()

        def assessed() -> list[Situation]:
            first, *others = (Place(**p.model_dump()) for p in body.points)
            return [assess(snapshot, first, body.radius_km), *(assess(snapshot, p) for p in others)]

        async def paid() -> Model | None:
            """The model, if it may be paid for now. Past the rate limit code's order still shows."""
            try:
                shared = await admit(request, "suggest")
            except HTTPException:
                return None
            return model if shared and await budget.open(suggest.SHARE) else None

        picked = await suggest.pick(
            settings.suggest, await asyncio.to_thread(assessed), body.question, body.have,
            paid if model else None, settings,
        )
        return {
            "level": picked.situation.level.value,
            "situation": situation_json(picked.situation),
            "suggestions": [{**advice.suggestion_json(x), "chosen_by": by} for x, by in picked.shown],
        }

    @app.post("/api/ask")
    async def ask(body: Ask, request: Request) -> StreamingResponse:
        shared = await admit(request, "ask")
        claim = None
        if shared:
            try:
                claim = await state.claim(hashed(body.session))  # one turn at a time
            except Busy:
                raise HTTPException(409, "Still answering your last question.") from None
            except Unavailable:
                shared = False
        current = unpacked(claim.state if claim else None)
        named = {p.label.strip().lower(): Place(**p.model_dump()) for p in body.saved}
        if body.pin:
            named["pin"] = Place(**{**body.pin.model_dump(), "label": PIN})
        earlier = {p.label.strip().lower(): Place(**p.model_dump()) for p in body.earlier}

        async def stream() -> AsyncGenerator[str, None]:
            snapshot = await store.get()
            # With the database down the spend is unknown: answer from records, pay nothing.
            active = model if model and shared and await budget.open() else None
            turn = run_turn(body.question, current, snapshot, places, named, active, settings, earlier=earlier)
            async for event in turn:
                yield f"data: {json.dumps(event)}\n\n"

        async def save() -> None:
            if claim:
                try:
                    await state.release(claim, packed(current))
                except Unavailable:
                    log.warning("conversation not saved; it frees itself shortly")

        return TurnStream(
            stream(), save, media_type="text/event-stream",
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        )

    @app.get("/api/cron/cleanup", include_in_schema=False)
    async def cron_cleanup(request: Request) -> dict[str, int]:
        """Vercel's scheduler calls this daily. To anyone without the secret there is no such route."""
        sent = request.headers.get("authorization", "")
        expected = f"Bearer {settings.cron_secret}"
        if not settings.cron_secret or not hmac.compare_digest(hashed(sent), hashed(expected)):
            raise HTTPException(404)
        if not settings.database_url:
            raise HTTPException(503, "No database is configured.")
        try:
            return await cleanup(settings.database_url)
        except psycopg.Error as error:  # the message can quote the connection string
            log.warning("cleanup failed: %s", type(error).__name__)
            raise HTTPException(503, "The database is unavailable.") from None

    boards = Boards(pool) if pool else None
    app.include_router(boards_router(boards, store, places, admit))
    app.include_router(build_router(
        boards, Drafts(pool) if pool else None, checkpoints, store, places, model, budget, settings, admit
    ))
    if WEB.is_dir():
        @app.get("/boards", include_in_schema=False)
        @app.get("/b/{board_id}", include_in_schema=False)
        async def page() -> FileResponse:  # one page; the browser reads its own address
            return FileResponse(WEB / "index.html")

        app.mount("/", StaticFiles(directory=WEB, html=True))
    return app
