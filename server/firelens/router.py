"""Which model handles this, and when to change our mind.

Start cheap, and spend where it matters:
  - a tiny model sorts the question into a lane;
  - the fast model does ordinary turns;
  - the careful model takes over when the stakes are high (someone is inside an order or
    alert, or we cannot tell), or when the fast model fails its checks or its provider.

`policy` can pin one tier, which is how the evaluation measures whether routing pays off.
"""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from typing import Any

from .llm import Message, Model, ModelError, Reply, Truncated, strip_fences
from .settings import Settings, Tier

LANES = {
    "type": "object",
    "properties": {"lane": {"type": "string", "enum": ["fast", "careful"]}},
    "required": ["lane"],
    "additionalProperties": False,
}
TRIAGE = """Sort one message sent to a British Columbia wildfire map assistant. Reply with JSON only.
"careful": the person may be in danger or is deciding whether to leave, stay or return; someone \
vulnerable is involved; several places or constraints must be weighed; or the message is unclear.
"fast": everything else, such as looking up a fire, a place, a list or a definition."""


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
    tier: str = "fast"
    why: str = "default"
    hops: list[Hop] = field(default_factory=list)

    @property
    def usd(self) -> float:
        return sum(h.usd for h in self.hops)

    def trace(self) -> list[dict[str, Any]]:
        return [asdict(h) for h in self.hops]

    async def start(self, message: str, high_stakes: bool, timeout: float) -> None:
        if self.settings.policy != "routed":
            self.tier, self.why = self.settings.policy, "pinned"
        elif high_stakes:
            self.tier, self.why = "careful", "inside an evacuation area"
        else:
            await self._triage(message, timeout)

    async def _triage(self, message: str, timeout: float) -> None:
        try:
            reply = await self._call(
                self.settings.tiers["triage"], "sort the question",
                [{"role": "system", "content": TRIAGE}, {"role": "user", "content": message}],
                [], min(6.0, timeout), 200, LANES,
            )
            lane = json.loads(strip_fences(reply.text))["lane"]
        except (ModelError, ValueError, KeyError, TypeError):
            self.tier, self.why = "fast", "triage failed"
            return
        self.tier = lane if lane in ("fast", "careful") else "fast"
        self.why = f"triage: {self.tier}"

    def promote(self, why: str) -> bool:
        if self.settings.policy != "routed" or self.tier == "careful":
            return False
        self.tier, self.why = "careful", why
        return True

    def swap(self, why: str) -> bool:
        """Leave a tier whose provider failed. Each turn may do this once."""
        if self.settings.policy != "routed" or any(h.why.startswith("provider failed") for h in self.hops):
            return False
        self.tier = "fast" if self.tier == "careful" else "careful"
        self.why = f"provider failed: {why}"
        return True

    async def complete(
        self, messages: list[Message], tools: list[dict[str, Any]], timeout: float
    ) -> Reply:
        tier = self.settings.tiers[self.tier]
        return await self._call(tier, self.why, messages, tools, timeout, self.settings.max_output_tokens)

    async def _call(
        self, tier: Tier, why: str, messages: list[Message], tools: list[dict[str, Any]],
        timeout: float, max_tokens: int, schema: dict[str, Any] | None = None,
    ) -> Reply:
        hop = Hop(tier.name, tier.model, why)
        self.hops.append(hop)
        started = time.perf_counter()
        reply = Reply()
        try:
            reply = await self.model.complete(
                tier, messages, tools, timeout=timeout, max_tokens=max_tokens, schema=schema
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
