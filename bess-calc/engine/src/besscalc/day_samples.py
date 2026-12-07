"""Optional "a day with the battery" samples (request flag `include_day_samples`).

Picks 2-3 representative days from simulation year 1 and returns their
quarter-hour series (price, load, PV and, per strategy, battery charge /
discharge, SoC and grid exchange) so the widget can show what the battery
actually does. Everything is read from series the simulation already
computes: `simulate.slot_series` expands the year-1 `DispatchTrace` of the
vectorised dispatch into per-slot rows (also available as the `trace=` hook of
`simulate.run_year`), and this module only selects and slices. Results are
unaffected; with the flag off nothing here runs.

Imports only `texts` from the package at module level, so `models.py` can
import the result models without an import cycle.

Day selection is deterministic (ties -> earliest date) and only considers
days with exactly 96 quarter-hours (the two DST transition days are skipped):

- ``sunny_summer``: the June-August day with the most PV production
  (skipped when the household has no PV).
- ``dark_winter``: the December-February weekday with the least PV,
  ties broken by the highest household load.
- ``max_spread``: the day with the largest gap between its highest and
  lowest buy price, excluding days already picked.
"""

from __future__ import annotations

from typing import Literal

import numpy as np
import pandas as pd
from pydantic import BaseModel, Field

from .texts import DEFAULT_LANGUAGE, TEXTS, text

SLOTS_PER_DAY = 96
DECIMALS = 3

DayKind = Literal["sunny_summer", "dark_winter", "max_spread"]

# Labels and the note live in texts.py (dv_*), Danish and English.
DAY_LABELS_DA: dict[str, str] = {
    kind: TEXTS["da"][f"dv_{kind}"] for kind in ("sunny_summer", "dark_winter", "max_spread")
}

SUMMER_MONTHS = (6, 7, 8)
WINTER_MONTHS = (12, 1, 2)

# One trace row per simulation step (simulate.slot_series / run_year(trace=)):
# (charge_bus_kwh, discharge_bus_kwh, grid_import_kwh, grid_export_kwh, soc_kwh)
TraceRow = tuple[float, float, float, float, float]


class StrategyDaySeries(BaseModel):
    """Battery and grid series for one strategy on one sample day (96 values each)."""

    charge_kwh: list[float] = Field(description="Energy into the battery per 15 min (AC side)")
    discharge_kwh: list[float] = Field(description="Energy out of the battery per 15 min (AC side)")
    soc_pct: list[float] = Field(
        description="State of charge at the end of each 15 min, % of the usable window"
    )
    grid_import_kwh: list[float]
    grid_export_kwh: list[float]


class SampleDay(BaseModel):
    kind: DayKind
    label_da: str
    label: str = Field(default="", description="Day label in the requested language")
    date: str = Field(description="Local calendar date in the reference year (ISO)")
    price_dkk_kwh: list[float] = Field(
        description="Buy price incl. spot, tariffs, taxes and VAT, year 1 [DKK/kWh]"
    )
    load_kwh: list[float] = Field(description="Household consumption per 15 min")
    pv_kwh: list[float] = Field(description="PV production per 15 min")
    strategies: dict[str, StrategyDaySeries]


class DaySamples(BaseModel):
    step_minutes: int = 15
    note_da: str = TEXTS["da"]["dv_note"]
    note: str = Field(default="", description="Note in the requested language")
    days: list[SampleDay]


def _r(values: np.ndarray) -> list[float]:
    # "+ 0.0" turns -0.0 into 0.0 so the payload stays clean.
    return (np.round(np.asarray(values, dtype=float), DECIMALS) + 0.0).tolist()


def select_days(index: pd.DatetimeIndex, pv: np.ndarray, load: np.ndarray, buy: np.ndarray
                ) -> list[tuple[DayKind, int]]:
    """Return [(kind, start_slot)] for the chosen days, in display order."""
    days = index.normalize()
    _, starts, counts = np.unique(days, return_index=True, return_counts=True)
    full = [int(s) for s, c in zip(starts, counts) if c == SLOTS_PER_DAY]
    if not full:
        return []

    def window(arr: np.ndarray) -> np.ndarray:
        return np.stack([arr[s : s + SLOTS_PER_DAY] for s in full])

    pv_day = window(pv).sum(axis=1)
    load_day = window(load).sum(axis=1)
    buy_win = window(buy)
    spread = buy_win.max(axis=1) - buy_win.min(axis=1)
    first = index[full]
    months = np.asarray(first.month)
    weekday = np.asarray(first.weekday)
    order = np.arange(len(full))

    picked: list[tuple[DayKind, int]] = []
    used: set[int] = set()

    def best(mask: np.ndarray, *keys: np.ndarray) -> int | None:
        """Index (into `full`) of the lexicographically smallest key tuple
        among masked days; the final tie-break is the earliest date."""
        cand = np.flatnonzero(mask & ~np.isin(order, list(used)))
        if cand.size == 0:
            return None
        ranked = np.lexsort(tuple(k[cand] for k in (order, *reversed(keys))))
        return int(cand[ranked[0]])

    if pv.sum() > 0:
        i = best(np.isin(months, SUMMER_MONTHS), -pv_day)
        if i is not None:
            picked.append(("sunny_summer", full[i]))
            used.add(i)
    i = best(np.isin(months, WINTER_MONTHS) & (weekday < 5), pv_day, -load_day)
    if i is not None:
        picked.append(("dark_winter", full[i]))
        used.add(i)
    i = best(np.ones(len(full), dtype=bool), -spread)
    if i is not None:
        picked.append(("max_spread", full[i]))
        used.add(i)
    return picked


def build_day_samples(
    index: pd.DatetimeIndex,
    pv: np.ndarray,
    load: np.ndarray,
    buy: np.ndarray,
    traces: dict[str, list[TraceRow] | np.ndarray],
    soc_min_kwh: float,
    soc_max_kwh: float,
    language: str = DEFAULT_LANGUAGE,
) -> DaySamples:
    """Slice the year-1 traces of every strategy into the sample days."""
    arrays = {name: np.asarray(rows, dtype=float) for name, rows in traces.items()}
    window_kwh = soc_max_kwh - soc_min_kwh
    out: list[SampleDay] = []
    for kind, start in select_days(index, pv, load, buy):
        sl = slice(start, start + SLOTS_PER_DAY)
        strategies = {}
        for name, arr in arrays.items():
            day = arr[sl]
            soc_pct = (day[:, 4] - soc_min_kwh) / window_kwh * 100.0 if window_kwh > 0 else 0 * day[:, 4]
            strategies[name] = StrategyDaySeries(
                charge_kwh=_r(day[:, 0]),
                discharge_kwh=_r(day[:, 1]),
                soc_pct=_r(np.clip(soc_pct, 0.0, 100.0)),
                grid_import_kwh=_r(day[:, 2]),
                grid_export_kwh=_r(day[:, 3]),
            )
        out.append(
            SampleDay(
                kind=kind,
                label_da=DAY_LABELS_DA[kind],
                label=text(language, f"dv_{kind}"),
                date=index[start].date().isoformat(),
                price_dkk_kwh=_r(buy[sl]),
                load_kwh=_r(load[sl]),
                pv_kwh=_r(pv[sl]),
                strategies=strategies,
            )
        )
    return DaySamples(days=out, note=text(language, "dv_note"))
