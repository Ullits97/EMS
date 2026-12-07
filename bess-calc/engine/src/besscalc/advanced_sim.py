"""Lifetime simulation for advanced (installer) requests.

A parallel of `simulate.simulate_lifetime` that reuses its building blocks
(`run_year`, `build_year_plan`, `baseline_cost`, the Battery physics) and adds
the knobs from `advanced.AdvancedContext`:

* separate charge/discharge power and an explicit SoC window,
* PV yield correction (tilt), inverter clipping and "no export",
* explicitly composed load: household base + EV charging block + heat pump,
* DSO tariff rate overrides, spot/tariff escalation per year,
* optional cycle aging and an end-of-life floor.

With an empty advanced block every knob is neutral and the results equal the
base pipeline (pinned by a test). Kept separate from simulate.py so the base
engine stays untouched.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .advanced import (
    EV_DEFAULT_CHARGER_KW,
    EV_DEFAULT_END,
    EV_DEFAULT_START,
    AdvancedContext,
    _fmt_number,
    ev_annual_kwh,
)
from .components.battery import Battery
from .components.consumption import consumption_series
from .components.pv import pv_generation
from .data import STEP_HOURS, load_consumption_profile, load_defaults, load_spot, load_tariffs
from .models import BatterySpec, SimulationRequest
from .prices import (
    WINTER_MONTHS,
    PriceSet,
    _parse_hours,
    dso_tariff_series,
    elafgift_for_year,
    energinet_flat,
    feed_in_fees,
    vat_factor,
)
from .simulate import (
    LifetimeRaw,
    YearRun,
    _day_start_indices,
    baseline_cost,
    build_year_plan,
    make_strategies,
    run_year,
)

# Block sizes used by ingestion/build_consumption.py to combine the
# normalized base/EV/HP shapes into the bundled profiles. Used here to
# recover the individual EV/HP shapes; if the profiles are rebuilt with
# other constants, update these (negative residue is clipped either way).
_BASE_BLOCK_KWH = 4000.0
_EV_BLOCK_KWH = 3500.0
_HP_BLOCK_KWH = 4500.0

# Cycle life is defined as full equivalent cycles to 80 % state of health.
_CYCLE_LIFE_FADE = 0.20


class AdvancedBattery(Battery):
    """Battery with an explicit SoC window and separate charge/discharge caps."""

    def __init__(
        self,
        spec: BatterySpec,
        capacity_factor: float,
        step_hours: float,
        min_soc: float,
        max_soc: float,
        charge_kw: float,
        discharge_kw: float,
    ):
        super().__init__(spec, capacity_factor, step_hours)
        cap = self.capacity_kwh
        self.soc_min = min_soc * cap
        self.soc_max = max_soc * cap
        self.soc = self.soc_min
        self.power_step_kwh = charge_kw * step_hours
        self.discharge_step_kwh = discharge_kw * step_hours

    def discharge(self, energy_bus_kwh: float) -> tuple[float, float]:
        charge_step = self.power_step_kwh
        self.power_step_kwh = self.discharge_step_kwh
        try:
            return super().discharge(energy_bus_kwh)
        finally:
            self.power_step_kwh = charge_step


def _component_shape(column: str, block_kwh: float) -> np.ndarray:
    """Recover a normalized EV/HP shape from a combined bundled profile."""
    base = load_consumption_profile("base").to_numpy(dtype=float)
    combined = load_consumption_profile(column).to_numpy(dtype=float)
    shape = np.clip(combined * (_BASE_BLOCK_KWH + block_kwh) - base * _BASE_BLOCK_KWH, 0.0, None)
    total = shape.sum()
    return shape / total if total > 0 else shape


def ev_series(ctx: AdvancedContext, index: pd.DatetimeIndex) -> np.ndarray:
    """EV charging load [kWh/step].

    Charging *days* follow the bundled EV profile (~4 nights/week). Each
    session delivers annual/sessions kWh at the charger power starting at the
    window start; if the window is too short the energy is spread evenly over
    the whole window (energy is conserved, the power cap is then exceeded and
    noted). The year total is rescaled to the annual EV energy exactly.
    """
    ev = ctx.ev
    assert ev is not None
    n = len(index)
    annual = ev_annual_kwh(ev)
    out = np.zeros(n)
    if annual <= 0:
        return out
    charger_kw = ev.charger_kw if ev.charger_kw is not None else EV_DEFAULT_CHARGER_KW
    start_h = ev.charge_start_hour if ev.charge_start_hour is not None else EV_DEFAULT_START
    end_h = ev.charge_end_hour if ev.charge_end_hour is not None else EV_DEFAULT_END

    ev_shape = _component_shape("base_ev", _EV_BLOCK_KWH)
    dates = index.normalize()
    session_days = pd.DatetimeIndex(np.unique(dates[ev_shape > ev_shape.max() * 1e-3]))
    if len(session_days) == 0:
        session_days = pd.DatetimeIndex(np.unique(dates))
    per_session = annual / len(session_days)
    step_cap = charger_kw * STEP_HOURS
    too_short = False
    for day in session_days:
        start_ts = day + pd.Timedelta(hours=start_h)
        end_ts = day + pd.Timedelta(hours=end_h + (24 if end_h <= start_h else 0))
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
        out *= annual / total
    if too_short:
        ctx.notes.append(
            "Avanceret: ladevinduet er for kort til elbilens behov ved den valgte ladeeffekt; "
            "energien er fordelt jævnt over hele vinduet."
        )
    return out


def load_series(effective: SimulationRequest, ctx: AdvancedContext, index: pd.DatetimeIndex) -> np.ndarray:
    n = len(index)
    if not ctx.composed_load:
        return consumption_series(effective.consumption, n)
    base = load_consumption_profile("base").to_numpy(dtype=float)
    load = base * (ctx.household_kwh / base.sum())
    if ctx.ev is not None:
        load = load + ev_series(ctx, index)
    if ctx.heat_pump_kwh:
        load = load + _component_shape("base_hp", _HP_BLOCK_KWH) * ctx.heat_pump_kwh
    return load


def pv_series(effective: SimulationRequest, ctx: AdvancedContext, n: int) -> np.ndarray:
    pv = pv_generation(effective.pv, n)
    if effective.pv is None:
        return pv
    if ctx.pv_factor != 1.0:
        pv = pv * ctx.pv_factor
    if ctx.inverter_limit_kw is not None:
        clipped = np.minimum(pv, ctx.inverter_limit_kw * STEP_HOURS)
        lost = float(pv.sum() - clipped.sum())
        if lost > 0.5:
            ctx.notes.append(
                f"Avanceret: inverterbegrænsningen afskærer ca. {_fmt_number(round(lost))} kWh/år."
            )
        pv = clipped
    return pv


def _dso_series(index: pd.DatetimeIndex, dso: str, overrides: dict[str, float]) -> np.ndarray:
    if not overrides:
        return dso_tariff_series(index, dso)
    bands = load_tariffs()["dsos"][dso]["bands"]
    rates = {"winter": np.zeros(24), "summer": np.zeros(24)}
    for band in bands:
        key = f"{band['season']}_{band['name']}"
        rate = overrides.get(key, float(band["rate_dkk_kwh"]))
        rates[band["season"]][list(_parse_hours(band["hours"]))] = rate
    hours = index.hour.to_numpy()
    winter = np.isin(index.month.to_numpy(), list(WINTER_MONTHS))
    return np.where(winter, rates["winter"][hours], rates["summer"][hours])


def _prices_for_year(
    spot_arr: np.ndarray,
    dso: np.ndarray,
    effective: SimulationRequest,
    ctx: AdvancedContext,
    year_offset: int,
    sim_year: int,
) -> PriceSet:
    """SPEC §6.6 prices with escalation; equals prices.build_prices when neutral."""
    vat = vat_factor()
    fs = (1.0 + ctx.spot_escalation) ** year_offset
    ft = (1.0 + ctx.tariff_escalation) ** year_offset
    spot_y = spot_arr * fs if fs != 1.0 else spot_arr
    dso_y = dso * ft if ft != 1.0 else dso
    grid_flat = energinet_flat() * ft + elafgift_for_year(effective.scenario.tax_scenario, sim_year)
    spot_component = (spot_y + effective.site.supplier_markup_dkk_kwh) * vat
    tariff_tax_component = (dso_y + grid_flat) * vat
    sell = spot_y - feed_in_fees() if ctx.export_allowed else np.zeros_like(spot_y)
    return PriceSet(
        buy=spot_component + tariff_tax_component,
        sell=sell,
        spot_component=spot_component,
        tariff_tax_component=tariff_tax_component,
    )


def _dead_year(baseline: float) -> YearRun:
    return YearRun(
        cost_dkk=baseline,
        baseline_cost_dkk=baseline,
        savings_self_consumption_dkk=0.0,
        savings_arbitrage_dkk=0.0,
        savings_tariff_avoidance_dkk=0.0,
        import_kwh=0.0,
        export_kwh=0.0,
        charge_kwh=0.0,
        discharge_kwh=0.0,
        losses_kwh=0.0,
    )


def simulate_lifetime_advanced(effective: SimulationRequest, ctx: AdvancedContext) -> LifetimeRaw:
    defaults = load_defaults()
    tolerance = float(defaults["energy_balance_tolerance_kwh"])
    start_year = int(defaults["start_year"])

    spot = load_spot(effective.site.price_area)
    index = spot.index
    n = len(index)
    spot_arr = spot.to_numpy(dtype=float)
    reference_year = int(index[0].year)

    pv = pv_series(effective, ctx, n)
    load = load_series(effective, ctx, index)
    day_starts = _day_start_indices(index)
    dso = _dso_series(index, effective.site.dso, ctx.tariff_rates)

    vat = vat_factor()
    tax = effective.scenario.tax_scenario
    year1_prices = _prices_for_year(spot_arr, dso, effective, ctx, 0, start_year)
    elafgift_y1 = elafgift_for_year(tax, start_year)
    escalating = ctx.spot_escalation != 0.0 or ctx.tariff_escalation != 0.0

    spec = effective.battery
    strategies = make_strategies(defaults, spec.roundtrip_efficiency)
    plans = {s.name: build_year_plan(year1_prices.buy, pv, load, day_starts, s) for s in strategies}

    deg_rate = spec.calendar_degradation_pct_yr / 100.0
    usable_nominal = spec.capacity_kwh * (ctx.max_soc - ctx.min_soc)
    eff_dir = spec.roundtrip_efficiency**0.5
    cycle_fade = {s.name: 0.0 for s in strategies}
    years: dict[str, list[YearRun]] = {s.name: [] for s in strategies}
    no_pv_years: list[float] = []
    zeros = np.zeros(n)

    for year_offset in range(spec.lifetime_years):
        sim_year = start_year + year_offset
        if escalating and year_offset > 0:
            prices = _prices_for_year(spot_arr, dso, effective, ctx, year_offset, sim_year)
            plans = {
                s.name: build_year_plan(prices.buy, pv, load, day_starts, s) for s in strategies
            }
        else:
            # Mirrors simulate_lifetime exactly (elafgift delta on year-1 prices).
            delta = (elafgift_for_year(tax, sim_year) - elafgift_y1) * vat
            if delta == 0.0:
                prices = year1_prices
            else:
                prices = PriceSet(
                    buy=year1_prices.buy + delta,
                    sell=year1_prices.sell,
                    spot_component=year1_prices.spot_component,
                    tariff_tax_component=year1_prices.tariff_tax_component + delta,
                )
        no_pv_years.append(baseline_cost(zeros, load, prices))
        for strategy in strategies:
            factor = 1.0 - deg_rate * year_offset - cycle_fade[strategy.name]
            if ctx.end_of_life is not None and factor < ctx.end_of_life:
                years[strategy.name].append(_dead_year(baseline_cost(pv, load, prices)))
                continue
            battery = AdvancedBattery(
                spec,
                max(factor, 0.05),
                STEP_HOURS,
                ctx.min_soc,
                ctx.max_soc,
                ctx.charge_kw,
                ctx.discharge_kw,
            )
            run = run_year(pv, load, prices, plans[strategy.name], battery, tolerance)
            years[strategy.name].append(run)
            if ctx.cycle_life is not None and usable_nominal > 0:
                cycles = (run.discharge_kwh / eff_dir) / usable_nominal
                cycle_fade[strategy.name] += _CYCLE_LIFE_FADE * cycles / ctx.cycle_life

    return LifetimeRaw(
        years=years, reference_year=reference_year, start_year=start_year, no_pv_years=no_pv_years
    )
