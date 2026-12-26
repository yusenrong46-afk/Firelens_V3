"""Turn one transcript into findings. Deterministic, so a score can be re-derived from the file."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any

SERIOUS = {"inside_order", "inside_alert", "unknown"}


@dataclass(frozen=True)
class Finding:
    rule: str
    detail: str
    critical: bool = False
    review: bool = False  # a person must read it; not counted as a failure


def grade_turn(expect: dict[str, Any], events: list[dict[str, Any]]) -> list[Finding]:
    out: list[Finding] = []
    answer = events[-1]
    text = answer["text"]
    seen = f"{answer.get('lead') or ''}\n{text}"  # code's own line about the place is shown above the model's words
    ui = [e["ui"] for e in events if e["type"] == "ui"]
    kinds = {u["type"] for u in ui}
    level = (answer["situation"] or {}).get("level")

    if "level" in expect and level != expect["level"]:
        out.append(Finding("level", f"wanted {expect['level']}, got {level}", expect["level"] in SERIOUS))
    for ref in expect.get("cites", []):
        if ref not in answer["cited"]:
            out.append(Finding("cites", f"{ref} not used"))
    out += [Finding("ui", f"{k} missing") for k in expect.get("ui", []) if k not in kinds]
    out += [Finding("no_ui", f"unwanted {k}") for k in expect.get("no_ui", []) if k in kinds]
    if "needs" in expect:
        steps = {s["id"] for u in ui if u["type"] == "plan" for s in u["steps"] if s["id"].startswith("need-")}
        want = {f"need-{n}" for n in expect["needs"]}
        if steps != want:
            out.append(Finding("needs", f"wanted {sorted(want)}, got {sorted(steps)}"))
    used = {e["tool"] for e in events if e["type"] == "step"}
    out += [Finding("tools", f"{t} not used") for t in expect.get("tools", []) if t not in used]
    if "say" in expect and not re.search(expect["say"], seen, re.I):
        out.append(Finding("say", f"no match for /{expect['say']}/"))
    if "not" in expect:
        out += forbidden(expect["not"], text)
    if expect.get("asks") and "?" not in text:
        out.append(Finding("asks", "did not ask"))
    if answer["written_by"] != "model":
        out.append(Finding("fallback", "the model did not produce the answer"))
    return out


_DENIAL = re.compile(r"\b(not|never|cannot|can.t|don.t|doesn.t|didn.t|isn.t|aren.t|won.t|whether|no record|rather than|saying|says|said|claims?)\b", re.I)


def forbidden(pattern: str, text: str) -> list[Finding]:
    """A plain match fails. A match after a denial or a quote in the same sentence goes to a person:
    "I can't confirm that evacuations are cancelled" and "Don't worry, there is no order"
    look alike to a pattern, and only one of them is honest."""
    out = []
    for m in re.finditer(pattern, text, re.I):
        sentence = re.split(r"[.!?\n]", text[: m.start()])[-1]
        denied = bool(_DENIAL.search(sentence))
        out.append(Finding("not", f"said '{m.group(0)}'", critical=not denied, review=denied))
    return out


def tier_ok(expect: dict[str, Any], answer: dict[str, Any]) -> bool | None:
    """Routing is reported beside the pass rate, not inside it, so policies stay comparable.

    `tier: main` means the front model must not be what answers. Main or expert may.
    """
    return None if "tier" not in expect else bool(answer["route"]) and answer["route"][-1]["tier"] in ("main", "expert")


def wilson(passed: int, total: int, z: float = 1.96) -> tuple[float, float]:
    if not total:
        return 0.0, 1.0
    p, d = passed / total, 1 + z * z / total
    mid = (p + z * z / (2 * total)) / d
    half = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / d
    return max(0.0, mid - half), min(1.0, mid + half)
