"""One call to one model. Provider quirks stop here."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any, Protocol

import httpx

from .settings import Tier

URL = "https://openrouter.ai/api/v1/chat/completions"
Message = dict[str, Any]


class ModelError(RuntimeError):
    """The call did not produce a usable reply. Never retried blindly: it may have been billed."""


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: str


@dataclass(frozen=True)
class Reply:
    text: str = ""
    tool_calls: tuple[ToolCall, ...] = ()
    tokens_in: int = 0
    tokens_out: int = 0
    usd: float = 0.0
    usd_estimated: bool = False


class Model(Protocol):
    async def complete(
        self, tier: Tier, messages: list[Message], tools: list[dict[str, Any]],
        *, timeout: float, max_tokens: int, schema: dict[str, Any] | None = None,
    ) -> Reply: ...


class DailyBudget:
    """Stops model calls for the rest of the UTC day once the cap is reached."""

    def __init__(self, cap: float) -> None:
        self.cap, self.spent = cap, 0.0
        self._day: date = datetime.now(UTC).date()

    def open(self) -> bool:
        today = datetime.now(UTC).date()
        if today != self._day:
            self._day, self.spent = today, 0.0
        return self.spent < self.cap

    def add(self, usd: float) -> None:
        self.spent += usd


def _portable_ids(messages: list[Message]) -> list[Message]:
    """Tool-call ids that every provider accepts, so a turn can change model midway.

    Mistral requires exactly nine alphanumerics; Anthropic and others issue longer ones.
    """
    seen: dict[str, str] = {}

    def short(raw: str) -> str:
        return seen.setdefault(raw, f"call{len(seen):05d}")

    out: list[Message] = []
    for m in messages:
        m = dict(m)
        if m.get("tool_calls"):
            m["tool_calls"] = [{**c, "id": short(c["id"])} for c in m["tool_calls"]]
        if "tool_call_id" in m:
            m["tool_call_id"] = short(m["tool_call_id"])
        out.append(m)
    return out


@dataclass
class OpenRouter:
    client: httpx.AsyncClient
    api_key: str = field(repr=False)

    async def complete(
        self, tier: Tier, messages: list[Message], tools: list[dict[str, Any]],
        *, timeout: float, max_tokens: int, schema: dict[str, Any] | None = None,
    ) -> Reply:
        body: dict[str, Any] = {
            "model": tier.model,
            "messages": _portable_ids(messages),
            "max_tokens": max_tokens,
            "usage": {"include": True},
            "provider": {"data_collection": "deny", "require_parameters": True},
        }
        if tools:
            body["tools"] = tools
        if tier.reasoning:
            body["reasoning"] = {"effort": tier.reasoning}
        if schema:
            body["response_format"] = {
                "type": "json_schema", "json_schema": {"name": "reply", "strict": True, "schema": schema}
            }
        try:
            response = await self.client.post(
                URL, json=body, headers={"Authorization": f"Bearer {self.api_key}"}, timeout=timeout
            )
            data = response.json()
        except (httpx.HTTPError, ValueError) as error:
            raise ModelError(f"{tier.model}: {type(error).__name__}") from error
        if response.status_code != 200 or not data.get("choices"):
            detail = str((data.get("error") or {}).get("message", "no choices"))[:200]
            raise ModelError(f"{tier.model}: HTTP {response.status_code}: {detail}")
        choice = data["choices"][0]
        usage = data.get("usage") or {}
        tokens_in, tokens_out = usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0)
        reported = usage.get("cost")
        estimate = (tokens_in * tier.usd_per_m_in + tokens_out * tier.usd_per_m_out) / 1e6
        message = choice["message"]
        reply = Reply(
            text=message.get("content") or "",
            tool_calls=tuple(
                ToolCall(c["id"], c["function"]["name"], c["function"].get("arguments") or "{}")
                for c in message.get("tool_calls") or []
            ),
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            usd=estimate if reported is None else float(reported),
            usd_estimated=reported is None,
        )
        if choice.get("finish_reason") == "length":
            raise Truncated(reply)
        return reply


@dataclass
class Metered:
    """Counts spend as each call returns, so an abandoned turn is still paid for in the books."""

    inner: Model
    budget: DailyBudget

    async def complete(
        self, tier: Tier, messages: list[Message], tools: list[dict[str, Any]],
        *, timeout: float, max_tokens: int, schema: dict[str, Any] | None = None,
    ) -> Reply:
        try:
            reply = await self.inner.complete(
                tier, messages, tools, timeout=timeout, max_tokens=max_tokens, schema=schema
            )
        except Truncated as cut:
            self.budget.add(cut.reply.usd)
            raise
        self.budget.add(reply.usd)
        return reply


class Truncated(ModelError):
    def __init__(self, reply: Reply) -> None:
        super().__init__("reply was cut off at the output limit")
        self.reply = reply


def strip_fences(text: str) -> str:
    return re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
