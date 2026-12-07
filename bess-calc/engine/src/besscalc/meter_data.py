"""Optional household meter data (e.g. an Eloverblik download) replacing the
synthetic consumption profile.

The widget parses the homeowner's CSV in the browser and sends only a compact
series already aligned to the reference year's local-time slots (same order
and DST structure as the reference index: 8760 hourly or 35040 15-min values
for the 2025 reference year). This module validates that series, expands it
to the engine's 15-min resolution and contributes the assumption lines (texts.py, Danish and English).

Deliberately free of imports from `models` so the pydantic validator hook in
`ConsumptionSpec` can call into it without an import cycle.

Eloverblik data is the grid IMPORT measured by the meter. For a household that
already had PV during the measured period it is therefore net of the PV
self-consumption; the engine then adds PV production on top, which
double-counts self-consumption and tends to understate it (see the caveat in
`meter_data_assumptions`). Documented in README "Optional: meter data upload".
"""

from __future__ import annotations

import hashlib
import math
from collections.abc import Sequence

import numpy as np

from .texts import DEFAULT_LANGUAGE, format_number, text

HOURLY_STEPS = 8760
QUARTER_STEPS = 35040
ALLOWED_LENGTHS = (HOURLY_STEPS, QUARTER_STEPS)

# Plausibility limit on average power within a slot [kW]. A large Danish
# house with a 3x35 A main fuse peaks around 24 kW; 50 kW leaves ample head
# room while rejecting unit mistakes (Wh sent as kWh, etc.).
MAX_PLAUSIBLE_KW = 50.0
MAX_ANNUAL_KWH = 100_000.0  # same ceiling as the widget's manual input


def validate_consumption_series(values: Sequence[float]) -> list[float]:
    """Validate a meter series; returns it unchanged or raises ValueError."""
    n = len(values)
    if n not in ALLOWED_LENGTHS:
        raise ValueError(
            f"consumption_series must have {HOURLY_STEPS} hourly or {QUARTER_STEPS} "
            f"15-minute values, got {n}"
        )
    step_hours = 1.0 if n == HOURLY_STEPS else 0.25
    max_kwh = MAX_PLAUSIBLE_KW * step_hours
    total = 0.0
    for i, v in enumerate(values):
        if not math.isfinite(v):
            raise ValueError(f"consumption_series[{i}] is not a finite number")
        if v < 0:
            raise ValueError(f"consumption_series[{i}] is negative ({v})")
        if v > max_kwh:
            raise ValueError(
                f"consumption_series[{i}] = {v} kWh exceeds the plausible maximum of "
                f"{max_kwh:g} kWh per slot ({MAX_PLAUSIBLE_KW:g} kW)"
            )
        total += v
    if total <= 0:
        raise ValueError("consumption_series sums to zero")
    if total > MAX_ANNUAL_KWH:
        raise ValueError(
            f"consumption_series sums to {total:.0f} kWh, above the {MAX_ANNUAL_KWH:.0f} kWh limit"
        )
    return list(values)


def series_annual_kwh(values: Sequence[float]) -> float:
    return float(math.fsum(values))


def meter_series_to_steps(values: Sequence[float], n_steps: int) -> np.ndarray:
    """Expand a validated series to the engine's per-step load [kWh].

    Hourly values are split evenly over their four 15-min slots.
    """
    arr = np.asarray(values, dtype=float)
    if len(arr) == n_steps:
        return arr.copy()
    if len(arr) * 4 == n_steps:
        return np.repeat(arr / 4.0, 4)
    raise ValueError(
        f"consumption_series length {len(arr)} does not fit the reference year "
        f"({n_steps} 15-min steps); expected {n_steps} or {n_steps // 4} values"
    )


def series_digest(values: Sequence[float]) -> str:
    """Content hash of a series (float64 bytes); part of the engine's
    household-load cache keys so distinct uploads never share a cache entry."""
    arr = np.ascontiguousarray(np.asarray(values, dtype=np.float64))
    return hashlib.sha256(arr.tobytes()).hexdigest()


def meter_consumption_line(request, language: str = DEFAULT_LANGUAGE) -> str:
    """Assumption line replacing the synthetic-profile line (economics hook)."""
    series = request.consumption.consumption_series
    resolution = text(
        language, "md_res_hourly" if len(series) == HOURLY_STEPS else "md_res_quarter"
    )
    return text(
        language,
        "md_own",
        annual_kwh=format_number(language, request.consumption.annual_kwh),
        resolution=resolution,
    )


def meter_data_assumptions(
    request, assumptions: list[str], language: str = DEFAULT_LANGUAGE
) -> list[str]:
    """Add the PV caveat for own meter data combined with PV.

    Returns `assumptions` untouched when no series was supplied (the profile
    line itself is swapped in economics.consumption_assumption).
    """
    if request.consumption.consumption_series is None or request.pv is None:
        return assumptions
    return [*assumptions, text(language, "md_pv_caveat")]
