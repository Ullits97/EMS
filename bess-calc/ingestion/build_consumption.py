"""Build synthetic, physically motivated household load *component* shapes
(SPEC §6.3). Deterministic (seeded). Runs fully offline.

Usage:
    python ingestion/build_consumption.py [--year 2025]

Produces data/reference/consumption_profiles.parquet with one column per
load component, each normalized to sum = 1 over the year:

    share_base        household appliances/lighting (morning/evening peaks,
                      weekday/weekend, seasonal lighting factor)
    share_ev_evening  EV charging on arrival home ("evening", ~17-22 on weekdays)
    share_ev_night    EV smart night charging (sessions shifted to ~00-06)
    share_hp          air-to-water heat pump electricity: space heating driven
                      by heating degree hours of a synthetic Danish outdoor
                      temperature series, divided by a temperature-dependent
                      COP, plus a domestic hot water (DHW) share
plus the informational column

    outdoor_temp_c    the synthetic outdoor temperature series [degC]

The engine (besscalc.components.consumption) combines the components into a
household load at runtime and scales the result so the year sums exactly to
the user's stated annual kWh. The kWh split between components is an engine
concern (EV kWh from km/year x kWh/km, a nominal heat pump consumption, the
rest is base load) and is reported in the assumptions.

All shapes are SYNTHETIC — documented, plausible approximations, not measured
data. TODO(product): replace with empirical category profiles in Phase 2.

Model notes
-----------
Outdoor temperature: day-of-year interpolation of approximate Danish monthly
normals (DMI 1991-2020, national average, rounded) + a diurnal swing (larger
in summer) + an AR(1) day-to-day weather anomaly (sigma ~3.5 degC winter, ~2 degC summer, lag-1
correlation 0.8), so cold spells last several days.

Heat pump: space-heating heat demand ~ heating degree hours, base 17 degC
(Danish graddage convention), computed on a 12-h exponentially smoothed
temperature (building thermal inertia). Electricity = heat / COP(T) with
COP(T) = clip(3.0 + 0.1 * (T - 2), 1.8, 5.0) — roughly 3 at +2 degC and ~2 at
-8 degC, typical of air-to-water units at ~35-45 degC flow temperature.
Night setback 22-05 (x0.85) with a morning recovery 05-08 (x1.15).
Domestic hot water is 20% of annual heat, delivered at a fixed COP 2.5 with
reheat peaks after morning and evening draws, roughly flat across the year.

EV: ~15,000 km/yr nominal driving split into daily distances (weekday commute
heavier than weekend), accumulated in the car's battery and charged at 11 kW
(three-phase home charger) in sessions:
  * evening: plug in on arrival — weekdays ~N(17.5h, 0.75h), weekends
    ~N(16.5h, 2h); plugged in on ~75% of weekdays / ~45% of weekend days.
  * night: the same plug-in decisions, but the charger starts in the cheap
    night window (start uniformly 00:00-03:00 next morning, done by ~06).
Absolute energy is irrelevant here (each shape is normalized); the engine
sets annual EV kWh from km/year.
"""

from __future__ import annotations

import argparse

import numpy as np
import pandas as pd

from common import DEFAULT_REFERENCE_YEAR, reference_index, update_meta, write_reference

SEED = 20260101
STEP_H = 0.25

# Approximate Danish monthly mean temperatures [degC] (DMI 1991-2020, rounded).
DK_MONTHLY_MEAN_C = [1.5, 1.4, 3.4, 7.3, 11.4, 14.6, 17.1, 17.0, 13.8, 9.7, 5.7, 2.7]
HEATING_BASE_C = 17.0
DHW_SHARE_OF_HEAT = 0.20
DHW_COP = 2.5

EV_NOMINAL_KM = 15000.0
EV_KWH_PER_KM = 0.18
EV_CHARGER_KW = 11.0
EV_CAR_BATTERY_KWH = 60.0


def base_shape(idx: pd.DatetimeIndex, rng: np.random.Generator) -> np.ndarray:
    """Morning/evening peaks, weekday/weekend variation, seasonal factor.

    Unchanged from v1 (same seed/draw order) so the base profile is stable.
    """
    hour = idx.hour.to_numpy() + idx.minute.to_numpy() / 60.0
    weekend = np.asarray(idx.dayofweek >= 5)
    doy = idx.dayofyear.to_numpy()

    morning = np.exp(-0.5 * ((hour - 7.0) / 1.4) ** 2)
    evening = np.exp(-0.5 * ((hour - 18.5) / 2.2) ** 2)
    night_floor = 0.25
    daytime = 0.35 * np.exp(-0.5 * ((hour - 13.0) / 3.5) ** 2)

    shape = night_floor + 0.9 * morning + 1.5 * evening + daytime
    # Weekends: flatter morning, more daytime load.
    shape = np.where(weekend, night_floor + 0.5 * morning + 1.4 * evening + 1.8 * daytime, shape)
    # Seasonal lighting/appliance factor: +25% mid-winter, -15% mid-summer.
    seasonal = 1.0 + 0.25 * np.cos(2 * np.pi * (doy - 10) / 365.0) - 0.05
    shape = shape * seasonal
    # Small deterministic noise for realism.
    shape = shape * (1.0 + 0.05 * rng.standard_normal(len(idx)))
    return np.clip(shape, 0.01, None)


def _day_ids(idx: pd.DatetimeIndex) -> tuple[np.ndarray, pd.DatetimeIndex]:
    """Per-slot local-day number (0..n_days-1) and the list of local days."""
    days = idx.normalize()
    unique_days, day_id = np.unique(days, return_inverse=True)
    return day_id, pd.DatetimeIndex(unique_days)


def outdoor_temperature(idx: pd.DatetimeIndex, rng: np.random.Generator) -> np.ndarray:
    """Synthetic Danish outdoor temperature [degC] per 15-min slot."""
    hour = idx.hour.to_numpy() + idx.minute.to_numpy() / 60.0
    doy = idx.dayofyear.to_numpy().astype(float)
    # Monthly normals placed mid-month, interpolated cyclically over the year.
    mid = np.array([15.5 + 30.42 * m for m in range(12)])
    xp = np.concatenate([mid - 365.0, mid, mid + 365.0])
    fp = np.tile(DK_MONTHLY_MEAN_C, 3)
    seasonal = np.interp(doy, xp, fp)
    # Diurnal swing: min ~05h, max ~15h; amplitude ~2 degC winter, ~4 degC summer.
    amp = 3.0 - 1.0 * np.cos(2 * np.pi * (doy - 15) / 365.0)
    diurnal = amp * np.cos(2 * np.pi * (hour - 15.0) / 24.0)
    # Multi-day weather anomaly: AR(1) on days, linearly interpolated within days.
    day_id, days = _day_ids(idx)
    n_days = len(days)
    # Unit-variance AR(1), scaled by a seasonal sigma: ~3.5 degC in winter
    # (cold spells/thaws), ~2 degC in summer.
    phi = 0.8
    anom = np.empty(n_days + 1)
    anom[0] = rng.normal(0.0, 1.0)
    eps = rng.normal(0.0, np.sqrt(1 - phi**2), n_days)
    for d in range(n_days):
        anom[d + 1] = phi * anom[d] + eps[d]
    frac = hour / 24.0
    sigma = 2.75 + 0.75 * np.cos(2 * np.pi * (doy - 15) / 365.0)
    anomaly = sigma * (anom[day_id] * (1 - frac) + anom[day_id + 1] * frac)
    return seasonal + diurnal + anomaly


def cop(t_out: np.ndarray) -> np.ndarray:
    """Air-to-water heat pump COP vs outdoor temperature (see module docstring)."""
    return np.clip(3.0 + 0.1 * (t_out - 2.0), 1.8, 5.0)


def hp_shape(idx: pd.DatetimeIndex, t_out: np.ndarray) -> np.ndarray:
    """Heat pump electricity [arbitrary units]: space heating / COP + DHW / COP_dhw."""
    hour = idx.hour.to_numpy() + idx.minute.to_numpy() / 60.0
    # Building inertia: 12-h exponential smoothing of outdoor temperature.
    alpha = STEP_H / 12.0
    t_eff = np.empty_like(t_out)
    acc = t_out[0]
    for i, t in enumerate(t_out):
        acc += alpha * (t - acc)
        t_eff[i] = acc
    hdh = np.clip(HEATING_BASE_C - t_eff, 0.0, None) * STEP_H  # degree-hours per slot
    setback = np.where((hour >= 22) | (hour < 5), 0.85, np.where(hour < 8, 1.15, 1.0))
    space_heat = hdh * setback  # heat units
    # DHW: reheat after morning (06-08) and evening (18-21) draws + small standing loss.
    dhw_pattern = (
        0.2
        + np.exp(-0.5 * ((hour - 7.0) / 0.8) ** 2)
        + 0.9 * np.exp(-0.5 * ((hour - 19.5) / 1.2) ** 2)
    )
    dhw_heat = dhw_pattern / dhw_pattern.sum() * space_heat.sum() * (
        DHW_SHARE_OF_HEAT / (1.0 - DHW_SHARE_OF_HEAT)
    )
    return space_heat / cop(t_out) + dhw_heat / DHW_COP


def ev_sessions(
    idx: pd.DatetimeIndex, rng: np.random.Generator
) -> list[tuple[pd.Timestamp, float, bool]]:
    """Plug-in events: (local plug-in time, kWh to deliver, weekend flag)."""
    _, days = _day_ids(idx)
    weekend = np.asarray(days.dayofweek >= 5)
    # Daily driving: weekday commute heavier than weekends; lognormal spread.
    km = np.where(weekend, 30.0, 45.0) * rng.lognormal(0.0, 0.35, len(days))
    km *= EV_NOMINAL_KM / km.sum()
    plug_prob = np.where(weekend, 0.45, 0.75)
    plugs = rng.random(len(days)) < plug_prob
    arrival_h = np.where(
        weekend,
        np.clip(rng.normal(16.5, 2.0, len(days)), 10.0, 21.5),
        np.clip(rng.normal(17.5, 0.75, len(days)), 15.5, 21.0),
    )
    sessions = []
    pending = 0.0
    for d, day in enumerate(days):
        pending += km[d] * EV_KWH_PER_KM
        # Always plug in when the car battery is getting low.
        if plugs[d] or pending > 0.6 * EV_CAR_BATTERY_KWH:
            t = day + pd.Timedelta(hours=float(np.round(arrival_h[d] * 4) / 4))
            sessions.append((t, pending, bool(weekend[d])))
            pending = 0.0
    return sessions


def _place(
    idx: pd.DatetimeIndex, out: np.ndarray, start: pd.Timestamp, kwh: float
) -> None:
    """Deliver `kwh` at EV_CHARGER_KW from the first slot >= start."""
    i = int(idx.searchsorted(start))
    per_step = EV_CHARGER_KW * STEP_H
    while kwh > 1e-9 and i < len(out):
        e = min(per_step, kwh)
        out[i] += e
        kwh -= e
        i += 1


def ev_shapes(
    idx: pd.DatetimeIndex, rng: np.random.Generator
) -> tuple[np.ndarray, np.ndarray]:
    """(evening-on-arrival, smart-night) charging energy per slot [kWh]."""
    sessions = ev_sessions(idx, rng)
    night_start_h = rng.uniform(0.0, 3.0, len(sessions))
    evening = np.zeros(len(idx))
    night = np.zeros(len(idx))
    for (plug_in, kwh, _weekend), start_h in zip(sessions, night_start_h):
        _place(idx, evening, plug_in, kwh)
        next_midnight = plug_in.normalize() + pd.Timedelta(days=1)
        start = next_midnight + pd.Timedelta(hours=float(np.round(start_h * 4) / 4))
        _place(idx, night, start, kwh)
    # A session spilling past year end is truncated; harmless, as each shape is
    # normalized to sum = 1 afterwards.
    return evening, night


def build(year: int) -> pd.DataFrame:
    idx = reference_index(year)
    base = base_shape(idx, np.random.default_rng(SEED))
    t_out = outdoor_temperature(idx, np.random.default_rng(SEED + 1))
    hp = hp_shape(idx, t_out)
    ev_evening, ev_night = ev_shapes(idx, np.random.default_rng(SEED + 2))

    def normalize(arr: np.ndarray) -> np.ndarray:
        return arr / arr.sum()

    return pd.DataFrame(
        {
            "timestamp": idx,
            "share_base": normalize(base),
            "share_ev_evening": normalize(ev_evening),
            "share_ev_night": normalize(ev_night),
            "share_hp": normalize(hp),
            "outdoor_temp_c": t_out,
        }
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--year", type=int, default=DEFAULT_REFERENCE_YEAR)
    args = parser.parse_args()

    out = build(args.year)
    write_reference(out, "consumption_profiles.parquet")
    update_meta(
        consumption_source=(
            f"SYNTHETIC component profiles v2 (seed {SEED}): base household, EV evening/"
            "smart-night charging, temperature-driven heat pump — see build_consumption.py"
        )
    )


if __name__ == "__main__":
    main()
