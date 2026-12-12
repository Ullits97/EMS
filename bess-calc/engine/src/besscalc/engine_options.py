"""Optional engine knobs that the public request models do not express.

Used by the installer ("Avanceret") mode: `advanced.resolve` turns the
overrides into a normal `SimulationRequest` plus an `EngineOptions`, and both
go through the regular engine (`economics.run_simulation` ->
`simulate.simulate_lifetime`). There is no separate lifetime loop.

`EngineOptions` is internal on purpose: the public `/simulate` schema stays
unchanged, so these knobs are only reachable through the token-gated
`advanced` block. Every field defaults to the regular behaviour, and a
neutral instance is treated exactly like no options at all, so results are
then bit-identical to the plain calculation.

This module must not import `.models` (models imports `advanced`, which
imports this lazily); it depends only on `data`.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .data import STEP_HOURS, load_consumption_profile

# Block sizes used by ingestion/build_consumption.py to combine the
# normalized base/EV/HP shapes into the bundled profiles. Used here to
# recover the individual EV/HP shapes; if the profiles are rebuilt with
# other constants, update these (negative residue is clipped either way).
_BASE_BLOCK_KWH = 4000.0
_EV_BLOCK_KWH = 3500.0
_HP_BLOCK_KWH = 4500.0

# Cycle life is defined as full equivalent cycles to 80 % state of health
# (degradation.EOL_SOH; kept here for callers of the old advanced option).
CYCLE_LIFE_FADE = 0.20


@dataclass(frozen=True)
class EVCharging:
    """Explicit EV charging component of a composed load."""

    annual_kwh: float
    charger_kw: float
    start_hour: int
    end_hour: int


@dataclass(frozen=True)
class ComposedLoad:
    """Household base profile + optional EV block + optional heat pump."""

    household_kwh: float
    ev: EVCharging | None = None
    heat_pump_kwh: float | None = None


@dataclass(frozen=True)
class EngineOptions:
    """Physics/price knobs on top of a regular request (all neutral by default)."""

    # Battery: explicit SoC window (fractions of nominal capacity) and
    # separate charge/discharge power caps [kW].
    soc_window: tuple[float, float] | None = None
    charge_power_kw: float | None = None
    discharge_power_kw: float | None = None
    # Rated cycle life override (informational: cycle aging is always on and
    # uses the effective BatterySpec.cycle_life, which advanced mode sets),
    # and an end-of-life SoH below which the battery stops contributing.
    cycle_life: int | None = None
    end_of_life: float | None = None
    # PV: yield correction (tilt) and inverter clipping [kW AC].
    pv_yield_factor: float = 1.0
    inverter_limit_kw: float | None = None
    # Grid: surplus export paid or not, DSO band-rate overrides
    # (("winter_peak", 1.2), ...; hours stay those of the DSO).
    export_allowed: bool = True
    tariff_rates: tuple[tuple[str, float], ...] = ()
    # Load composed from explicit components instead of a bundled profile.
    composed_load: ComposedLoad | None = None
    # Yearly spot / DSO+Energinet tariff escalation (fraction per year).
    spot_escalation: float = 0.0
    tariff_escalation: float = 0.0
    # wear-cost hook: fixed dispatch wear cost [DKK per delivered kWh] instead
    # of the value-based fixed point (wear.py).
    wear_cost_dkk_kwh: float | None = None

    def is_neutral(self) -> bool:
        return self == NO_OPTIONS

    @property
    def escalating(self) -> bool:
        return self.spot_escalation != 0.0 or self.tariff_escalation != 0.0

    def pv_extra(self) -> tuple:
        """Extra PV cache-key elements (empty when PV is unmodified)."""
        if self.pv_yield_factor == 1.0 and self.inverter_limit_kw is None:
            return ()
        return (self.pv_yield_factor, self.inverter_limit_kw)

    def price_extra(self, year_offset: int = 0) -> tuple:
        """Extra price cache-key element (empty for regular prices): export
        flag, DSO overrides and the escalation factors of a lifetime year."""
        fs = (1.0 + self.spot_escalation) ** year_offset
        ft = (1.0 + self.tariff_escalation) ** year_offset
        if self.export_allowed and not self.tariff_rates and fs == 1.0 and ft == 1.0:
            return ()
        return ((self.export_allowed, self.tariff_rates, fs, ft),)


NO_OPTIONS = EngineOptions()


def apply_pv_options(pv: np.ndarray, yield_factor: float, inverter_limit_kw: float | None):
    """PV [kWh/step] after yield correction and inverter clipping."""
    if yield_factor != 1.0:
        pv = pv * yield_factor
    if inverter_limit_kw is not None:
        pv = np.minimum(pv, inverter_limit_kw * STEP_HOURS)
    return pv


def _component_shape(column: str, block_kwh: float) -> np.ndarray:
    """Recover a normalized EV/HP shape from a combined bundled profile."""
    base = load_consumption_profile("base").to_numpy(dtype=float)
    combined = load_consumption_profile(column).to_numpy(dtype=float)
    shape = np.clip(combined * (_BASE_BLOCK_KWH + block_kwh) - base * _BASE_BLOCK_KWH, 0.0, None)
    total = shape.sum()
    return shape / total if total > 0 else shape


def ev_series(ev: EVCharging, index: pd.DatetimeIndex) -> tuple[np.ndarray, bool]:
    """EV charging load [kWh/step] and whether the window was too short.

    Charging *days* follow the bundled EV profile (~4 nights/week). Each
    session delivers annual/sessions kWh at the charger power starting at the
    window start; if the window is too short the energy is spread evenly over
    the whole window (energy is conserved, the power cap is then exceeded).
    The year total is rescaled to the annual EV energy exactly.
    """
    n = len(index)
    out = np.zeros(n)
    if ev.annual_kwh <= 0:
        return out, False
    ev_shape = _component_shape("base_ev", _EV_BLOCK_KWH)
    dates = index.normalize()
    session_days = pd.DatetimeIndex(np.unique(dates[ev_shape > ev_shape.max() * 1e-3]))
    if len(session_days) == 0:
        session_days = pd.DatetimeIndex(np.unique(dates))
    per_session = ev.annual_kwh / len(session_days)
    step_cap = ev.charger_kw * STEP_HOURS
    too_short = False
    for day in session_days:
        start_ts = day + pd.Timedelta(hours=ev.start_hour)
        end_ts = day + pd.Timedelta(
            hours=ev.end_hour + (24 if ev.end_hour <= ev.start_hour else 0)
        )
        lo = int(index.searchsorted(start_ts))
        hi = int(min(index.searchsorted(end_ts), n))
        slots = hi - lo
        if slots <= 0:
            continue
        if slots * step_cap >= per_session:
            full = int(per_session // step_cap)
            out[lo : lo + full] += step_cap
            rest = per_session - full * step_cap
            if rest > 0 and lo + full < hi:
                out[lo + full] += rest
        else:
            too_short = True
            out[lo:hi] += per_session / slots
    total = out.sum()
    if total > 0:
        out *= ev.annual_kwh / total
    return out, too_short


def composed_load_series(composed: ComposedLoad, n_steps: int) -> np.ndarray:
    """Load [kWh/step] = household base + EV block + heat pump."""
    profile = load_consumption_profile("base")
    if len(profile) != n_steps:
        raise ValueError(
            f"Consumption profile length {len(profile)} does not match reference index {n_steps}"
        )
    base = profile.to_numpy(dtype=float)
    load = base * (composed.household_kwh / base.sum())
    if composed.ev is not None:
        load = load + ev_series(composed.ev, profile.index)[0]
    if composed.heat_pump_kwh:
        load = load + _component_shape("base_hp", _HP_BLOCK_KWH) * composed.heat_pump_kwh
    return load
