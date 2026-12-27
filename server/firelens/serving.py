"""What the routes need around them: whom to count, response headers, a turn that always ends."""

from __future__ import annotations

import json
import os
from collections.abc import AsyncGenerator, Awaitable, Callable
from pathlib import Path
from typing import Any

import anyio
from fastapi import Request
from fastapi.responses import StreamingResponse
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .agent import Session

# What everything is sent with. Written once, in vercel.json: Vercel's CDN reads it there for the
# pages, and this server reads it from there too.
VERCEL_JSON = Path(__file__).resolve().parents[2] / "vercel.json"
SECURITY: dict[str, str] = {
    header["key"]: header["value"]
    for rule in json.loads(VERCEL_JSON.read_text())["headers"] if rule["source"] == "/(.*)"
    for header in rule["headers"]
}
API_DOCS = ("/docs", "/redoc")  # FastAPI's own pages load from a public CDN; Vercel does not serve them


def client_address(request: Request) -> str:
    """Whom to count against. Forwarding headers can be forged, except behind Vercel's proxy."""
    if os.environ.get("VERCEL"):
        forwarded = request.headers.get("x-vercel-forwarded-for", "").split(",")[0].strip()
        if forwarded:
            return forwarded
    return request.client.host if request.client else "unknown"


class Headers:
    """The security headers, and nothing about a board is cached."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        async def labelled(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for key, value in SECURITY.items():
                    if key != "Content-Security-Policy" or scope["path"] not in API_DOCS:
                        headers[key] = value
                if scope["path"].startswith(("/api/boards", "/api/build")):  # both carry tokens
                    headers["Cache-Control"] = "no-store"
            await send(message)

        await self.app(scope, receive, labelled if scope["type"] == "http" else send)


def packed(session: Session) -> dict[str, Any]:
    saved = session.dump()
    # jsonb does not keep key order, and the agent reads the latest look-ups from the end.
    return {**saved, "known": list(saved["known"].items())}


def unpacked(saved: dict[str, Any] | None) -> Session:
    try:
        return Session.load({**saved, "known": dict(saved["known"])}) if saved else Session()
    except (KeyError, TypeError, ValueError):
        return Session()  # written by a version that kept other things: start again


class TurnStream(StreamingResponse):
    """A turn's events. `done` runs however the stream ends, also when the reader has left."""

    def __init__(
        self, turn: AsyncGenerator[str, None], done: Callable[[], Awaitable[None]], **options: Any
    ) -> None:
        super().__init__(turn, **options)
        self._turn, self._done = turn, done

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            with anyio.CancelScope(shield=True):  # even if the whole request was cancelled
                try:
                    await self._turn.aclose()
                finally:
                    await self._done()
