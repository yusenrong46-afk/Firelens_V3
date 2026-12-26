"""HTTP. The map and place checks work with no model configured."""

from __future__ import annotations

import json
import time
from collections import defaultdict, deque
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from shapely.geometry import mapping

from . import advice
from .agent import Session, run_turn
from .domain import Layer, Place, Snapshot
from .feeds import DrillSource, LiveSource, SnapshotStore
from .llm import DailyBudget, Metered, Model, OpenRouter
from .places import PlaceNotFound, Places
from .settings import Settings
from .situation import Situation, assess
from .tools import situation_json

WEB = Path(__file__).resolve().parents[2] / "web" / "dist"
SESSION_SECONDS, MAX_SESSIONS = 3600, 500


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
        "layers": {k.value: {"state": v.state.value, "count": len(v.records)} for k, v in s.layers.items()},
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
    budget = DailyBudget(settings.daily_usd_cap)
    if model is not None:
        model = Metered(model, budget)
    sessions: dict[str, Session] = {}
    asks: defaultdict[str, deque[float]] = defaultdict(deque)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        await client.aclose()

    app = FastAPI(title="FireLens", version="3.0.0a1", lifespan=lifespan)

    def session(key: str) -> Session:
        now = time.monotonic()
        for old in [k for k, v in sessions.items() if now - v.used > SESSION_SECONDS]:
            del sessions[old]
        if key not in sessions and len(sessions) >= MAX_SESSIONS:
            del sessions[min(sessions, key=lambda k: sessions[k].used)]
        found = sessions.setdefault(key, Session())
        found.used = now
        return found

    def throttle(who: str) -> None:
        now = time.monotonic()
        for old in [k for k, v in asks.items() if now - v[-1] > 60]:
            del asks[old]
        recent = asks[who]
        while recent and now - recent[0] > 60:
            recent.popleft()
        if len(recent) >= settings.asks_per_minute:
            raise HTTPException(429, "Too many questions in a minute. The map still works.")
        recent.append(now)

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
            "ai": model is not None and budget.open(),
            "policy": settings.policy,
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

    @app.post("/api/ask")
    async def ask(body: Ask, request: Request) -> StreamingResponse:
        throttle(request.client.host if request.client else "unknown")
        current = session(body.session)
        if current.lock.locked():
            raise HTTPException(409, "Still answering your last question.")
        named = {p.label.strip().lower(): Place(**p.model_dump()) for p in body.saved}
        if body.pin:
            named["pin"] = Place(**{**body.pin.model_dump(), "label": "your pin"})

        async def stream() -> AsyncIterator[str]:
            async with current.lock:
                snapshot = await store.get()
                active = model if budget.open() else None
                turn = run_turn(body.question, current, snapshot, places, named, active, settings)
                async for event in turn:
                    yield f"data: {json.dumps(event)}\n\n"

        return StreamingResponse(
            stream(), media_type="text/event-stream",
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        )

    if WEB.is_dir():
        app.mount("/", StaticFiles(directory=WEB, html=True))
    return app
