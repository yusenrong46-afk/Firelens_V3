"""Traces for LangSmith, of invented drills and eval runs only. What may leave is decided here."""

from __future__ import annotations

import asyncio
import contextlib
import functools
import re
from collections.abc import Iterator
from typing import Any

from langsmith import Client
from langsmith.run_helpers import get_current_run_tree, get_tracing_context, trace, tracing_context
from langsmith.run_trees import RunTree

from .settings import Settings

FLUSH_SECONDS = 5.0  # the longest the end of a turn waits for its trace to be sent
HIDDEN = "[hidden]"
# What a mistake, or someone trying a drill, might put in the text. Best effort: it is no reason to
# trace a live question, which is never done.
_PRIVATE = re.compile("|".join([
    r"\b(?:sk|lsv2)[-_][A-Za-z0-9_-]{8,}",  # API keys
    r"\bpostgres(?:ql)?://\S+",
    r"\bBearer\s+[\w.~+/=-]{8,}",
    r"[\w.+-]+@[\w-]+\.[\w.-]+",  # email
    r"(?<!\d)(?:\+?1[ .-]?)?(?!\d{10})\(?\d{3}\)?[ .-]?\d{3}[ .-]?\d{4}(?!\d)",  # phone
    r"(?<!\w)\+?1?\d{10}(?!\w)",  # the same in one run of digits, which a commit's id can hold too
    r"\b[a-z]\d[a-z][ -]?\d[a-z]\d\b",  # postal code
    # a street address, as typed or as part of a place's key
    r"\b\d{1,5}[a-z]?(?:[ -][\w'.]+){0,4}?[ -](?:st|street|ave|avenue|rd|road|dr|drive|blvd|way|lane|cres|"
    r"crescent|court|place|hwy|highway)\b",
    r"-?\d{2,3}\.\d{3,}",  # coordinates
    r"/b/[\w-]+(?:#\S*)?", r"(?<![\w-])[\w-]{43}(?![\w-])",  # a board's link, and the token it holds
]), re.IGNORECASE)


def _mask(value: Any, secrets: tuple[str, ...]) -> Any:
    if isinstance(value, str):
        for secret in secrets:
            value = value.replace(secret, HIDDEN)
        return _PRIVATE.sub(HIDDEN, value)
    if isinstance(value, dict):
        return {_mask(k, secrets): _mask(v, secrets) for k, v in value.items()}
    if isinstance(value, list):
        return [_mask(v, secrets) for v in value]
    return value


def hide(value: Any) -> Any:
    """The same patterns, for words on their way to a model that does not need them."""
    return _mask(value, ())


@functools.lru_cache(maxsize=4)  # a client keeps a sending thread: one is enough
def _client(endpoint: str, key: str, secrets: tuple[str, ...]) -> Client:
    return Client(
        api_url=endpoint or None, api_key=key, omit_traced_runtime_info=True,
        anonymizer=functools.partial(_mask, secrets=secrets),
    )


def client_for(settings: Settings, records_from: str) -> Client | None:
    """The one rule on what may leave: tracing switched on, a key set, and invented records.

    With live official records nothing is sent, whatever the environment says, because a person's
    question can hold an address.
    """
    if not (settings.tracing and settings.langsmith_key) or "live" in (settings.source, records_from):
        return None
    secrets = (settings.api_key, settings.langsmith_key, settings.database_url, settings.cron_secret)
    return _client(settings.langsmith_endpoint, settings.langsmith_key, tuple(s for s in secrets if s))


class Run:
    """One turn or one eval case. Where nothing may be sent, all it does is stop the environment's own
    LangSmith variables from sending anything."""

    def __init__(
        self, settings: Settings, records_from: str, name: str, inputs: dict[str, Any], **metadata: Any
    ) -> None:
        self.client = client_for(settings, records_from)
        self.root: RunTree | None = None
        if self.client is None:
            return
        fields: dict[str, Any] = {"name": name, "run_type": "chain", "inputs": inputs, "extra": {"metadata": metadata}}
        parent = get_current_run_tree()  # a turn inside an eval case
        self.root = parent.create_child(**fields) if parent else RunTree(**fields, ls_client=self.client)
        self.root.post()

    def active(self) -> contextlib.AbstractContextManager[None]:
        """Around each step of the work. Never held across a yield."""
        if self.root is None:
            return tracing_context(enabled=False)
        return tracing_context(enabled=True, parent=self.root, client=self.client)

    async def end(self, outputs: dict[str, Any], error: str | None = None, **metadata: Any) -> None:
        """Close the run and send it now: a serverless function may be frozen right after its reply."""
        if self.root is None or self.client is None:
            return
        self.root.end(outputs=outputs, error=error, metadata=metadata)
        self.root.patch()
        await asyncio.to_thread(self.client.flush, FLUSH_SECONDS)


@contextlib.contextmanager
def span(name: str, run_type: str, inputs: dict[str, Any], **metadata: Any) -> Iterator[dict[str, Any]]:
    """A step inside a run; put what came of it in the dict it gives. Only `Run.active()` switches
    it on: the environment alone never does."""
    outputs: dict[str, Any] = {}
    if get_tracing_context()["enabled"] is not True:
        yield outputs
        return
    with trace(name, run_type=run_type, inputs=inputs, metadata=metadata) as run:  # type: ignore[arg-type]
        try:
            yield outputs
        finally:
            run.add_outputs(outputs)
