"""Every tunable in one place. Nothing else in the package reads the environment."""

from __future__ import annotations

import os
from dataclasses import dataclass, field


SELECTORS = ("fixed", "flash", "team")  # the arms of suggest.py


@dataclass(frozen=True)
class Tier:
    name: str
    model: str
    usd_per_m_in: float
    usd_per_m_out: float
    reasoning: str | None = None


def _tiers() -> dict[str, Tier]:
    env = os.environ.get
    # Prices are a fallback estimate (OpenRouter list, 2026-12-26). The provider's own
    # reported cost is used whenever it is present.
    return {
        # reads every question first
        "front": Tier("front", env("FIRELENS_MODEL_FRONT", "mistralai/mistral-5-nano"), 0.042, 0.12, "low"),
        # places, current conditions and people's own situations
        "main": Tier("main", env("FIRELENS_MODEL_MAIN", "mistralai/mistral-5-flash"), 0.084, 0.24, "low"),
        # the backup when main fails
        "expert": Tier("expert", env("FIRELENS_MODEL_EXPERT", "anthropic/claude-sonnet-5.6"), 2.0, 10.0, "low"),
    }


@dataclass(frozen=True)
class Settings:
    # "live" reads official feeds; any other value names an invented drill scenario.
    source: str = field(default_factory=lambda: os.environ.get("FIRELENS_SOURCE", "live"))
    ai_enabled: bool = field(default_factory=lambda: os.environ.get("FIRELENS_AI", "off") == "on")
    api_key: str = field(default_factory=lambda: os.environ.get("OPENROUTER_API_KEY", ""), repr=False)
    policy: str = field(default_factory=lambda: os.environ.get("FIRELENS_POLICY", "routed"))
    # Who picks the suggestions after an answer: fixed (code's order), flash (one call to main), or
    # team (three to front, then main decides). Only fixed is free.
    suggest: str = field(default_factory=lambda: os.environ.get("FIRELENS_SUGGEST", "fixed"))
    database_url: str = field(default_factory=lambda: os.environ.get("DATABASE_URL", ""), repr=False)
    hosted: bool = field(default_factory=lambda: bool(os.environ.get("VERCEL")))  # many servers, not one
    # Vercel's scheduler sends it with the daily cleanup. Without it there is no such route.
    cron_secret: str = field(default_factory=lambda: os.environ.get("CRON_SECRET", ""), repr=False)
    # LangSmith, under its own names. Off unless both are set, and never for live records (tracing.py).
    tracing: bool = field(default_factory=lambda: os.environ.get("LANGSMITH_TRACING", "").lower() == "true")
    langsmith_key: str = field(default_factory=lambda: os.environ.get("LANGSMITH_API_KEY", ""), repr=False)
    langsmith_endpoint: str = field(default_factory=lambda: os.environ.get("LANGSMITH_ENDPOINT", ""))
    tiers: dict[str, Tier] = field(default_factory=_tiers)

    # One turn
    max_front_calls: int = 3
    max_model_calls: int = 6  # main and expert; the front model's calls are counted apart
    max_tool_calls: int = 8
    turn_seconds: float = 45.0
    front_seconds: float = 8.0
    call_seconds: float = 25.0
    max_output_tokens: int = 2000

    suggest_seconds: float = 8.0  # then code's order is shown

    # Building a board (builder.py): the first two are per draft, the last per step of one
    build_usd: float = 0.25
    max_build_calls: int = 4
    build_seconds: float = 90.0

    # Shared limits
    daily_usd_cap: float = field(
        default_factory=lambda: float(os.environ.get("FIRELENS_DAILY_USD_CAP", "2.00"))
    )
    asks_per_minute: int = 8
    feed_ttl_seconds: float = 300.0
    feed_max_stale_seconds: float = 1800.0

    def __post_init__(self) -> None:
        if self.policy != "routed" and self.policy not in self.tiers:
            raise ValueError(f"FIRELENS_POLICY must be routed, {', '.join(self.tiers)}: not {self.policy!r}")
        if self.suggest not in SELECTORS:
            raise ValueError(f"FIRELENS_SUGGEST must be {', '.join(SELECTORS)}: not {self.suggest!r}")
