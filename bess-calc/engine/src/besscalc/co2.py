"""Optional CO2 estimate for the battery (opt-in; never called by the core
simulation, so results without it are unchanged).

Method
------
Hourly (15-min held) average CO2 intensity of the Danish grid, g CO2/kWh, per
price area (Energi Data Service CO2Emis / DeclarationEmissionHour, or the
synthetic fallback; see ingestion/fetch_co2.py).

The battery changes the household's net grid exchange (import minus export)
in each slot by exactly ``charge_bus - discharge_bus``:

    net_with - net_without = (load - pv + c_pv + c_grid - d) - (load - pv)

So the operational effect is

    delta_kg = sum_t (c_pv[t] + c_grid[t] - d[t]) * intensity[t] / 1000

Positive = the battery *increases* emissions. Two things drive the sign:
round-trip losses (always +, more energy is drawn than delivered) and
*when* energy is moved: storing PV surplus forgoes export at midday
intensity, grid charging buys at night/cheap-hour intensity, discharging
avoids import at evening intensity. Price arbitrage only lowers emissions if
cheap hours are also cleaner hours, which is common but not guaranteed.

Exports are credited at the same average intensity as imports (symmetric
"net exchange" basis). ``import_only_kg_per_year`` gives the alternative
that ignores exports (credits stored PV as zero-carbon), which flatters PV
self-consumption and is reported only for transparency.

Average, not marginal, intensity is used — the marginal plant that actually
responds to a household's demand shift can be much dirtier or cleaner; that
limitation is stated in the notes returned to the user.

The battery flows (year 1, undegraded) come from the engine's own per-step
dispatch trace when ``simulate`` exposes one (``build_dispatch_context`` +
``dispatch_year``); otherwise they are replayed here with the same plans,
Battery physics and step rule as ``simulate.run_year``. A test pins the
flows' charge/discharge totals to run_year's, so dispatch changes that are
not reflected here fail loudly.
"""

from __future__ import annotations

import inspect
import json
from functools import cache

import numpy as np
import pandas as pd
import yaml
from pydantic import BaseModel, Field

from . import simulate as _sim
from .components.battery import GRID, PV, Battery
from .components.consumption import consumption_series
from .components.pv import pv_generation
from .data import (
    CONFIG_DIR,
    STEP_HOURS,
    DataError,
    _to_series,
    data_dir,
    load_defaults,
    load_spot,
)
from .models import SimulationRequest
from .prices import build_prices
from .simulate import YearPlan, _day_start_indices, build_year_plan, make_strategies


class Co2StrategyEstimate(BaseModel):
    strategy: str
    label_da: str
    operational_kg_per_year: float = Field(
        description="Year-1 change in CO2 from battery operation, net-exchange basis "
        "(positive = more CO2). Price-optimized is realism-scaled like the economics."
    )
    operational_kg_per_year_upper: float = Field(
        description="Same, unscaled perfect-information dispatch"
    )
    import_only_kg_per_year: float = Field(
        description="Alternative basis ignoring exports (stored PV counted as zero-carbon)"
    )
    charge_kwh: float
    discharge_kwh: float
    losses_kwh: float
    avg_intensity_charge_g_per_kwh: float | None
    avg_intensity_discharge_g_per_kwh: float | None
    net_kg_per_year_incl_embodied: float = Field(
        description="operational_kg_per_year + embodied CO2 spread over the lifetime"
    )


class Co2Estimate(BaseModel):
    price_area: str
    reference_year: int | None
    source: str
    synthetic: bool
    accounting_basis: str = "net_grid_exchange_average_intensity"
    annual_mean_intensity_g_per_kwh: float
    baseline_import_kg_per_year: float = Field(
        description="CO2 of the household's grid import without battery (same PV), year 1"
    )
    embodied_kg_per_kwh: float
    embodied_kg_total: float
    embodied_kg_per_year: float
    embodied_source_da: str
    lifetime_years: int
    strategies: dict[str, Co2StrategyEstimate]
    notes_da: list[str]


@cache
def load_co2_config() -> dict:
    path = CONFIG_DIR / "co2.yaml"
    if not path.exists():
        raise DataError(f"Missing bundled config file: {path}")
    with open(path, encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def load_co2_meta() -> dict:
    path = data_dir() / "co2_meta.json"
    if not path.exists():
        return {}
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def load_co2_intensity(price_area: str) -> np.ndarray:
    """CO2 intensity [g/kWh] aligned to the spot reference index."""
    path = data_dir() / f"co2_{price_area.lower()}.parquet"
    if not path.exists():
        raise DataError(
            f"CO2 reference dataset missing: {path}. Generate it with "
            "`python ingestion/fetch_co2.py` (or build_synthetic_co2.py offline)."
        )
    df = pd.read_parquet(path)
    series = _to_series(df, "co2_g_per_kwh")
    index = load_spot(price_area).index
    aligned = series.reindex(index)
    if aligned.isna().any():
        raise DataError(
            f"co2_{price_area.lower()}.parquet does not cover the spot reference year "
            "— regenerate it for the same year (fetch_co2.py / build_synthetic_co2.py)."
        )
    return aligned.to_numpy(dtype=float)


def replay_flows(
    pv: np.ndarray, load: np.ndarray, plan: YearPlan, battery: Battery
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Per-step battery flows (bus side): (charge from PV, charge from grid,
    discharge). Mirrors the dispatch rule of simulate.run_year exactly."""
    n = len(load)
    c_pv_out = np.zeros(n)
    c_g_out = np.zeros(n)
    d_out = np.zeros(n)
    pv_l = pv.tolist()
    load_l = load.tolist()
    pv_ok = plan.pv_charge_ok
    grid_ok = plan.grid_charge_ok
    dis_ok = plan.discharge_ok
    budgets = plan.grid_budgets_kwh
    next_day_starts = list(plan.day_starts[1:]) + [n + 1]
    power_step = battery.power_step_kwh

    day_i = -1
    next_day_at = 0
    grid_budget = 0.0
    for t in range(n):
        if t == next_day_at:
            day_i += 1
            grid_budget = budgets[day_i]
            next_day_at = next_day_starts[day_i]
        diff = pv_l[t] - load_l[t]
        pvs = max(0.0, diff)
        res = -diff if diff < 0.0 else 0.0
        c_pv = 0.0
        c_g = 0.0
        if pvs > 0.0 and pv_ok[t]:
            c_pv = battery.charge(pvs, PV)
        if grid_ok[t] and grid_budget > 0.0:
            c_g = battery.charge(grid_budget, GRID, power_step - c_pv)
            if c_g > 0.0:
                grid_budget -= c_g
        if res > 0.0 and dis_ok[t] and c_pv == 0.0 and c_g == 0.0:
            d, _ = battery.discharge(res)
            d_out[t] = d
        c_pv_out[t] = c_pv
        c_g_out[t] = c_g
    return c_pv_out, c_g_out, d_out


def battery_flows(
    pv: np.ndarray, load: np.ndarray, plan: YearPlan, battery: Battery
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Per-step (c_pv, c_grid, discharge), bus side, from the engine's own
    dispatch trace if available, else from `replay_flows`."""
    build_ctx = getattr(_sim, "build_dispatch_context", None)
    dispatch = getattr(_sim, "dispatch_year", None)
    if build_ctx is None or dispatch is None:
        return replay_flows(pv, load, plan, battery)
    trace = dispatch(build_ctx(pv, load, plan), battery)
    n = len(load)
    out = (np.zeros(n), np.zeros(n), np.zeros(n))
    t = np.asarray(trace.t, dtype=np.int64)
    for arr, values in zip(out, (trace.c_pv, trace.c_g, trace.d)):
        arr[t] = values
    return out


def _strategies(request: SimulationRequest, defaults: dict) -> list:
    """Same strategy set as simulate_lifetime builds for this battery."""
    bat = request.battery
    params = inspect.signature(make_strategies).parameters
    if "power_kw" in params and "usable_kwh" in params:
        return make_strategies(
            defaults,
            bat.roundtrip_efficiency,
            power_kw=bat.power_kw,
            usable_kwh=bat.capacity_kwh * bat.depth_of_discharge,
        )
    return make_strategies(defaults, bat.roundtrip_efficiency)


def _weighted_avg(energy: np.ndarray, intensity: np.ndarray) -> float | None:
    total = float(energy.sum())
    return float(energy @ intensity / total) if total > 1e-9 else None


def estimate_co2(
    request: SimulationRequest,
    embodied_kg_per_kwh: float | None = None,
) -> Co2Estimate:
    """CO2 effect of the battery for both dispatch strategies (year 1)."""
    cfg = load_co2_config()
    meta = load_co2_meta()
    defaults = load_defaults()
    kg_per_kwh = float(
        embodied_kg_per_kwh if embodied_kg_per_kwh is not None else cfg["embodied_kg_per_kwh"]
    )
    area = request.site.price_area
    intensity = load_co2_intensity(area)

    spot = load_spot(area)
    index = spot.index
    n = len(index)
    pv = pv_generation(request.pv, n)
    load = consumption_series(request.consumption, n)
    prices = build_prices(
        spot, request.site, request.scenario.tax_scenario, int(defaults["start_year"])
    )
    day_starts = _day_start_indices(index)

    baseline_import = np.maximum(load - pv, 0.0)
    lifetime = request.battery.lifetime_years
    embodied_total = kg_per_kwh * request.battery.capacity_kwh
    embodied_per_year = embodied_total / lifetime

    upper: dict[str, dict] = {}
    labels: dict[str, str] = {}
    for strategy in _strategies(request, defaults):
        plan = build_year_plan(prices.buy, pv, load, day_starts, strategy)
        battery = Battery(request.battery, 1.0, STEP_HOURS)
        c_pv, c_g, d = battery_flows(pv, load, plan, battery)
        charge = c_pv + c_g
        eff = battery.efficiency
        upper[strategy.name] = {
            "net": float((charge - d) @ intensity) / 1000.0,
            "import_only": float((c_g - d) @ intensity) / 1000.0,
            "charge_kwh": float(charge.sum()),
            "discharge_kwh": float(d.sum()),
            "losses_kwh": float((charge * (1.0 - eff) + d * (1.0 / eff - 1.0)).sum()),
            "avg_c": _weighted_avg(charge, intensity),
            "avg_d": _weighted_avg(d, intensity),
        }
        labels[strategy.name] = strategy.label_da

    realism = request.scenario.realism_factor
    base = upper.get("self_consumption")

    def headline(name: str, key: str) -> float:
        value = upper[name][key]
        if name == "price_optimized" and base is not None:
            return base[key] + realism * (value - base[key])
        return value

    strategies = {}
    for name, u in upper.items():
        op = headline(name, "net")
        strategies[name] = Co2StrategyEstimate(
            strategy=name,
            label_da=labels[name],
            operational_kg_per_year=op,
            operational_kg_per_year_upper=u["net"],
            import_only_kg_per_year=headline(name, "import_only"),
            charge_kwh=u["charge_kwh"],
            discharge_kwh=u["discharge_kwh"],
            losses_kwh=u["losses_kwh"],
            avg_intensity_charge_g_per_kwh=u["avg_c"],
            avg_intensity_discharge_g_per_kwh=u["avg_d"],
            net_kg_per_year_incl_embodied=op + embodied_per_year,
        )

    synthetic = bool(meta.get("co2_synthetic", True))
    source = meta.get("co2_source", "ukendt kilde")
    notes = [
        f"CO2-intensitet for {area}: {source}, gennemsnitlig udledning pr. kWh time for time.",
        (
            "Effekten er ændringen i nettoudveksling med elnettet (køb minus salg) gange "
            "timens gennemsnitlige CO2-intensitet. Positive tal betyder mere CO2."
        ),
        (
            "Batteriets tab øger altid udledningen lidt. Det sparer kun CO2, hvis det lader i "
            "timer med lavere CO2-intensitet, end når det aflader. Prisoptimeret styring "
            "følger prisen, ikke CO2, og kan derfor både øge og mindske udledningen."
        ),
        (
            "Gennemsnits- og ikke marginal-intensitet: det kraftværk, der reelt reagerer på "
            "ændret forbrug, kan udlede mere eller mindre end gennemsnittet."
        ),
        (
            f"Indlejret CO2 fra produktion: {kg_per_kwh:.0f} kg/kWh × "
            f"{request.battery.capacity_kwh:g} kWh, fordelt over {lifetime} år. "
            + cfg.get("embodied_source_da", "")
        ),
        (
            "Tallene gælder år 1 med referenceårets CO2-profil; elnettet forventes at blive "
            "renere, hvilket typisk gør både besparelse og merudledning mindre over tid."
        ),
    ]
    if synthetic:
        notes.insert(
            0,
            "ADVARSEL: CO2-data er syntetiske pladsholdere — kør ingestion/fetch_co2.py "
            "med rigtige data, før CO2-tal vises eksternt.",
        )

    return Co2Estimate(
        price_area=area,
        reference_year=meta.get("co2_reference_year"),
        source=source,
        synthetic=synthetic,
        annual_mean_intensity_g_per_kwh=float(intensity.mean()),
        baseline_import_kg_per_year=float(baseline_import @ intensity) / 1000.0,
        embodied_kg_per_kwh=kg_per_kwh,
        embodied_kg_total=embodied_total,
        embodied_kg_per_year=embodied_per_year,
        embodied_source_da=cfg.get("embodied_source_da", ""),
        lifetime_years=lifetime,
        strategies=strategies,
        notes_da=notes,
    )
