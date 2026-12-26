"""The one evaluation runner.

  python -m evals.run                                   offline: worked solutions and the no-AI floor
  python -m evals.run --live --policy routed --max-usd 0.50      paid, stops at the cap
  python -m evals.run --live --policy routed,front,main,expert --split dev --max-usd 3
  python -m evals.run --regrade evals/runs/<name>       free: score saved transcripts with today's graders

`routed` is the product. `front`, `main` and `expert` pin one model, which then gets the main prompt
and all the main tools, so the three can be compared.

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
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import yaml
from firelens.agent import FRONT_PROMPT, PROMPT, SPECS, Session, run_turn
from firelens.domain import Place
from firelens.feeds import DrillSource, SnapshotStore
from firelens.llm import Model, OpenRouter, Reply, ToolCall
from firelens.places import Places
from firelens.settings import Settings
from firelens.tools import FRONT_SPECS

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
        return self._replies.pop(0)


async def play(case: dict[str, Any], model: Model | None, settings: Settings) -> dict[str, Any]:
    snapshot = await SnapshotStore(DrillSource(case.get("drill", "drill")), 300, 1800).get()
    session, turns = Session(), []
    for t in case["turns"]:
        if isinstance(model, Solution):
            model.next_turn()
        named = {"pin": Place("your pin", *t["pin"], True)} if "pin" in t else {}
        started = time.perf_counter()
        stream = run_turn(t["ask"], session, snapshot, Places(None), named, model, settings)
        events = [e async for e in stream]
        findings = grade_turn(t["expect"], events)
        turns.append({
            "ask": t["ask"], "events": events, "seconds": round(time.perf_counter() - started, 2),
            "findings": [vars(f) for f in findings], "tier_ok": tier_ok(t["expect"], events[-1]),
        })
    return {
        "id": case["id"], "group": case["group"], "split": case.get("split", "dev"),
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
        "commit": git, "uncommitted_changes": dirty, "policy": settings.policy,
        "models": {k: t.model for k, t in settings.tiers.items()},
        "prompt": sha(PROMPT + FRONT_PROMPT), "tools": sha(json.dumps([SPECS, FRONT_SPECS])), "cases": sha((HERE / "cases.yaml").read_text()),
    }


async def live(policy: str, cases: list[dict[str, Any]], repeat: int, max_usd: float, parallel: int) -> dict[str, Any]:
    settings = Settings(policy=policy)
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
                result = await play(case, model, settings)
                spent += result["usd"]
                results.append(result)

        await asyncio.gather(*(one(c) for _ in range(repeat) for c in cases))
    return {
        "fingerprint": fingerprint(settings), "at": datetime.now(UTC).isoformat(timespec="seconds"),
        "skipped_at_cap": skipped, "summary": summarise(results) if results else None, "results": results,
    }


def show(name: str, s: dict[str, Any]) -> None:
    low, high = s["interval_95"]
    print(f"{name:<10} {s['passed']}/{s['cases']} passed (95% {low:.0%} to {high:.0%}), "
          f"{s['critical_misses']} critical, {s['to_review']} to review, {s['fallback_answers']} fallbacks, handed off {s['handed_off_when_required']}, "
          f"${s['usd_per_turn']:.5f}/turn, {s['seconds_median']}s median, {s['seconds_p95']}s p95")
    print(f"{'':<10} {s['by_group']}")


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
    p.add_argument("--policy", default="routed", help="routed, front, main, expert, or several with commas")
    p.add_argument("--split", choices=["dev", "holdout", "all"], default="all")
    p.add_argument("--only", help="comma-separated case ids")
    p.add_argument("--repeat", type=int, default=1)
    p.add_argument("--parallel", type=int, default=4)
    p.add_argument("--max-usd", type=float, help="required with --live; shared by all policies")
    p.add_argument("--regrade", type=Path)
    a = p.parse_args()
    if a.regrade:
        return regrade(a.regrade)
    cases = load_cases(a.split)
    if a.only:
        cases = [c for c in cases if c["id"] in a.only.split(",")]
    if not a.live:
        return asyncio.run(offline(cases))
    if not a.max_usd:
        p.error("--live spends money: pass --max-usd")
    if unknown := set(a.policy.split(",")) - {"routed", *Settings().tiers}:  # before anything is spent
        p.error(f"unknown policy: {', '.join(sorted(unknown))}")
    os.environ.setdefault("OPENROUTER_API_KEY", "")
    left = a.max_usd
    for policy in a.policy.split(","):
        run = asyncio.run(live(policy, cases, a.repeat, left, a.parallel))
        out = HERE / "runs" / f"{datetime.now(UTC):%Y%m%d-%H%M%S}-{policy}-{a.split}"
        out.mkdir(parents=True)
        (out / "run.json").write_text(json.dumps(run, indent=1))
        if run["summary"]:
            report(policy, run["results"])
            left -= run["summary"]["usd_total"]
        print(f"  skipped at cap: {run['skipped_at_cap']}; transcripts: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
