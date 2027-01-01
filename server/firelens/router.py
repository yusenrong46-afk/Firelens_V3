"""Which model takes a call, what it cost, and when to change our mind.

Three roles:
  - front reads every question first; it has no records, only approved passages;
  - main answers anything about places, current conditions or someone's own situation;
  - expert is the backup: it takes over when main's provider fails or main's drafts are refused.

`policy` can pin one tier, which then does main's job alone. That is how the evaluation compares them.
"""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field
from typing import Any

from . import tracing
from .llm import Message, Model, ModelError, Reply, Truncated
from .settings import Settings


@dataclass
class Hop:
    """One model call, as shown to the user and recorded by the evaluation."""

    tier: str
    model: str
    why: str
    ms: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    usd: float = 0.0
    usd_estimated: bool = False
    error: str | None = None


@dataclass
class Router:
    model: Model
    settings: Settings
    tier: str = "main"  # who does the work after the front
    why: str = "handed over"
    hops: list[Hop] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.settings.policy != "routed":
            self.tier, self.why = self.settings.policy, "pinned"

    @property
    def usd(self) -> float:
        return sum(h.usd for h in self.hops)

    def trace(self) -> list[dict[str, Any]]:
        return [asdict(h) for h in self.hops]

    def promote(self, why: str) -> None:
        """Main's drafts keep being refused: the backup takes the rest of the turn."""
        if self.settings.policy == "routed" and self.tier == "main":
            self.tier, self.why = "expert", why

    def swap(self, why: str) -> bool:
        """Leave a tier whose provider failed. Each turn may do this once."""
        if self.settings.policy != "routed" or any(h.why.startswith("provider failed") for h in self.hops):
            return False
        self.tier = "main" if self.tier == "expert" else "expert"
        self.why = f"provider failed: {why}"
        return True

    async def front(self, messages: list[Message], tools: list[dict[str, Any]], timeout: float) -> Reply:
        return await self.call("front", "reads first", messages, tools, timeout)

    async def complete(self, messages: list[Message], tools: list[dict[str, Any]], timeout: float) -> Reply:
        return await self.call(self.tier, self.why, messages, tools, timeout)

    async def call(
        self, name: str, why: str, messages: list[Message], tools: list[dict[str, Any]], timeout: float
    ) -> Reply:
        """One call to the tier named. What a turn needs goes through `front` and `complete`."""
        tier = self.settings.tiers[name]
        hop = Hop(tier.name, tier.model, why)
        self.hops.append(hop)
        started = time.perf_counter()
        reply = Reply()
        sent = {"messages": list(messages), "tools": [t["function"]["name"] for t in tools]}
        about = {"ls_provider": "openrouter", "ls_model_name": tier.model, "why": why}
        with tracing.span(f"{name} model", "llm", sent, **about) as out:
            try:
                reply = await self.model.complete(
                    tier, messages, tools, timeout=timeout, max_tokens=self.settings.max_output_tokens
                )
                return reply
            except ModelError as error:
                hop.error = str(error)
                if isinstance(error, Truncated):
                    reply = error.reply
                raise
            finally:
                hop.ms = round((time.perf_counter() - started) * 1000)
                hop.tokens_in, hop.tokens_out = reply.tokens_in, reply.tokens_out
                hop.usd, hop.usd_estimated = reply.usd, reply.usd_estimated
                out["text"], out["tool_calls"] = reply.text, [asdict(c) for c in reply.tool_calls]
                out["usage_metadata"] = {
                    "input_tokens": hop.tokens_in, "output_tokens": hop.tokens_out,
                    "total_tokens": hop.tokens_in + hop.tokens_out, "total_cost": hop.usd,
                }
