"""Runtime settings for the API, read from environment variables.

Every value has a default that keeps the local demo working
(`uvicorn api.main:app` with no env set). Production deployments should set
BESSCALC_DEMO_MODE=0 and an explicit BESSCALC_CORS_ORIGINS.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer, got {raw!r}") from exc


def _env_list(name: str) -> list[str] | None:
    raw = os.environ.get(name)
    if raw is None:
        return None
    return [item.strip().rstrip("/") for item in raw.split(",") if item.strip()]


@dataclass(frozen=True)
class RateLimit:
    """At most `limit` units per `window_s` seconds per client IP."""

    limit: int
    window_s: int


@dataclass(frozen=True)
class Settings:
    demo_mode: bool = True
    cors_origins: list[str] | None = None
    max_body_bytes: int = 256 * 1024
    simulate_rate: RateLimit = field(default_factory=lambda: RateLimit(120, 60))
    leads_rate: RateLimit = field(default_factory=lambda: RateLimit(5, 600))
    trust_proxy_headers: bool = False
    sim_cache_size: int = 512
    batch_max_items: int = 32

    @classmethod
    def from_env(cls) -> Settings:
        return cls(
            demo_mode=_env_bool("BESSCALC_DEMO_MODE", True),
            cors_origins=_env_list("BESSCALC_CORS_ORIGINS"),
            max_body_bytes=_env_int("BESSCALC_MAX_BODY_BYTES", 256 * 1024),
            simulate_rate=RateLimit(
                _env_int("BESSCALC_RATE_SIMULATE", 120),
                _env_int("BESSCALC_RATE_SIMULATE_WINDOW_S", 60),
            ),
            leads_rate=RateLimit(
                _env_int("BESSCALC_RATE_LEADS", 5),
                _env_int("BESSCALC_RATE_LEADS_WINDOW_S", 600),
            ),
            trust_proxy_headers=_env_bool("BESSCALC_TRUST_PROXY_HEADERS", False),
            sim_cache_size=_env_int("BESSCALC_SIM_CACHE_SIZE", 512),
            batch_max_items=_env_int("BESSCALC_BATCH_MAX_ITEMS", 32),
        )
