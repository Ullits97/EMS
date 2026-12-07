"""Security hardening helpers (see docs/security-review.md).

Kept out of api/main.py so the hot file only carries small hook lines.
"""

from __future__ import annotations

import base64
import hashlib
import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Iterable

_INLINE_SCRIPT_RE = re.compile(r"<script>(.*?)</script>", re.S)


@lru_cache(maxsize=8)
def _inline_script_hashes(path: str, mtime_ns: int) -> tuple[str, ...]:
    text = Path(path).read_text(encoding="utf-8")
    return tuple(
        "'sha256-" + base64.b64encode(hashlib.sha256(body.encode("utf-8")).digest()).decode() + "'"
        for body in _INLINE_SCRIPT_RE.findall(text)
    )


def static_page_csp(path: Path) -> str:
    """Strict Content-Security-Policy for a self-contained static page
    (admin inbox): only its own inline scripts (by hash) may run, it may only
    talk to this origin, and it can't be framed or have its forms/base
    redirected. Inline styles stay allowed (the page uses a style attribute)."""
    hashes = _inline_script_hashes(str(path), path.stat().st_mtime_ns)
    return "; ".join(
        (
            "default-src 'none'",
            "script-src " + (" ".join(hashes) or "'none'"),
            "style-src 'unsafe-inline'",
            "img-src 'self' data:",
            "connect-src 'self'",
            "base-uri 'none'",
            "form-action 'none'",
            "frame-ancestors 'none'",
        )
    )


# --- optional cap on concurrent simulations ----------------------------------

_SIM_PATH_RE = re.compile(
    r"^/api/v1/(simulate|simulate/batch|sensitivity|tenants/[^/]+/leads)$"
)


def max_concurrent_sims() -> int:
    raw = os.environ.get("BESSCALC_MAX_CONCURRENT_SIMS", "").strip()
    try:
        return max(0, int(raw)) if raw else 0
    except ValueError as exc:
        raise ValueError(f"BESSCALC_MAX_CONCURRENT_SIMS must be an integer, got {raw!r}") from exc


class SimulationConcurrencyLimit:
    """Opt-in (BESSCALC_MAX_CONCURRENT_SIMS=N, default 0 = off): at most N
    simulation requests run at once per process; further ones get an
    immediate 503 + Retry-After instead of queueing on the shared worker
    thread pool, where they would starve /health and every other endpoint.
    Recommended N: the number of CPU cores per worker process."""

    def __init__(self, app, limit: int | None = None) -> None:
        self.app = app
        self.limit = max_concurrent_sims() if limit is None else limit
        self.active = 0

    async def __call__(self, scope, receive, send) -> None:
        if (
            self.limit <= 0
            or scope["type"] != "http"
            or scope.get("method") != "POST"
            or not _SIM_PATH_RE.match(scope.get("path", ""))
        ):
            await self.app(scope, receive, send)
            return
        if self.active >= self.limit:
            from starlette.responses import JSONResponse

            message = "Beregneren er travl lige nu. Prøv igen om et øjeblik."
            response = JSONResponse(
                {"error": {"code": "busy", "message": message}, "detail": message},
                status_code=503,
                headers={"Retry-After": "2"},
            )
            await response(scope, receive, send)
            return
        self.active += 1  # single event loop: no lock needed
        try:
            await self.app(scope, receive, send)
        finally:
            self.active -= 1


# --- weighted rate-limit cost for expensive simulation extras ----------------

# Extra "simulate" rate-limit units per request, on top of the 1 unit every
# simulation already costs. Roughly the measured extra CPU time relative to
# a plain simulation, so a client can't multiply its CPU share by switching
# every opt-in on (the per-tenant catalog flags are UI hints, not enforced).
EXTRA_COST = {
    "sensitivity": 2,  # ~3x a plain run
    "optimal": 3,  # LP dispatch over the year, ~4x
    "flex_alternatives": 2,  # ~3x
    "grid_services": 1,
    "capacity_tariff": 1,
}


def weighting_enabled() -> bool:
    """On unless BESSCALC_RATE_WEIGHTED=0 (escape hatch)."""
    return os.environ.get("BESSCALC_RATE_WEIGHTED", "1").strip().lower() not in {"0", "false", "no", "off"}


def extra_cost(request, sensitivity: bool = False, optimal: bool = False) -> int:
    cost = 0
    if sensitivity:
        cost += EXTRA_COST["sensitivity"]
    if optimal:
        cost += EXTRA_COST["optimal"]
    if getattr(request, "include_flex_alternatives", False):
        cost += EXTRA_COST["flex_alternatives"]
    if getattr(request, "grid_services", None) is not None:
        cost += EXTRA_COST["grid_services"]
    if getattr(request, "capacity_tariff", None) is not None:
        cost += EXTRA_COST["capacity_tariff"]
    return cost


def charge_simulation_extras(
    http, requests: Iterable, sensitivity: bool = False, optimal: bool = False
) -> None:
    """Charge the extra units for expensive opt-ins to the caller's
    "simulate" bucket; 429 (same shape as the base limiter) when exhausted."""
    if not weighting_enabled():
        return
    units = sum(extra_cost(r, sensitivity, optimal) for r in requests)
    if units <= 0:
        return
    from .main import ApiError, client_ip  # local: main imports this module
    from .ratelimit import retry_after_header

    state = http.app.state
    retry = state.limiter.hit(
        "simulate", client_ip(http, state.settings), state.settings.simulate_rate, cost=units
    )
    if retry is not None:
        raise ApiError(
            429,
            "For mange forespørgsler. Vent venligst lidt og prøv igen.",
            headers={"Retry-After": retry_after_header(retry)},
        )
