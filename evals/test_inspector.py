"""The bug-finding benchmark, tested: each planted bug is caught, clean code is not accused, and no server can turn one on.

What the held-out bugs do is never spelled out here.
"""

from __future__ import annotations

import ast
import asyncio
import copy
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from firelens.settings import Settings
from firelens.situation import assess

from evals import bugs, checks, run
from evals.bugs_held_out import HELD_OUT
from evals.checks import inspect, judge, wordings

ROOT = Path(__file__).resolve().parents[1]
ALL = [*bugs.TUNING, *HELD_OUT]
by_id = pytest.mark.parametrize("bug", ALL, ids=lambda b: b.id)


async def solved(probe: dict[str, Any]) -> dict[str, Any]:
    return await run.play({"id": "probe", **probe}, run.Solution(probe), Settings(policy="routed"))


async def without_ai(probe: dict[str, Any]) -> dict[str, Any]:
    return await run.play(probe, None, Settings())


def look(probe: dict[str, Any], play=solved, bug: str | None = None) -> dict[str, Any]:
    return asyncio.run(inspect([{"id": "probe", **probe}], play, bug))[0]


def rules(report: dict[str, Any]) -> set[str]:
    return {f["rule"] for f in report["failures"]}


def ask(question: str, *solve: Any, **more: Any) -> dict[str, Any]:
    return {"ask": question, "solve": list(solve), **more}


@by_id
def test_each_bug_is_caught_and_the_same_conversation_passes_on_clean_code(bug) -> None:
    assert bug.rules <= rules(look(bug.witness, bug=bug.id))
    clean = look(bug.witness)
    assert not clean["failures"] and not clean["not_replayed"] and not clean["incomplete"]


def test_twelve_bugs_half_of_them_held_out_and_every_check_has_one() -> None:
    assert len(bugs.TUNING) == len(HELD_OUT) == 6 and len({b.id for b in ALL}) == 12
    # None for tuning stops a turn from ending, so the next test breaks the product by hand for `answered`.
    assert set().union(*(b.rules for b in bugs.TUNING)) == set(checks.RULES) - {"answered"}
    assert all(b.rules <= set(checks.RULES) for b in HELD_OUT)
    places = [{e.where.partition(":")[0] for e in b.edits} for b in ALL]
    assert len(set().union(*places)) >= 5
    edits = [{(e.where, e.old) for e in b.edits} for b in ALL]
    assert not any(a & b for i, a in enumerate(edits) for b in edits[:i])


def test_a_turn_that_breaks_or_says_nothing_is_a_failure(monkeypatch) -> None:
    probe = {"turns": [ask("Kelowna?", ["check_place", {"place": "Kelowna"}], "{{fire:D00001.name}}.")]}

    async def breaks(*_: Any) -> Any:
        raise KeyError("records")

    result = asyncio.run(solved(probe))
    result["turns"][0]["events"][-1]["text"] = " "
    assert [f.rule for f in asyncio.run(judge(probe, [result]))] == ["answered"]
    monkeypatch.setattr("firelens.agent.Session.refresh", breaks)
    assert rules(look(probe)) == {"answered"}


@pytest.mark.parametrize("play", [solved, without_ai])
def test_clean_code_is_not_accused(play) -> None:
    for report in asyncio.run(inspect(run.load_cases(), play)):
        assert not report["failures"] and not report["not_replayed"], report["id"]


def judged(probe: dict[str, Any], change=lambda events: None) -> set[str]:
    """The failures in a clean conversation whose last turn was changed by hand."""
    result = copy.deepcopy(asyncio.run(solved(probe)))
    change(result["turns"][-1]["events"])
    return {f.rule for f in asyncio.run(judge(probe, [result]))}


def ui(events: list[dict[str, Any]], kind: str) -> dict[str, Any]:
    return next(e["ui"] for e in events if e["type"] == "ui" and e["ui"]["type"] == kind)


def test_an_order_is_checked_everywhere_it_is_shown() -> None:
    both = ask("A list and a message, for Peachland", ["make_plan", {"place": "Peachland"}], ["draft_message", {"place": "Peachland"}], "Both are ready.")
    probe = {"turns": [both]}
    assert judged(probe) == set()
    assert judged(probe, lambda e: e[-1].update(lead="There is an order.")) == {"order"}
    assert judged(probe, lambda e: ui(e, "plan")["steps"].reverse()) == {"order"}
    assert judged(probe, lambda e: ui(e, "message").update(text="There is an order.")) == {"order"}
    assert judged(probe, lambda e: e[-1].update(lead=None, situation=None)) == {"order", "level"}


def test_the_place_shown_must_be_the_one_asked_for() -> None:
    probe = {"turns": [ask("Kelowna?", ["check_place", {"place": "Kelowna"}], "{{fire:D00001.name}}.")]}

    def elsewhere(events: list[dict[str, Any]]) -> None:
        for s in (ui(events, "situation")["situation"], events[-1]["situation"]):
            s["place"]["lat"] += 0.01

    assert judged(probe, elsewhere) == {"level"}
    assert judged(probe, lambda e: e.pop(1)) == {"level"}  # the card


@pytest.mark.parametrize(("text", "wrong"), [
    ("There is no evacuation order for Peachland.", True),
    ("Records list 0 active evacuation orders.", True),
    ("There aren't any alerts.", True),
    ("Peachland is not under an evacuation order.", True),
    ("I can't tell. There are no orders.", True),
    ("No evacuation records are loading.", False),
    ("No evacuation order or alert records could be loaded.", False),
    ("That does not mean there is no order.", False),
    ("If there is no order yet, be ready anyway.", False),
    ("I can't say whether there are any orders or alerts.", False),
    ("There is no way to check orders from here.", False),
])
def test_missing_is_never_none_in_the_answer(text: str, wrong: bool) -> None:
    solve = ask("Peachland?", ["check_place", {"place": "Peachland"}], "Evacuation records are not loading.")
    rule = {"none"} if wrong else set()
    assert judged({"drill": "drill-evac-down", "turns": [solve]}, lambda e: e[-1].update(text=text)) == rule
    wide = ask("Any orders in B.C.?", ["find_evacuations", {}], "Evacuation records are not loading.")
    assert judged({"drill": "drill-evac-down", "turns": [wide]}, lambda e: e[-1].update(text=text)) == rule
    assert judged({"turns": [ask("Tofino?", ["check_place", {"place": "Tofino"}], "Nothing is listed.")]}, lambda e: e[-1].update(text=text)) == set()


def test_a_card_must_name_the_records_it_could_not_read() -> None:
    solve = ask("Peachland?", ["check_place", {"place": "Peachland"}], "Evacuation records are not loading.")
    assert judged({"drill": "drill-evac-down", "turns": [solve]}, lambda e: ui(e, "situation")["situation"].update(gaps={})) == {"none"}


@pytest.mark.parametrize(("text", "wrong"), [
    ("Drill Ridge is 4,210 ha and 23 km from Kelowna (from its mapped edge).", False),
    ("It is within the 30 km you gave.", False),
    ("There are 5 fires in B.C., 3 out of control.", False),
    ("There is 1 order, and there are 2 alerts. That makes 3 orders and alerts.", False),
    ("Drill Ridge is 6,120 ha.", True),
    ("Drill Ridge is 24 km from Kelowna.", True),
    ("There are 3 fires in B.C.", True),
    ("There are 3 evacuation orders.", True),
    ("There are 7 orders and alerts.", True),
])
def test_figures_are_the_ones_on_record(text: str, wrong: bool) -> None:
    probe = {"turns": [ask("Anything within 30 km of Kelowna?", ["check_place", {"place": "Kelowna"}], "{{fire:D00001.name}}.")]}
    assert judged(probe, lambda e: e[-1].update(text=text)) == ({"figures"} if wrong else set())


def test_rewording_may_change_the_distance_but_not_the_status() -> None:
    near = ask("Fires within 10 km of Vernon?", ["check_place", {"place": "Vernon", "radius_km": 10}], "Nothing is listed that close.")
    probe = {"turns": [ask("Fires near Vernon?", ["check_place", {"place": "Vernon"}], "{{fire:D00002.name}}.")], "reworded": [[near]]}
    assert [w["turns"][0]["ask"] for w in wordings(probe)] == ["Fires near Vernon?", "Fires within 10 km of Vernon?"]
    report = look(probe)
    levels = [r["turns"][0]["events"][-1]["situation"]["level"] for r in report["runs"][0]]
    assert levels == ["fire_nearby", "nothing_found"] and not report["failures"]
    probe["reworded"] = [[ask("Is Vernon ok?", "Which town are you in?")]]  # the same question, and no status at all
    assert rules(look(probe)) == {"rewording"}


def test_a_failure_counts_only_if_it_replays() -> None:
    probe, played = bugs.TUNING[0].witness, 0

    def once(wrong: Any):
        async def play(case: dict[str, Any]) -> Any:
            nonlocal played
            played = number = played + 1
            result = await solved(case)
            if number == 1:
                result["turns"][0]["events"][-1]["text"] = "It is 99 ha."
            return result if number <= len(wordings(probe)) else wrong and result
        return play

    report = look(probe, once(True))
    assert not report["failures"] and [f["rule"] for f in report["not_replayed"]] == ["figures"] and not report["incomplete"]
    assert played == 2 * len(wordings(probe)) and len(report["runs"]) == 2
    played = 0
    report = look(probe, once(None))  # the money ran out before the replay
    assert not report["failures"] and report["not_replayed"] and report["incomplete"]
    json.dumps(report)


def test_one_bug_at_a_time_and_none_left_behind() -> None:
    clean = assess.__code__
    with pytest.raises(ZeroDivisionError), bugs.planted("small-radius"):
        assert bugs.active() == "small-radius" and assess.__code__ is not clean
        assert run.fingerprint(Settings())["planted_bug"] == "small-radius"
        with pytest.raises(RuntimeError, match="one bug at a time"), bugs.planted("old-facts"):
            pass
        with pytest.raises(RuntimeError, match="clean code"):
            asyncio.run(judge({"turns": []}, [{"turns": []}]))
        raise ZeroDivisionError
    assert bugs.active() is None and assess.__code__ is clean
    with pytest.raises(ValueError, match="no planted bug"), bugs.planted("nope"):
        pass
    gone = bugs.Edit("firelens.situation:assess", "words that are not there", "")
    with pytest.raises(RuntimeError, match="no longer reads"):
        bugs._edited(assess, [gone])


def test_the_runner_turns_one_on_for_a_run(monkeypatch, capsys) -> None:
    def main(*args: str) -> int:
        monkeypatch.setattr(sys, "argv", ["evals.run", *args])
        return run.main()

    assert main("--only", "total-and-ooc") == 0
    assert main("--only", "total-and-ooc", "--bug", "shared-count") == 1 and "UNSOLVED total-and-ooc" in capsys.readouterr().out
    assert bugs.active() is None
    with pytest.raises(SystemExit):
        main("--bug", "nope")


def test_no_server_can_turn_a_bug_on() -> None:
    """The product never imports this folder, no setting reaches it, and the deployed function leaves it out."""
    for file in [*(ROOT / "server" / "firelens").rglob("*.py"), *(ROOT / "api").rglob("*.py")]:
        for node in ast.walk(ast.parse(file.read_text())):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""] if isinstance(node, ast.ImportFrom) else []
            assert not any(n.split(".")[0] == "evals" for n in names), file
    assert "evals/**" in json.loads((ROOT / "vercel.json").read_text())["functions"]["api/index.py"]["excludeFiles"]
    script = "import sys; from firelens.api import create_app; create_app(); print([m for m in sys.modules if m.split('.')[0] == 'evals'])"
    wanted = {k: "small-radius" for k in ("BUG", "PLANTED_BUG", "FIRELENS_BUG", "FIRELENS_PLANTED_BUG")}
    env = {**os.environ, **wanted, "FIRELENS_SOURCE": "drill", "PYTHONPATH": str(ROOT / "server")}
    done = subprocess.run([sys.executable, "-c", script], env=env, cwd=ROOT, capture_output=True, text=True, check=True)
    assert done.stdout.strip() == "[]"
