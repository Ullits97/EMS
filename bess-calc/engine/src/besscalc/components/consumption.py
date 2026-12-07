"""Household consumption composed from bundled normalized component profiles.

The reference data (ingestion/build_consumption.py) holds one normalized
shape per load component: base household, EV charging (evening-on-arrival or
smart night), and a temperature-driven heat pump. Here the user's stated
annual kWh is split between the components the chosen profile includes, and
the combined series sums exactly to that annual kWh:

    ev_kwh   = ev_km_per_year x ev_kwh_per_km           (profiles with EV)
    hp_kwh   = hp_nominal_kwh                           (profiles with HP)
    base_kwh = annual_kwh - ev_kwh - hp_kwh

If EV + HP would leave less than `min_base_share` of the annual kWh for the
household itself, EV and HP are scaled down proportionally (flagged in the
assumptions). Constants live in config/defaults.yaml under `consumption`.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from ..data import load_consumption_profile, load_defaults
from ..meter_data import meter_series_to_steps  # meter-data hook
from ..models import ConsumptionSpec


@dataclass(frozen=True)
class LoadSplit:
    """Annual kWh per load component; sums to the stated annual kWh."""

    base_kwh: float
    ev_kwh: float
    hp_kwh: float
    ev_km_per_year: float
    scaled_down: bool  # EV/HP reduced to keep a minimum household share


def _cfg() -> dict:
    return load_defaults().get("consumption", {})


def has_ev(spec: ConsumptionSpec) -> bool:
    return "ev" in spec.profile.split("_")


def has_hp(spec: ConsumptionSpec) -> bool:
    return "hp" in spec.profile.split("_")


def load_split(spec: ConsumptionSpec) -> LoadSplit:
    cfg = _cfg()
    annual = spec.annual_kwh
    ev = spec.ev_km_per_year * float(cfg.get("ev_kwh_per_km", 0.18)) if has_ev(spec) else 0.0
    hp = float(cfg.get("hp_nominal_kwh", 4500.0)) if has_hp(spec) else 0.0
    max_extra = annual * (1.0 - float(cfg.get("min_base_share", 0.30)))
    scaled = False
    if ev + hp > max_extra:
        factor = max_extra / (ev + hp)
        ev, hp = ev * factor, hp * factor
        scaled = True
    km = ev / float(cfg.get("ev_kwh_per_km", 0.18)) if has_ev(spec) else 0.0
    return LoadSplit(
        base_kwh=annual - ev - hp, ev_kwh=ev, hp_kwh=hp, ev_km_per_year=km, scaled_down=scaled
    )


def _component(name: str, n_steps: int) -> np.ndarray:
    profile = load_consumption_profile(name)
    if len(profile) != n_steps:
        raise ValueError(
            f"Consumption profile length {len(profile)} does not match reference index {n_steps}"
        )
    arr = profile.to_numpy(dtype=float)
    return arr / arr.sum()


def consumption_series(spec: ConsumptionSpec, n_steps: int) -> np.ndarray:
    """Per-step household load [kWh], scaled so the year sums to annual_kwh."""
    if spec.consumption_series is not None:  # meter-data hook: own meter data
        return meter_series_to_steps(spec.consumption_series, n_steps)
    split = load_split(spec)
    load = split.base_kwh * _component("base", n_steps)
    if split.ev_kwh > 0.0:
        load = load + split.ev_kwh * _component(f"ev_{spec.ev_charging}", n_steps)
    if split.hp_kwh > 0.0:
        load = load + split.hp_kwh * _component("hp", n_steps)
    return load * (spec.annual_kwh / load.sum())


def evening_peak_kw(load_kwh: np.ndarray, index: pd.DatetimeIndex, step_hours: float) -> float:
    """Typical high evening peak [kW] of a per-step load series.

    Highest hourly-average power within the configured local evening hours on
    each day, then the configured quantile across days (default: 90th
    percentile over 17-22) — "a cold/busy weekday evening", not the single
    worst 15 minutes of the year.
    """
    cfg = _cfg()
    start, end = cfg.get("evening_peak_hours", [17, 22])
    q = float(cfg.get("evening_peak_quantile", 0.90))
    power = pd.Series(np.asarray(load_kwh, dtype=float) / step_hours, index=index)
    hour = index.hour
    evening = power[(hour >= start) & (hour < end)]
    if evening.empty:
        return 0.0
    hourly = evening.groupby([evening.index.date, evening.index.hour]).mean()
    daily_max = hourly.groupby(level=0).max()
    return float(daily_max.quantile(q))
