"""Turning a person's words into board operations, as a graph. Nothing here saves a board.

    begin -> gate -> plan -> locate -> check        plan -> gate again to repair
    begin -> locate                                 when the person answered a question

The model only proposes; proposals.py holds what it sees and what it may write. Code finds each
address and applies the operations. A step (the request, an answer, a correction) is one run of the
draft's thread, and `shown`, the one thing the person can act on, is written whole by the last node:
a question by locate, a preview by check. A step that does not finish changes nothing they can act
on. The person is waited for between runs, not with interrupt(): a resume value sticks to its
checkpoint, so a cut-off correction would be replayed in place of the next one.
"""

from __future__ import annotations

import asyncio
import contextlib
import secrets
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal, TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langgraph.types import Command
from langsmith.run_helpers import tracing_context
from pydantic import ValidationError

from .board import AddSite, Board, Op, Spot, apply, blank
from .domain import Place
from .llm import Message, Model, ModelError, Truncated
from .places import PlaceNotFound, Places
from .proposals import (
    OPS,
    PROMPT,
    TOOL,
    Proposal,
    address_of,
    as_told,
    changes,
    dumps,
    objections,
    placed,
    refused,
)
from .settings import Settings

MAX_OUTPUT = 8000  # tokens: a board of fifty buildings is a long reply
SLOW = "That took too long, and nothing was saved. Try fewer buildings at once, or add them one by one."
UNREACHED = "The assistant could not be reached. Try again shortly, or add buildings one by one."
NOT_PASSED = (
    "I could not turn that into changes that pass FireLens's checks. "
    "Say it another way, or add buildings one by one."
)
SPENT = "This draft has had all the changes it can take. Approve what you see, or start again."
TOO_BIG = "This is more than the assistant can take at once. Make the change by hand, or ask for less."
NO_LOOKUP = "Place lookup is unavailable right now, and nothing was saved. Try again shortly."
NOTHING = "I found nothing to change."


class State(TypedDict, total=False):
    base: dict[str, Any]  # the board being changed; a blank one for a new board
    version: int | None  # of base; None: a new board
    shown: dict[str, Any] | None  # what the person can act on now
    calls: int
    usd: float
    held: float  # set aside in `usd` for the call now being made
    text: str | None  # this step: what they typed
    choices: dict[str, Any] | None  # this step: their answers, by site name
    said: list[str]  # their request and corrections; a typed address is kept in `ops`
    ops: list[dict[str, Any]]  # as the model sent them, without points
    spots: dict[str, dict[str, Any]]  # points found or chosen, by site and address
    note: str
    messages: list[Message]
    tier: str
    why: str  # the last thing that went wrong
    failure: str  # set: the step failed


@dataclass
class Context:
    """What the nodes share for one step. Graph context, not state, so it is never stored."""

    model: Model
    places: Places
    settings: Settings
    deadline: float = field(init=False)

    def __post_init__(self) -> None:
        self.deadline = time.monotonic() + self.settings.build_seconds

    def left(self) -> float:
        return max(0.0, self.deadline - time.monotonic())


def _fail(message: str) -> Command[Any]:
    return Command(goto=END, update={"failure": message})


def _site(o: Any, base: Board) -> str:
    """The name the person knows the site by."""
    if isinstance(o, AddSite):
        return o.name
    return next((s.name for s in base.sites if o.site in (s.id, s.name)), o.site)


def _key(site: str, address: str) -> str:
    return f"{site}\n{address}".casefold()


def _spot(p: Place) -> dict[str, Any]:
    return Spot(label=p.label[:120], lat=p.lat, lon=p.lon, exact=p.exact).model_dump()


def located(shown: Any, base: Board) -> list[Op]:
    """The operations of a preview with their points, ready for `board.apply`."""
    return [
        placed(o, Spot(**shown["spots"][_key(_site(o, base), a)])) if (a := address_of(o)) else o
        for o in OPS.validate_python(shown["ops"])
    ]


def _kept(state: State, spots: dict[str, Any]) -> dict[str, Any]:
    """What a later step, and approval, start from."""
    return {"ops": state["ops"], "spots": spots, "said": state["said"], "note": state["note"]}


async def _begin(state: State) -> Command[Literal["gate", "locate"]]:
    """A step starts from what the person last saw, never from what a cut-off step half did."""
    shown: dict[str, Any] = state.get("shown") or {}
    base = Board.model_validate(state["base"])
    said, ops, spots = list(shown.get("said", [])), list(shown.get("ops", [])), dict(shown.get("spots", {}))
    for name, choice in (state.get("choices") or {}).items():
        address = next(q["address"] for q in shown["sites"] if q["name"] == name)
        if isinstance(choice, str):  # another address, in their words, looked up like any other
            ops = [
                {**raw, "address": choice} if address_of(o) == address and _site(o, base) == name else raw
                for raw, o in zip(ops, OPS.validate_python(ops), strict=True)
            ]
        else:  # one of the places offered; the route has checked that it was
            spots[_key(name, address)] = choice
    # The note was shown with the question, and may be about what has just been answered.
    note = "" if state.get("choices") else shown.get("note", "")
    update: State = {"ops": ops, "spots": spots, "note": note,
                     "tier": "expert", "why": "", "failure": ""}
    if not (text := state.get("text")):
        return Command(goto="locate", update={**update, "said": said})
    get_stream_writer()({"type": "step", "step": "planning"})
    today = f"<board>{dumps(as_told(base))}</board>" if state["version"] else "This is a new, empty board."
    if shown:
        today += (f"\n<earlier_requests>{dumps(said)}</earlier_requests>"
                  f"\n<your_operations_not_applied>{dumps(ops)}</your_operations_not_applied>"
                  "\nThey now correct that. Send every operation again, with the correction.")
    messages = [{"role": "system", "content": PROMPT},
                {"role": "user", "content": f"{today}\n<request>{text}</request>"}]
    return Command(goto="gate", update={**update, "said": [*said, text], "messages": messages})


async def _gate(state: State, *, runtime: Runtime[Context]) -> Command[Literal["plan", "__end__"]]:
    """A call is made only if the dearest it could be still fits under the cap.

    That price is set aside before the call, so one that is hung up on has still been counted. It
    takes three bytes sent as a token at the fewest, and the longest reply.
    """
    limits = runtime.context.settings
    tier = limits.tiers[state["tier"]]
    sent = len(dumps([state["messages"], TOOL]).encode()) / 3
    most = (sent * tier.usd_per_m_in + MAX_OUTPUT * tier.usd_per_m_out) / 1e6
    if state["calls"] >= limits.max_build_calls or state["usd"] + most > limits.build_usd:
        return _fail(state["why"] or (SPENT if state["calls"] else TOO_BIG))
    return Command(goto="plan", update={"calls": state["calls"] + 1, "usd": state["usd"] + most, "held": most})


async def _plan(state: State, *, runtime: Runtime[Context]) -> Command[Literal["gate", "locate", "__end__"]]:
    ctx, messages = runtime.context, state["messages"]
    before = state["usd"] - state["held"]
    if ctx.left() < 1:
        return _fail(SLOW)
    try:
        async with asyncio.timeout(ctx.left()):
            reply = await ctx.model.complete(
                ctx.settings.tiers[state["tier"]], messages, [TOOL], timeout=ctx.left(), max_tokens=MAX_OUTPUT
            )
    except TimeoutError:
        return _fail(SLOW)
    except Truncated as cut:
        more = {"role": "user", "content": "Your reply was cut off. Send it again, more briefly."}
        return Command(goto="gate", update={
            "messages": [*messages, more], "usd": before + cut.reply.usd, "why": NOT_PASSED})
    except ModelError:  # the expert's provider is down: the main model gets one try
        if state["tier"] == "main":
            return _fail(UNREACHED)
        return Command(goto="gate", update={"tier": "main", "why": UNREACHED, "usd": before})
    usd = before + reply.usd
    calls = [c for c in reply.tool_calls if c.name == "propose"]
    problems = ["Call `propose` once, with every operation."]
    if len(calls) == 1:
        try:
            proposal = Proposal.model_validate_json(calls[0].arguments)
            addresses = [o.get("address", "") for o in state["ops"]]  # theirs to repeat
            problems = objections(
                proposal, Board.model_validate(state["base"]), [*state["said"], *addresses])
        except ValidationError as error:
            problems = [f"{'.'.join(map(str, e['loc']))}: {e['msg']}." for e in error.errors()[:5]]
    if problems:
        return Command(goto="gate", update={
            "usd": usd, "why": NOT_PASSED, "messages": refused(messages, reply, problems)})
    ops = [o.model_dump(mode="json", exclude_unset=True) for o in proposal.ops]
    return Command(goto="locate", update={"usd": usd, "ops": ops, "note": proposal.note})


async def _locate(state: State, *, runtime: Runtime[Context]) -> Command[Literal["check", "__end__"]]:
    """Every address gets the one match it has, or the person is asked. Nothing is guessed."""
    ctx, base = runtime.context, Board.model_validate(state["base"])
    spots = dict(state["spots"])
    pairs = [(_site(o, base), a) for o in OPS.validate_python(state["ops"]) if (a := address_of(o))]
    wanted = {_key(*pair): pair for pair in pairs if _key(*pair) not in spots}
    if not wanted:
        return Command(goto="check")
    get_stream_writer()({"type": "step", "step": "finding addresses"})
    gate = asyncio.Semaphore(5)  # be polite to the geocoder

    async def look(address: str) -> Place | PlaceNotFound:
        async with gate:
            try:
                return await ctx.places.resolve(address)
            except PlaceNotFound as miss:
                return miss

    try:
        async with asyncio.timeout(ctx.left()):
            found = await asyncio.gather(*(look(address) for _, address in wanted.values()))
    except TimeoutError:
        return _fail(SLOW)
    asked = []
    for (key, (site, address)), place in zip(wanted.items(), found, strict=True):
        if isinstance(place, Place):
            spots[key] = _spot(place)
        elif place.down:
            return _fail(NO_LOOKUP)
        else:
            candidates = [_spot(p) for p in place.candidates]
            asked.append({"name": site, "address": address, "candidates": candidates})
    if not asked:
        return Command(goto="check", update={"spots": spots})
    shown = {"type": "question", "sites": asked, **_kept(state, spots)}
    return Command(goto="__end__", update={"shown": shown})


async def _check(state: State) -> Command[Literal["__end__"]]:
    get_stream_writer()({"type": "step", "step": "checking"})
    base = Board.model_validate(state["base"])
    board = apply(base, located(state, base), datetime.now(UTC))
    if board == base:
        return _fail(f"{NOTHING} {state['note']}".strip())
    shown = {"type": "preview", "id": secrets.token_hex(8), "board": board.model_dump(mode="json"),
             "changes": changes(base, board, new=state["version"] is None),
             **_kept(state, state["spots"])}
    return Command(goto="__end__", update={"shown": shown})


def unanswerable(shown: dict[str, Any], choices: dict[str, Spot | str]) -> str:
    """Why these do not answer what was asked. A point is taken only if it was one of those offered."""
    asked = {q["name"]: q["candidates"] for q in shown["sites"]} if shown["type"] == "question" else {}
    for name, choice in choices.items():
        if name not in asked:
            return f"There is no question about “{name}”."
        if isinstance(choice, Spot) and choice.model_dump() not in asked[name]:
            return "That is not one of the places offered."
    return ""


_graph = StateGraph(State, context_schema=Context)
_graph.add_node("begin", _begin)
_graph.add_node("gate", _gate)
_graph.add_node("plan", _plan)
_graph.add_node("locate", _locate)
_graph.add_node("check", _check)
_graph.add_edge(START, "begin")


def compiled(checkpointer: Any) -> Any:
    return _graph.compile(checkpointer=checkpointer)


def start(text: str, board: Board | None, version: int | None) -> State:
    """The inputs of a draft's first step. No board: a new one."""
    base = (board or blank("My board")).model_dump(mode="json")
    return {"base": base, "version": version, "shown": None, "calls": 0, "usd": 0.0, "held": 0.0,
            "text": text, "choices": None}


async def run(graph: Any, thread: str, inputs: State, context: Context) -> AsyncIterator[dict[str, Any]]:
    """One step, yielding its progress events. Untraced: the state holds points and phone numbers."""
    config = {"configurable": {"thread_id": thread}}
    stream = graph.astream(inputs, config, context=context, stream_mode="custom", durability="sync")
    async with contextlib.aclosing(stream):
        while True:
            with tracing_context(enabled=False):
                event = await anext(stream, None)
            if event is None:
                return
            yield event


async def read(graph: Any, thread: str) -> dict[str, Any]:
    return (await graph.aget_state({"configurable": {"thread_id": thread}})).values


@dataclass(frozen=True)
class Result:
    type: Literal["preview", "question", "unchanged", "failed"]
    board: Board | None = None  # as it would be saved; "unchanged": as it stays
    ops: list[Op] = field(default_factory=list)  # with their points, ready for `board.apply`
    changes: list[str] = field(default_factory=list)
    note: str = ""
    questions: list[dict[str, Any]] = field(default_factory=list)  # still open: name, address, candidates
    message: str = ""  # what the person is told when nothing is proposed
    asked: tuple[str, ...] = ()  # every site they were asked about
    calls: int = 0
    usd: float = 0.0


async def draft(
    request: str, board: Board | None, model: Model, places: Places, settings: Settings,
    answers: dict[str, str] | None = None,
) -> Result:
    """A request through the same graph with no HTTP and no database, for the evaluation.

    `answers` are what the person replies when asked, by site name: an offered candidate's label, or
    another address. Each is given once; a site with no answer leaves the result a question.
    """
    graph, replies, asked = compiled(InMemorySaver()), dict(answers or {}), []
    inputs = start(request, board, None if board is None else 1)
    while True:
        async for _ in run(graph, "eval", inputs, Context(model, places, settings)):
            pass
        values = await read(graph, "eval")
        shown = values["shown"]
        if values["failure"] or shown["type"] != "question":
            break
        asked += [q["name"] for q in shown["sites"] if q["name"] not in asked]
        choices = {
            q["name"]: next((c for c in q["candidates"] if c["label"] == reply), reply)
            for q in shown["sites"] if (reply := replies.pop(q["name"], None))
        }
        if not choices:
            break
        inputs = {"text": None, "choices": choices}
    base = Board.model_validate(values["base"])
    common: dict[str, Any] = {"asked": tuple(asked), "calls": values["calls"], "usd": values["usd"]}
    if failure := values["failure"]:
        if failure.startswith(NOTHING):
            return Result("unchanged", base, note=values["note"], message=failure, **common)
        return Result("failed", message=failure, **common)
    if shown["type"] == "question":
        return Result("question", note=shown["note"], questions=shown["sites"], **common)
    return Result("preview", Board.model_validate(shown["board"]), located(shown, base),
                  shown["changes"], shown["note"], **common)
