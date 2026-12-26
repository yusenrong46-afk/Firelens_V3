"""Every tunable in one place. Nothing else in the package reads the environment."""

from __future__ import annotations

import os
from dataclasses import dataclass, field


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
        "triage": Tier("triage", env("FIRELENS_MODEL_TRIAGE", "mistralai/mistral-5-nano"), 0.042, 0.12, "low"),
        "fast": Tier("fast", env("FIRELENS_MODEL_FAST", "mistralai/mistral-5-flash"), 0.084, 0.24, "low"),
        "careful": Tier(
            "careful", env("FIRELENS_MODEL_CAREFUL", "anthropic/claude-sonnet-5.6"), 2.0, 10.0, "low"
        ),
    }


@dataclass(frozen=True)
class Settings:
    # "live" reads official feeds; any other value names an invented drill scenario.
    source: str = field(default_factory=lambda: os.environ.get("FIRELENS_SOURCE", "live"))
    ai_enabled: bool = field(default_factory=lambda: os.environ.get("FIRELENS_AI", "off") == "on")
    api_key: str = field(default_factory=lambda: os.environ.get("OPENROUTER_API_KEY", ""), repr=False)
    policy: str = field(default_factory=lambda: os.environ.get("FIRELENS_POLICY", "routed"))
    database_url: str = field(default_factory=lambda: os.environ.get("DATABASE_URL", ""), repr=False)
    tiers: dict[str, Tier] = field(default_factory=_tiers)

    # One turn
    max_model_calls: int = 6
    max_tool_calls: int = 8
    turn_seconds: float = 45.0
    call_seconds: float = 25.0
    max_output_tokens: int = 2000

    # Shared limits
    daily_usd_cap: float = field(
        default_factory=lambda: float(os.environ.get("FIRELENS_DAILY_USD_CAP", "2.00"))
    )
    asks_per_minute: int = 8
    feed_ttl_seconds: float = 300.0
    feed_max_stale_seconds: float = 1800.0
