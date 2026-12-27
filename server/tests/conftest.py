from __future__ import annotations

import asyncio
import json
import os
from collections.abc import Iterator
from typing import Any

import pytest
from firelens.agent import Session, run_turn
from firelens.domain import Place, Snapshot
from firelens.feeds import DrillSource, SnapshotStore
from firelens.llm import Reply, ToolCall
from firelens.places import Places
from firelens.settings import Settings
from langsmith.utils import get_env_var


@pytest.fixture(autouse=True)
def no_real_traces(monkeypatch) -> Iterator[None]:
    """A developer's own LangSmith settings must not make a test send anything."""
    for name in [n for n in os.environ if n.startswith(("LANGSMITH_", "LANGCHAIN_"))]:
        monkeypatch.delenv(name)
    get_env_var.cache_clear()  # the SDK remembers what it read
    yield
    get_env_var.cache_clear()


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


def hand_off(to: str = "main") -> Reply:
    return use(call("hand_off", to=to, why="needs records"), usd=0.0001)


class Script:
    """Plays back replies in order and remembers what it was asked.

    `front` scripts the front model. Without it, the front hands every question over, so a test
    only scripts main and expert.
    """

    def __init__(self, *replies: Any, front: list[Any] | None = None) -> None:
        self.replies, self.front = list(replies), front
        self.seen: list[tuple[str, list[dict[str, Any]], list[dict[str, Any]]]] = []

    async def complete(self, tier: Any, messages: Any, tools: Any, **_: Any) -> Reply:
        self.seen.append((tier.name, list(messages), tools))
        replies = self.replies
        if "hand_off" in [t["function"]["name"] for t in tools]:  # only the front model has it
            if self.front is None:
                return hand_off()
            replies = self.front
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    @property
    def tools(self) -> list[list[str]]:
        return [[t["function"]["name"] for t in offered] for _, _, offered in self.seen]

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
