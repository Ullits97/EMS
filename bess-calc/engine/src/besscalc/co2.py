"""CO2 effect of the battery in year 1 (docs/co2.md).

Method (attributional, average intensity):

* Intensity: Energinet's hourly environmental declaration
  (`DeclarationGridEmission`, 125 % method, g CO2 per consumed kWh, imports
  included) for the reference year, on the engine's 15-min index
  (ingestion/fetch_co2.py). It is the *average* grid mix, not the marginal
  plant that actually responds to a load shift; see docs/co2.md.
* Household CO2 = sum over steps of grid import [kWh] x intensity [g/kWh].
  Only import is counted (default): the battery's round-trip losses on grid
  charging are part of the import, so they are included; exports are not
  credited. `change_kg_export_credited` is a sensitivity that also subtracts
  exported kWh x intensity (it then also counts the PV that the battery's
  losses keep from being exported).
* Year 1 only, with the reference year's intensities (no projection). For
  the price-optimized and optimal strategies the figures follow the simulated
  dispatch (the realism factor scales economics, not physics).

The per-step sums are booked in `simulate.account_year` (YearRun.co2_*), so
every strategy (A, B′ and C) uses its own exact dispatch. Missing intensity
data disables the feature (result field omitted), it never fails a run.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

import numpy as np
from pydantic import BaseModel, Field

from . import data

CO2_FILE = "co2_intensity.parquet"
METHOD = "average_hourly_declaration"


class Co2StrategyEffect(BaseModel):
    """Year-1 CO2 from the household's grid import with this strategy."""

    with_battery_kg: float = Field(description="CO2 from grid import with the battery [kg/yr]")
    change_kg: float = Field(
        description="with_battery_kg - without_battery_kg; negative = less CO2 [kg/yr]"
    )
    change_kg_export_credited: float = Field(
        description="Sensitivity: change of (import - export) x intensity [kg/yr]"
    )
    import_change_kwh: float = Field(description="Grid import with minus without battery [kWh/yr]")
    losses_kwh: float = Field(description="Battery round-trip losses [kWh/yr]")


class Co2Summary(BaseModel):
    """CO2 effect of the battery, year 1, per computed strategy."""

    method: Literal["average_hourly_declaration"] = METHOD
    data_year: int = Field(description="Calendar year of the hourly intensity data")
    price_area: str
    avg_intensity_g_per_kwh: float = Field(description="Unweighted yearly mean intensity")
    without_battery_kg: float = Field(description="CO2 from grid import, same PV, no battery")
    without_pv_kg: float = Field(description="CO2 of the whole consumption, no PV, no battery")
    strategies: dict[str, Co2StrategyEffect]


def _seq_sum(values: np.ndarray) -> float:
    """Left-to-right sum (same order as the JS port's loop)."""
    return float(np.cumsum(values)[-1]) if len(values) else 0.0


@lru_cache(maxsize=4)
def _intensity_cached(price_area: str, path: str, mtime_ns: int, size: int):
    series = data._load_series(CO2_FILE, "fetch_co2.py", f"co2_g_per_kwh_{price_area.lower()}")
    arr = series.to_numpy(dtype=float)
    arr.setflags(write=False)
    return arr, int(series.index[0].year), series.index


def co2_intensity(price_area: str, index=None) -> np.ndarray | None:
    """Intensity [g/kWh] per reference step, or None when the dataset is absent.

    With `index` (the spot index) the series must share it exactly."""
    path = data.data_dir() / CO2_FILE
    try:
        st = path.stat()
    except OSError:
        return None
    arr, _, idx = _intensity_cached(price_area, str(path), st.st_mtime_ns, st.st_size)
    if index is not None and not idx.equals(index):
        raise data.DataError(f"{CO2_FILE} is not on the reference index; re-run fetch_co2.py")
    return arr


def co2_data_year(price_area: str) -> int | None:
    path = data.data_dir() / CO2_FILE
    try:
        st = path.stat()
    except OSError:
        return None
    return _intensity_cached(price_area, str(path), st.st_mtime_ns, st.st_size)[1]


def year_co2_kg(imp: np.ndarray, exp: np.ndarray, intensity: np.ndarray | None):
    """(import kg, export kg) of one booked year; (None, None) without data."""
    if intensity is None:
        return None, None
    return _seq_sum(imp * intensity) / 1000.0, _seq_sum(exp * intensity) / 1000.0


def co2_summary(request, options, year1_runs: dict) -> Co2Summary | None:
    """Build the result block from each strategy's year-1 YearRun."""
    from .simulate import LifetimeInputs  # lazy: simulate imports models imports this

    life = LifetimeInputs(request, options)
    intensity = life.co2
    if intensity is None:
        return None
    net = life.load - life.pv
    imp0 = np.maximum(net, 0.0)
    exp0 = np.maximum(-net, 0.0)
    base_imp_kg, base_exp_kg = year_co2_kg(imp0, exp0, intensity)
    base_imp_kwh = _seq_sum(imp0)
    effects = {}
    for name, run in year1_runs.items():
        if run.co2_import_kg is None:
            continue
        effects[name] = Co2StrategyEffect(
            with_battery_kg=run.co2_import_kg,
            change_kg=run.co2_import_kg - base_imp_kg,
            change_kg_export_credited=(run.co2_import_kg - run.co2_export_kg)
            - (base_imp_kg - base_exp_kg),
            import_change_kwh=run.import_kwh - base_imp_kwh,
            losses_kwh=run.losses_kwh,
        )
    return Co2Summary(
        data_year=co2_data_year(request.site.price_area),
        price_area=request.site.price_area,
        avg_intensity_g_per_kwh=_seq_sum(intensity) / len(intensity),
        without_battery_kg=base_imp_kg,
        without_pv_kg=_seq_sum(life.load * intensity) / 1000.0,
        strategies=effects,
    )
