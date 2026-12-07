"""PV production from bundled normalized profiles."""

from __future__ import annotations

import numpy as np

from ..data import STEP_HOURS, load_pv_profile
from ..models import PVSpec


def pv_generation(spec: PVSpec | None, n_steps: int) -> np.ndarray:
    """Per-step PV production [kWh]. Zeros when no PV is configured."""
    if spec is None:
        return np.zeros(n_steps)
    profile = load_pv_profile(spec.orientation)
    if len(profile) != n_steps:
        raise ValueError(
            f"PV profile length {len(profile)} does not match reference index {n_steps}"
        )
    out = profile.to_numpy(dtype=float) * spec.kwp
    if spec.yield_factor is not None:  # advanced-mode hook: tilt/yield correction
        out = out * spec.yield_factor
    if spec.inverter_limit_kw is not None:  # advanced-mode hook: inverter clipping
        out = np.minimum(out, spec.inverter_limit_kw * STEP_HOURS)
    return out
