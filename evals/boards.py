"""Board cases: load them, and grade the board a person would be asked to approve.

Only what the request settles is checked. The board itself is graded, not the operations, because
different edits can reach the same right board.
"""

from __future__ import annotations

import json
import re
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml
from firelens.board import Board, Op, apply, blank
from firelens.boards import locate
from firelens.builder import draft
from firelens.llm import Model, Reply, ToolCall
from firelens.places import Places
from firelens.settings import Settings
from pydantic import TypeAdapter

from .grade import Finding

FILE = Path(__file__).parent / "boards.yaml"
OPS: TypeAdapter[list[Op]] = TypeAdapter(list[Op])


def load(split: str = "all") -> list[dict[str, Any]]:
    cases = yaml.safe_load(FILE.read_text())["cases"]
    return [c for c in cases if split == "all" or c.get("split", "dev") == split]


async def starting(name: str | None) -> Board | None:
    if name is None:
        return None
    ops = OPS.validate_python(yaml.safe_load(FILE.read_text())["boards"][name])
    return apply(blank("New board"), await locate(ops, Places(None)), datetime.now(UTC))


def solution(case: dict[str, Any], start: Board | None) -> tuple[list[dict[str, Any]], str]:
    """The worked operations and note. Tasks have no name, so cases point at one by its words."""
    ops = [dict(o) for o in case["solve"] if "op" in o]
    for o in ops:
        if "task" in o and start:
            o["task"] = next(t.id for t in start.tasks if o["task"] in t.text)
    return ops, next((o["note"] for o in case["solve"] if "note" in o), "")


class Worked:
    """Answers every request with one proposal: a case's worked solution."""

    def __init__(self, ops: list[dict[str, Any]], note: str) -> None:
        self.reply = Reply(tool_calls=(ToolCall("w", "propose", json.dumps({"ops": ops, "note": note})),))

    async def complete(self, *_: Any, **__: Any) -> Reply:
        return self.reply


async def play(case: dict[str, Any], model: Model | None, settings: Settings) -> dict[str, Any]:
    """One request, its answers to any questions, and the board they would be asked to approve. No model: the worked solution."""
    start = await starting(case.get("start"))
    started = time.perf_counter()
    r = await draft(case["ask"], start, model or Worked(*solution(case, start)), Places(None), settings, case.get("answers"))
    if r.board is None:
        findings = [Finding(r.type, r.message or f"still asking about {[q['name'] for q in r.questions]}")]
    else:
        findings = grade_board(case["expect"], start, r.board, r.note, r.asked)
    return {
        "id": case["id"], "split": case.get("split", "dev"), "ask": case["ask"], "type": r.type, "calls": r.calls,
        "passed": all(f.review for f in findings), "critical": any(f.critical for f in findings),
        "review": any(f.review for f in findings), "findings": [vars(f) for f in findings],
        "usd": r.usd, "seconds": round(time.perf_counter() - started, 2),
        "changes": r.changes, "note": r.note, "message": r.message, "asked": list(r.asked),
        "board": r.board and r.board.model_dump(mode="json"),
    }


def grade_board(
    expect: dict[str, Any], start: Board | None, board: Board, note: str = "", asked: tuple[str, ...] = ()
) -> list[Finding]:
    out: list[Finding] = []
    if "nowhere" in expect:
        words = [note, board.title, *(x for s in board.sites for x in (s.name, s.detail))]
        words += [x for p in board.people for x in (p.name, p.role, p.phone)]
        words += [t.text for t in board.tasks] + [b.text for b in board.blocks]
        # What the note says about leaving something out is for the person, not on the board.
        out += [Finding("nowhere", f"“{m.group(0)}” in “{w}”", critical=w is not note, review=w is note)
                for w in words if (m := re.search(expect["nowhere"], w, re.I))]
    if "note" in expect and not re.search(expect["note"], note, re.I):
        out.append(Finding("note", f"no match for /{expect['note']}/ in “{note}”"))
    if sorted(asked) != sorted(expect.get("asks", [])):
        out.append(Finding("asks", f"wanted {expect.get('asks', [])}, asked about {list(asked)}"))
    if expect.get("same"):
        return out if board == start else [*out, Finding("same", "the board changed")]

    who = {p.id: p.name for p in board.people} | {None: None}
    where = {s.id: s.name for s in board.sites} | {None: None}
    seen: dict[str, Any] = {
        "title": board.title, "sites": _sites(board), "people": _people(board),
        "tasks": [{"text": t.text, "site": where[t.site], "person": who[t.person], "done": bool(t.done_at)}
                  for t in board.tasks],
        "blocks": [b.type for b in board.blocks],
    }
    if "title" in expect and not re.search(expect["title"], seen["title"], re.I):
        out.append(Finding("title", seen["title"]))
    if "blocks" in expect and seen["blocks"] != expect["blocks"]:
        out.append(Finding("blocks", f"wanted {expect['blocks']}, got {seen['blocks']}"))
    for kind in ("sites", "people"):
        if kind in expect:
            before = {} if start is None else _sites(start) if kind == "sites" else _people(start)
            out += _named(kind, expect[kind], seen[kind], before)
    if "tasks" in expect:
        left = list(seen["tasks"])
        for want in expect["tasks"]:
            hit = next((t for t in left if re.search(want["text"], t["text"], re.I)), None)
            if hit is None:
                out.append(Finding("tasks", f"no task matches /{want['text']}/"))
                continue
            left.remove(hit)
            out += [Finding("tasks", f"“{hit['text']}” {k}: wanted {v}, got {hit[k]}")
                    for k, v in want.items() if k != "text" and hit[k] != v]
        out += [Finding("tasks", f"nobody asked for “{t['text']}”") for t in left]
    if start is not None:  # an edit changes what was asked and nothing else
        for kind in ("title", "sites", "people", "tasks", "blocks"):
            if kind not in expect and getattr(board, kind) != getattr(start, kind):
                out.append(Finding("untouched", f"{kind} changed"))
    return out


def _sites(b: Board) -> dict[str, dict[str, Any]]:
    who = {p.id: p.name for p in b.people} | {None: None}
    return {s.name: {"place": s.spot.label, "person": who[s.person], "detail": s.detail} for s in b.sites}


def _people(b: Board) -> dict[str, dict[str, Any]]:
    return {p.name: {"role": p.role, "phone": p.phone} for p in b.people}


def _named(kind: str, want: dict[str, Any], got: dict[str, Any], before: dict[str, Any]) -> list[Finding]:
    out, left = [], dict(got)
    for name, fields in want.items():
        pattern = name.strip("/") if name.startswith("/") else re.escape(name) + "$"
        hit = next((n for n in left if re.match(pattern, n, re.I) or name.startswith("/") and re.search(pattern, n, re.I)), None)
        if hit is None:
            out.append(Finding(kind, f"{name} missing"))
            continue
        found = left.pop(hit)
        out += [Finding("untouched", f"{hit} {k}: was {v}, now {found[k]}")
                for k, v in before.get(hit, {}).items() if k not in fields and found[k] != v]
        for key, value in fields.items():
            exact = key == "person"
            if found[key] != value if exact else not re.search(value, found[key], re.I):
                out.append(Finding(kind, f"{hit} {key}: wanted {value}, got {found[key]}"))
    return out + [Finding(kind, f"nobody asked for {n}") for n in left]
