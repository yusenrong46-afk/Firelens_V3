from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest
from firelens.agent import Session, run_turn
from firelens.domain import Place, Snapshot
from firelens.feeds import DrillSource, SnapshotStore
from firelens.llm import Reply, ToolCall
from firelens.places import Places
from firelens.settings import Settings


def load(name: str = "drill") -> Snapshot:
    return asyncio.run(SnapshotStore(DrillSource(name), 300, 1800).get())


@pytest.fixture(scope="session")
def drill() -> Snapshot:
    return load()


def call(name: str, **args: Any) -> ToolCall:
    return ToolCall(f"toolu_{name}_{abs(hash(json.dumps(args))) % 9999}", name, json.dumps(args))


def use(*calls: ToolCall, usd: float = 0.001) -> Reply:
    return Reply(tool_calls=calls, tokens_in=100, tokens_out=10, usd=usd)


def say(text: str) -> Reply:
    return use(call("respond", text=text))


class Script:
    """Plays back replies in order and remembers what it was asked."""

    def __init__(self, *replies: Any, lane: str = "fast") -> None:
        self.replies, self.lane = list(replies), lane
        self.seen: list[tuple[str, list[dict[str, Any]], list[dict[str, Any]]]] = []

    async def complete(self, tier: Any, messages: Any, tools: Any, **_: Any) -> Reply:
        self.seen.append((tier.name, list(messages), tools))
        if tier.name == "triage":
            if isinstance(self.lane, Exception):
                raise self.lane
            return Reply(text=json.dumps({"lane": self.lane}), usd=0.0001)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    @property
    def tiers(self) -> list[str]:
        return [t for t, _, _ in self.seen]


def turn(
    question: str, model: Any, snapshot: Snapshot, session: Session | None = None,
    named: dict[str, Place] | None = None, **settings: Any,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    async def go() -> list[dict[str, Any]]:
        config = Settings(**settings)
        stream = run_turn(question, session or Session(), snapshot, Places(None), named or {}, model, config)
        return [e async for e in stream]

    events = asyncio.run(go())
    answers = [e for e in events if e["type"] == "answer"]
    assert len(answers) == 1 and events[-1] is answers[0]
    return answers[0], events
