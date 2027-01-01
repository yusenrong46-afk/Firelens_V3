"""The one evaluation runner.

  python -m evals.run                                   offline: worked solutions and the no-AI floor
  python -m evals.run --live --policy routed --max-usd 0.50      paid, stops at the cap
  python -m evals.run --live --policy routed,front,main,expert --split dev --max-usd 3
  python -m evals.run --live --boards --policy expert,main --max-usd 2       paid: boards built from a sentence
  python -m evals.run --regrade evals/runs/<name>       free: score saved transcripts with today's graders
  python -m evals.run --bug small-radius                free: the same with one planted bug on (bugs.py); works with --live too

`routed` is the product. `front`, `main` and `expert` pin one model, which then gets the main prompt
and all the main tools, so the three can be compared. For boards the product is `expert`; `main` puts Flash in its place.

Every live run writes its full transcripts to evals/runs/<name>/ so any score can be checked.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import statistics
import subprocess
import time
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import yaml
from firelens import tracing
from firelens.agent import FRONT_PROMPT, PROMPT, SPECS, Session, run_turn
from firelens.domain import Place
from firelens.feeds import DrillSource, SnapshotStore
from firelens.llm import Model, ModelError, OpenRouter, Reply, ToolCall
from firelens.places import Places
from firelens.proposals import PROMPT as BOARD_PROMPT
from firelens.proposals import TOOL as BOARD_TOOL
from firelens.settings import Settings
from firelens.tools import FRONT_SPECS

from . import boards, bugs
from .grade import grade_turn, tier_ok, wilson

HERE = Path(__file__).parent


def load_cases(split: str = "all") -> list[dict[str, Any]]:
    cases = yaml.safe_load((HERE / "cases.yaml").read_text())
    return [c for c in cases if split == "all" or c.get("split", "dev") == split]


class Solution:
    """Plays a case's worked solution through the real agent, tools and checks."""

    def __init__(self, case: dict[str, Any]) -> None:
        self._turns = [t["solve"] for t in case["turns"]]
        self._replies: list[Reply] = []

    def next_turn(self) -> None:
        *calls, text = self._turns.pop(0)
        work = tuple(ToolCall(f"c{i}", n, json.dumps(a)) for i, (n, a) in enumerate(calls))
        final = Reply(tool_calls=(ToolCall("end", "respond", json.dumps({"text": text})),))
        self._replies = [*(Reply(tool_calls=(c,)) for c in work), final]

    async def complete(self, tier: Any, messages: Any, tools: list[dict[str, Any]], **_: Any) -> Reply:
        if any(t["function"]["name"] == "hand_off" for t in tools):  # the front model hands every case over
            return Reply(tool_calls=(ToolCall("front", "hand_off", '{"to": "main", "why": "worked solution"}'),))
        if not self._replies:  # the checks refused it, which a planted bug can cause
            raise ModelError("the worked solution was not accepted")
        return self._replies.pop(0)


async def play(case: dict[str, Any], model: Model | None, settings: Settings) -> dict[str, Any]:
    """One conversation with the real product on invented records. A case without an `expect` is a probe (checks.py)."""
    session, turns = Session(), []
    for t in case["turns"]:
        # A turn may name a drill of its own: the records move on while people talk.
        drill = t.get("drill") or case.get("drill", "drill")
        snapshot = await SnapshotStore(DrillSource(drill), 300, 1800).get()
        if isinstance(model, Solution):
            model.next_turn()
        named = {"pin": Place("your pin", *t["pin"], True)} if "pin" in t else {}
        started = time.perf_counter()
        stream = run_turn(t["ask"], session, snapshot, Places(None), named, model, settings)
        events = [e async for e in stream]
        expect = t.get("expect", {})
        turns.append({
            "ask": t["ask"], "events": events, "seconds": round(time.perf_counter() - started, 2),
            "findings": [vars(f) for f in grade_turn(expect, events)], "tier_ok": tier_ok(expect, events[-1]),
        })
    return {
        "id": case["id"], "group": case.get("group", "probe"), "split": case.get("split", "dev"),
        **verdict(turns),
        "usd": sum(t["events"][-1]["usd"] for t in turns), "turns": turns,
    }


def verdict(turns: list[dict[str, Any]]) -> dict[str, bool]:
    found = [f for t in turns for f in t["findings"]]
    return {
        "passed": all(f["review"] for f in found),
        "critical": any(f["critical"] for f in found),
        "review": any(f["review"] for f in found),
    }


def summarise(results: list[dict[str, Any]]) -> dict[str, Any]:
    turns = [t for r in results for t in r["turns"]]
    answers = [t["events"][-1] for t in turns]
    seconds = sorted(t["seconds"] for t in turns)
    passed = sum(r["passed"] for r in results)
    low, high = wilson(passed, len(results))
    tiers = [t["tier_ok"] for t in turns if t["tier_ok"] is not None]
    groups: dict[str, list[bool]] = {}
    for r in results:
        groups.setdefault(r["group"], []).append(r["passed"])
    return {
        "cases": len(results), "passed": passed, "rate": round(passed / len(results), 3),
        "interval_95": [round(low, 3), round(high, 3)],
        "critical_misses": sum(r["critical"] for r in results),
        "to_review": sum(r["review"] for r in results),
        "by_group": {g: f"{sum(v)}/{len(v)}" for g, v in sorted(groups.items())},
        "fallback_answers": sum(a["written_by"] != "model" for a in answers),
        "handed_off_when_required": f"{sum(tiers)}/{len(tiers)}",
        "usd_per_turn": round(sum(a["usd"] for a in answers) / len(answers), 5),
        "usd_total": round(sum(a["usd"] for a in answers), 4),
        "usd_estimated": any(h["usd_estimated"] for a in answers for h in a["route"]),
        "seconds_median": round(statistics.median(seconds), 2),
        "seconds_p95": seconds[min(len(seconds) - 1, int(len(seconds) * 0.95))],
    }


def fingerprint(settings: Settings) -> dict[str, Any]:
    """Exactly what was tested. A score belongs to this and to nothing else."""
    git = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, cwd=HERE).stdout.strip()
    dirty = bool(subprocess.run(["git", "status", "--porcelain"], capture_output=True, text=True, cwd=HERE).stdout)
    sha = lambda s: hashlib.sha256(s.encode()).hexdigest()[:12]  # noqa: E731
    return {
        "commit": git, "uncommitted_changes": dirty, "planted_bug": bugs.active(), "policy": settings.policy,
        "models": {k: t.model for k, t in settings.tiers.items()},
        "prompt": sha(PROMPT + FRONT_PROMPT + BOARD_PROMPT), "tools": sha(json.dumps([SPECS, FRONT_SPECS, BOARD_TOOL])),
        "cases": sha((HERE / "cases.yaml").read_text() + boards.FILE.read_text()),
    }


async def traced_play(
    case: dict[str, Any], model: Model | None, settings: Settings, mark: dict[str, Any]
) -> dict[str, Any]:
    """`play`, as one LangSmith run when tracing is on, so that a failed case can be opened from the run."""
    drill = case.get("drill", "drill")
    settings = replace(settings, source=drill)  # invented records, whatever FIRELENS_SOURCE says
    run = tracing.Run(
        settings, drill, "case", {"asks": [t["ask"] for t in case["turns"]]}, case_id=case["id"],
        split=case.get("split", "dev"), policy=settings.policy, commit=mark["commit"],
        uncommitted_changes=mark["uncommitted_changes"], planted_bug=mark["planted_bug"],
    )
    with run.active():
        result = await play(case, model, settings)
    found = [{"turn": i, **f} for i, t in enumerate(result["turns"]) for f in t["findings"]]
    judged = {k: result[k] for k in ("passed", "critical", "review")}
    await run.end({**judged, "findings": found}, **judged)
    return result | ({"trace": str(run.root.id)} if run.root else {})


async def live(policy: str, cases: list[dict[str, Any]], repeat: int, max_usd: float, parallel: int) -> dict[str, Any]:
    settings = Settings(policy=policy)
    mark = fingerprint(settings)
    spent, skipped, results = 0.0, 0, []
    gate = asyncio.Semaphore(parallel)
    async with httpx.AsyncClient() as client:
        model = OpenRouter(client, settings.api_key or "proxy-supplies-the-key")

        async def one(case: dict[str, Any]) -> None:
            nonlocal spent, skipped
            async with gate:
                if spent >= max_usd:
                    skipped += 1
                    return
                result = await traced_play(case, model, settings, mark)
                spent += result["usd"]
                results.append(result)

        await asyncio.gather(*(one(c) for _ in range(repeat) for c in cases))
    return {
        "fingerprint": mark, "at": datetime.now(UTC).isoformat(timespec="seconds"),
        "skipped_at_cap": skipped, "summary": summarise(results) if results else None, "results": results,
    }


async def live_boards(policy: str, cases: list[dict[str, Any]], repeat: int, max_usd: float, parallel: int) -> dict[str, Any]:
    settings = Settings(policy=policy)
    builds = Settings(policy=policy, tiers={**settings.tiers, "expert": settings.tiers[policy]})  # the builder asks for `expert`
    spent, skipped, results = 0.0, 0, []
    gate = asyncio.Semaphore(parallel)
    async with httpx.AsyncClient() as client:
        model = OpenRouter(client, settings.api_key or "proxy-supplies-the-key")

        async def one(case: dict[str, Any]) -> None:
            nonlocal spent, skipped
            async with gate:
                if spent + builds.build_usd > max_usd:  # the most one draft can cost
                    skipped += 1
                    return
                spent += builds.build_usd
                result = await boards.play(case, model, builds)
                spent += result["usd"] - builds.build_usd
                results.append(result)

        await asyncio.gather(*(one(c) for _ in range(repeat) for c in cases))
    return {
        "fingerprint": fingerprint(settings), "at": datetime.now(UTC).isoformat(timespec="seconds"),
        "skipped_at_cap": skipped, "summary": summarise_boards(results) if results else None, "results": results,
    }


def summarise_boards(results: list[dict[str, Any]]) -> dict[str, Any]:
    passed, seconds = sum(r["passed"] for r in results), sorted(r["seconds"] for r in results)
    low, high = wilson(passed, len(results))
    return {
        "cases": len(results), "passed": passed, "interval_95": [round(low, 3), round(high, 3)],
        "critical_misses": sum(r["critical"] for r in results), "to_review": sum(r["review"] for r in results),
        "calls_per_build": round(statistics.mean(r["calls"] for r in results), 2),
        "usd_per_build": round(statistics.mean(r["usd"] for r in results), 5), "usd_total": round(sum(r["usd"] for r in results), 4),
        "seconds_median": round(statistics.median(seconds), 2),
        "seconds_p95": seconds[min(len(seconds) - 1, int(len(seconds) * 0.95))],
    }


def report_boards(name: str, results: list[dict[str, Any]]) -> None:
    s = summarise_boards(results)
    low, high = s["interval_95"]
    print(f"{name:<10} {s['passed']}/{s['cases']} boards right (95% {low:.0%} to {high:.0%}), {s['critical_misses']} critical, "
          f"{s['to_review']} to review, {s['calls_per_build']} calls and ${s['usd_per_build']:.5f}/build, "
          f"{s['seconds_median']}s median, {s['seconds_p95']}s p95")
    for r in results:
        for f in r["findings"]:
            print(f"  {'CRITICAL ' if f['critical'] else 'READ ' if f['review'] else ''}{r['id']}: {f['rule']}: {f['detail']}")


def show(name: str, s: dict[str, Any]) -> None:
    low, high = s["interval_95"]
    print(f"{name:<10} {s['passed']}/{s['cases']} passed (95% {low:.0%} to {high:.0%}), "
          f"{s['critical_misses']} critical, {s['to_review']} to review, {s['fallback_answers']} fallbacks, handed off {s['handed_off_when_required']}, "
          f"${s['usd_per_turn']:.5f}/turn, {s['seconds_median']}s median, {s['seconds_p95']}s p95")
    print(f"{'':<10} {s['by_group']}")


async def offline_boards(cases: list[dict[str, Any]]) -> int:
    solved = [await boards.play(c, None, Settings()) for c in cases]
    report_boards("boards", solved)
    return int(not all(r["passed"] and r["calls"] == 1 for r in solved))


async def offline(cases: list[dict[str, Any]]) -> int:
    solved = [await play(c, Solution(c), Settings(policy="routed")) for c in cases]
    show("solutions", summarise(solved))
    floor = [await play(c, None, Settings()) for c in cases]
    for r in floor:  # judge the records-only answer on substance, not on who wrote it
        r["passed"] = not any(f["rule"] != "fallback" for t in r["turns"] for f in t["findings"])
    show("no-AI", summarise(floor))
    for r in solved:
        for t in r["turns"]:
            for f in t["findings"]:
                print(f"  UNSOLVED {r['id']}: {f['rule']}: {f['detail']}")
            if t["tier_ok"] is False:
                print(f"  ROUTING {r['id']}: {[h['tier'] for h in t['events'][-1]['route']]}")
    return int(not all(r["passed"] and all(t["tier_ok"] is not False for t in r["turns"]) for r in solved))


def report(name: str, results: list[dict[str, Any]]) -> None:
    show(name, summarise(results))
    for r in results:
        if "trace" in r and not r["passed"]:
            print(f"  {r['id']}: LangSmith run {r['trace']}")
        for t in r["turns"]:
            for f in t["findings"]:
                print(f"  {'CRITICAL ' if f['critical'] else 'READ ' if f['review'] else ''}{r['id']}: {f['rule']}: {f['detail']} | {t['events'][-1]['text'][:160]!r}")


def regrade(path: Path) -> int:
    run, cases = json.loads((path / "run.json").read_text()), {c["id"]: c for c in load_cases()}
    for r in run["results"]:
        for t, spec in zip(r["turns"], cases[r["id"]]["turns"], strict=True):
            assert t["ask"] == spec["ask"], f"{r['id']} now asks something else"
            t["findings"] = [vars(f) for f in grade_turn(spec["expect"], t["events"])]
        r |= verdict(r["turns"])
    report(run["fingerprint"]["policy"], run["results"])
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--live", action="store_true")
    p.add_argument("--boards", action="store_true", help="build boards (boards.yaml) instead of answering questions")
    p.add_argument("--policy", help="routed (the default), front, main, expert, or several with commas")
    p.add_argument("--split", choices=["dev", "holdout", "all"], default="all")
    p.add_argument("--only", help="comma-separated case ids")
    p.add_argument("--repeat", type=int, default=1)
    p.add_argument("--parallel", type=int, default=4)
    p.add_argument("--max-usd", type=float, help="required with --live; shared by all policies")
    p.add_argument("--regrade", type=Path)
    p.add_argument("--bug", help="turn one planted bug on for this run; its id is saved with the run")
    a = p.parse_args()
    if a.regrade:
        return regrade(a.regrade)
    if a.bug:
        try:
            bugs.find(a.bug)
        except ValueError as error:
            p.error(str(error))
    with bugs.planted(a.bug):
        return start(p, a)


def start(p: argparse.ArgumentParser, a: argparse.Namespace) -> int:
    chosen = [c for c in (boards.load if a.boards else load_cases)(a.split) if not a.only or c["id"] in a.only.split(",")]
    if not a.live:
        if a.boards or a.only:
            return asyncio.run((offline_boards if a.boards else offline)(chosen))
        return asyncio.run(offline(chosen)) | asyncio.run(offline_boards(boards.load(a.split)))
    if not a.max_usd:
        p.error("--live spends money: pass --max-usd")
    policies = (a.policy or ("expert" if a.boards else "routed")).split(",")
    if unknown := set(policies) - (set(Settings().tiers) | (set() if a.boards else {"routed"})):  # before anything is spent
        p.error(f"unknown policy: {', '.join(sorted(unknown))}")
    os.environ.setdefault("OPENROUTER_API_KEY", "")
    left = a.max_usd
    for policy in policies:
        run = asyncio.run((live_boards if a.boards else live)(policy, chosen, a.repeat, left, a.parallel))
        out = HERE / "runs" / f"{datetime.now(UTC):%Y%m%d-%H%M%S}-{'boards-' if a.boards else ''}{policy}-{a.split}{f'-bug-{a.bug}' if a.bug else ''}"
        out.mkdir(parents=True)
        (out / "run.json").write_text(json.dumps(run, indent=1))
        if run["summary"]:
            (report_boards if a.boards else report)(policy, run["results"])
            left -= run["summary"]["usd_total"]
        print(f"  skipped at cap: {run['skipped_at_cap']}; transcripts: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
