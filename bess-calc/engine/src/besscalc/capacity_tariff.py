"""Optional capacity-tariff ("effektbetaling") scenario with a peak-shaving overlay.

Danish DSOs have discussed adding a capacity component to household tariffs:
a charge per kW of peak demand (e.g. the monthly max 15-min demand within the
17-21 window). This module is a self-contained, opt-in what-if:

1. `capacity_charge()` prices a grid-import series under a design from
   config/capacity_tariffs.yaml (all designs hypothetical, `TODO verify`).
2. `run_overlay()` re-runs year 1 of a strategy's *existing* dispatch plan
   (simulate.YearPlan) with a peak-shaving overlay on top:
     - a per-slot import cap in measured slots (window hours / months),
     - a reserve: outside the slots that need shaving, normal discharge may not
       draw the battery below the energy still needed for shaving later that
       day, and if the battery holds less than that it tops up (PV surplus
       first, then grid, never pushing a measured slot above the cap),
     - in measured slots above the cap the battery discharges at least the
       excess, whatever the base plan says.
   With no cap (threshold = inf) the overlay reproduces simulate.run_year
   exactly (tested), so the overlay is a pure mask/wrapper on the base plan.
3. The cap is chosen per month (per year for annual designs) by a simple grid
   search over fractions of the no-battery peak, minimising energy cost plus
   capacity charge for that period; "no cap" is always a candidate.

The per-step energy balance invariant of simulate.run_year is enforced here
too (violations raise simulate.EnergyBalanceError).

Only year 1 is simulated (the scenario is an add-on figure, not part of the
payback/NPV); the result block states so in its Danish assumption lines.
"""

from __future__ import annotations

import copy
import math
from dataclasses import dataclass

import numpy as np
import pandas as pd

from .capacity_tariff_models import (
    CapacityTariffResult,
    CapacityTariffStrategyResult,
    load_capacity_tariffs,
)
from .components.battery import GRID, PV, Battery
from .components.consumption import consumption_series
from .components.pv import pv_generation
from .data import STEP_HOURS, DataError, load_defaults, load_spot
from .models import SimulationRequest, SimulationResult
from .prices import PriceSet, build_prices, vat_factor
from .simulate import (
    EnergyBalanceError,
    YearPlan,
    _day_start_indices,
    build_year_plan,
    make_strategies,
)

INF = math.inf
# Candidate caps as fractions of the period's no-battery measured peak.
THRESHOLD_FRACTIONS = (1.0, 0.95, 0.9, 0.85, 0.8, 0.7, 0.6, 0.5, 0.4, 0.3)


# --- tariff design & charge ------------------------------------------------------


def _parse_hours(spec: str) -> frozenset[int]:
    hours: set[int] = set()
    for part in spec.split(","):
        start_s, end_s = part.strip().split("-")
        start, end = int(start_s), int(end_s)
        if not (0 <= start < end <= 24):
            raise DataError(f"Invalid hour range in capacity_tariffs.yaml: {part!r}")
        hours.update(range(start, end))
    return frozenset(hours)


@dataclass(frozen=True)
class CapacityDesign:
    id: str
    name_da: str
    measure: str  # "monthly" | "annual"
    averaging_minutes: int  # 15 | 60
    window_hours: frozenset[int] | None
    months: frozenset[int] | None
    rate_dkk_per_kw: float  # ex VAT; per month (monthly) or per year (annual)

    @classmethod
    def from_config(cls, design_id: str) -> CapacityDesign:
        designs = load_capacity_tariffs()["designs"]
        if design_id not in designs:
            raise DataError(f"Unknown capacity-tariff design {design_id!r}")
        cfg = designs[design_id]
        measure = cfg["measure"]
        averaging = int(cfg["averaging_minutes"])
        if measure not in ("monthly", "annual"):
            raise DataError(f"{design_id}: measure must be 'monthly' or 'annual'")
        if averaging not in (15, 60):
            raise DataError(f"{design_id}: averaging_minutes must be 15 or 60")
        window = cfg.get("window_hours")
        months = cfg.get("months")
        return cls(
            id=design_id,
            name_da=str(cfg["name_da"]),
            measure=measure,
            averaging_minutes=averaging,
            window_hours=_parse_hours(window) if window else None,
            months=frozenset(int(m) for m in months) if months else None,
            rate_dkk_per_kw=float(cfg["rate_dkk_per_kw"]),
        )


def measured_mask(index: pd.DatetimeIndex, design: CapacityDesign) -> np.ndarray:
    """True for slots whose demand counts towards the capacity charge."""
    mask = np.ones(len(index), dtype=bool)
    if design.window_hours is not None:
        mask &= np.isin(index.hour.to_numpy(), list(design.window_hours))
    if design.months is not None:
        mask &= np.isin(index.month.to_numpy(), list(design.months))
    return mask


def demand_kw(import_kwh: np.ndarray, index: pd.DatetimeIndex, design: CapacityDesign) -> np.ndarray:
    """Per-slot demand [kW] averaged over the design's period, broadcast back to slots.

    60-min averages group by UTC hour: Danish local offsets are whole hours,
    so UTC hours coincide with local clock hours and DST needs no special case.
    """
    if design.averaging_minutes == 15:
        return np.asarray(import_kwh, dtype=float) / STEP_HOURS
    return _hourly_demand(import_kwh, hour_groups(index))


def hour_groups(index: pd.DatetimeIndex) -> np.ndarray:
    """Consecutive clock-hour group id per slot (0, 0, 0, 0, 1, ...)."""
    hours = index.tz_convert("UTC").floor("h").asi8
    return np.unique(hours, return_inverse=True)[1]


def _hourly_demand(import_kwh: np.ndarray, groups: np.ndarray) -> np.ndarray:
    groups = groups - groups[0]
    imp = np.asarray(import_kwh, dtype=float)
    sums = np.bincount(groups, weights=imp)
    counts = np.bincount(groups)
    # Average power over the hour = energy / duration; partial hours (data edge)
    # use their actual duration.
    return (sums / (counts * STEP_HOURS))[groups]


@dataclass
class ChargeBreakdown:
    total_dkk: float  # incl. VAT
    peaks_kw: list[float | None]  # measured peak per calendar month (index 0 = Jan)


def capacity_charge(
    import_kwh: np.ndarray,
    index: pd.DatetimeIndex,
    design: CapacityDesign,
    vat: float | None = None,
) -> ChargeBreakdown:
    """Capacity charge [DKK incl. VAT] for a full-year grid-import series."""
    vat = vat_factor() if vat is None else vat
    demand = demand_kw(import_kwh, index, design)
    measured = measured_mask(index, design)
    months = index.month.to_numpy()
    peaks: list[float | None] = []
    for m in range(1, 13):
        sel = measured & (months == m)
        peaks.append(float(demand[sel].max()) if sel.any() else None)
    present = [p for p in peaks if p is not None]
    if not present:
        return ChargeBreakdown(0.0, peaks)
    if design.measure == "monthly":
        total = design.rate_dkk_per_kw * sum(present)
    else:
        total = design.rate_dkk_per_kw * max(present)
    return ChargeBreakdown(total * vat, peaks)


# --- peak-shaving overlay ----------------------------------------------------------


@dataclass
class YearInputs:
    """Year-1 per-slot inputs shared by every overlay run."""

    index: pd.DatetimeIndex
    pv: np.ndarray
    load: np.ndarray
    prices: PriceSet
    measured: np.ndarray  # bool
    day_starts: np.ndarray  # first slot of each local day
    day_of: np.ndarray  # day number per slot
    day_end: np.ndarray  # exclusive end slot of each slot's day
    hour_group: np.ndarray  # clock-hour group id per slot (60-min averaging)

    @property
    def residual(self) -> np.ndarray:
        return np.maximum(self.load - self.pv, 0.0)


def build_year_inputs(
    index: pd.DatetimeIndex,
    pv: np.ndarray,
    load: np.ndarray,
    prices: PriceSet,
    design: CapacityDesign,
) -> YearInputs:
    n = len(index)
    day_starts = _day_start_indices(index)
    day_of = np.zeros(n, dtype=np.int64)
    if len(day_starts) > 1:
        day_of[day_starts[1:]] = 1
    day_of = np.cumsum(day_of)
    ends = np.append(day_starts[1:], n)
    return YearInputs(
        index=index,
        pv=np.asarray(pv, dtype=float),
        load=np.asarray(load, dtype=float),
        prices=prices,
        measured=measured_mask(index, design),
        day_starts=day_starts,
        day_of=day_of,
        day_end=ends[day_of],
        hour_group=hour_groups(index),
    )


@dataclass
class OverlayRun:
    """Results of an overlay run over slots [lo, hi)."""

    cost_dkk: float
    sc_dkk: float
    arb_dkk: float
    tar_dkk: float
    import_kwh: np.ndarray  # per slot in [lo, hi)
    discharge_kwh: np.ndarray  # per slot in [lo, hi)
    available_after_kwh: np.ndarray  # bus-side deliverable energy after each step
    battery: Battery  # battery state after the run


def _need_after(excess: np.ndarray, inputs: YearInputs, lo: int, hi: int) -> np.ndarray:
    """Bus-side energy still needed for shaving from slot t to the end of its day."""
    cs = np.cumsum(excess)
    end_rel = inputs.day_end[lo:hi] - lo - 1
    return cs[end_rel] - cs + excess


def run_overlay(
    inputs: YearInputs,
    plan: YearPlan,
    battery: Battery,
    cap_kwh: np.ndarray,
    lo: int,
    hi: int,
    tolerance_kwh: float,
) -> OverlayRun:
    """Simulate slots [lo, hi) (day-aligned) with the peak-shaving overlay.

    `cap_kwh` is the per-step import cap for slots [lo, hi) (inf = no cap).
    Mutates `battery`. With an all-inf cap this is exactly simulate.run_year.
    """
    if lo not in set(inputs.day_starts.tolist()):
        raise ValueError("overlay segments must start on a day boundary")
    res_arr = inputs.residual[lo:hi]
    measured_arr = inputs.measured[lo:hi] & np.isfinite(cap_kwh)
    excess_arr = np.where(measured_arr, np.maximum(res_arr - np.where(measured_arr, cap_kwh, 0.0), 0.0), 0.0)
    need_arr = _need_after(excess_arr, inputs, lo, hi)

    pv_l = inputs.pv[lo:hi].tolist()
    load_l = inputs.load[lo:hi].tolist()
    buy_l = inputs.prices.buy[lo:hi].tolist()
    sell_l = inputs.prices.sell[lo:hi].tolist()
    spot_c = inputs.prices.spot_component[lo:hi].tolist()
    grid_c = inputs.prices.tariff_tax_component[lo:hi].tolist()
    cap_l = np.where(measured_arr, cap_kwh, INF).tolist()  # caps bind in measured slots only
    excess_l = excess_arr.tolist()
    need_l = need_arr.tolist()
    pv_ok = plan.pv_charge_ok
    grid_ok = plan.grid_charge_ok
    dis_ok = plan.discharge_ok
    budgets = plan.grid_budgets_kwh
    day_starts = plan.day_starts
    n_days = len(day_starts)

    bat_charge = battery.charge
    bat_discharge = battery.discharge
    power_step = battery.power_step_kwh
    eff = battery.efficiency
    rt = eff * eff
    loss_c = 1.0 - eff
    loss_d = 1.0 / eff - 1.0

    m = hi - lo
    imp_out = np.empty(m)
    dis_out = np.empty(m)
    avail_out = np.empty(m)
    cost = sc = arb = tar = 0.0

    day_i = int(inputs.day_of[lo]) - 1
    next_day_at = lo
    grid_budget = 0.0
    for k in range(m):
        t = lo + k
        if t == next_day_at:
            day_i += 1
            grid_budget = budgets[day_i]
            next_day_at = day_starts[day_i + 1] if day_i + 1 < n_days else -1
        lo_ = load_l[k]
        p = pv_l[k]
        diff = p - lo_
        if diff > 0.0:
            pvs = diff
            res = 0.0
        else:
            pvs = 0.0
            res = -diff
        need = need_l[k]
        ex = excess_l[k]
        cap = cap_l[k]
        avail = (battery.soc - battery.soc_min) * eff
        short = need - avail  # > 0: reserve for later shaving is not covered

        c_pv = 0.0
        c_g = 0.0
        d = 0.0
        if pvs > 0.0 and (pv_ok[t] or short > 0.0):
            c_pv = bat_charge(pvs, PV)
            if c_pv > 0.0:
                sc -= c_pv * sell_l[k]
                short -= c_pv * rt
        want = grid_budget if (grid_ok[t] and grid_budget > 0.0) else 0.0
        if short > 0.0 and ex == 0.0 and short / rt > want:
            want = short / rt
        if want > 0.0 and cap != INF:
            want = min(want, max(cap - res, 0.0))
        if want > 0.0:
            c_g = bat_charge(want, GRID, power_step - c_pv)
            if c_g > 0.0:
                grid_budget = max(grid_budget - c_g, 0.0)
                arb -= c_g * spot_c[k]
                tar -= c_g * grid_c[k]
        if res > 0.0 and c_pv == 0.0 and c_g == 0.0:
            base = res - ex if dis_ok[t] else 0.0
            free = avail - need  # deliverable energy beyond the shaving reserve
            if base > free:
                base = max(0.0, free)
            req = ex + base
            if req > 0.0:
                d, pv_frac = bat_discharge(req)
                if d > 0.0:
                    spot_value = d * spot_c[k]
                    sc += spot_value * pv_frac
                    arb += spot_value * (1.0 - pv_frac)
                    tar += d * grid_c[k]

        imp = res + c_g - d
        exp = pvs - c_pv
        cost += imp * buy_l[k] - exp * sell_l[k]

        if c_pv > 0.0 or c_g > 0.0 or d > 0.0:
            c = c_pv + c_g
            step_loss = c * loss_c + d * loss_d
            soc = battery.soc
            if soc < battery.soc_min - tolerance_kwh or soc > battery.soc_max + tolerance_kwh:
                raise EnergyBalanceError(f"SoC {soc:.9f} outside window at step {t}")
            delta_soc = c * eff - d / eff
            err = p + imp - lo_ - exp - step_loss - delta_soc
            if err > tolerance_kwh or err < -tolerance_kwh:
                raise EnergyBalanceError(f"Energy balance violated by {err:.3e} kWh at step {t}")
        imp_out[k] = imp
        dis_out[k] = d
        avail_out[k] = (battery.soc - battery.soc_min) * eff

    return OverlayRun(
        cost_dkk=cost,
        sc_dkk=sc,
        arb_dkk=arb,
        tar_dkk=tar,
        import_kwh=imp_out,
        discharge_kwh=dis_out,
        available_after_kwh=avail_out,
        battery=battery,
    )


def _segments(inputs: YearInputs, design: CapacityDesign) -> list[tuple[int, int]]:
    """Day-aligned slot ranges over which one cap is chosen (months or whole year)."""
    n = len(inputs.index)
    if design.measure == "annual":
        return [(0, n)]
    months = inputs.index.month.to_numpy()
    starts = [0] + [int(i) for i in np.flatnonzero(months[1:] != months[:-1]) + 1] + [n]
    return list(zip(starts[:-1], starts[1:]))


def _period_charge(
    imp: np.ndarray, lo: int, hi: int, inputs: YearInputs, design: CapacityDesign, vat: float
) -> float:
    """Capacity charge attributable to one segment (its own measured peak)."""
    sel = inputs.measured[lo:hi]
    if not sel.any():
        return 0.0
    if design.averaging_minutes == 15:
        demand = imp / STEP_HOURS
    else:
        demand = _hourly_demand(imp, inputs.hour_group[lo:hi])
    return design.rate_dkk_per_kw * float(demand[sel].max()) * vat


@dataclass
class ShavingRun:
    """Full-year outcome of the overlay with the chosen caps."""

    cost_dkk: float
    import_kwh: np.ndarray
    discharge_kwh: np.ndarray
    available_after_kwh: np.ndarray
    cap_kwh: np.ndarray  # per slot, inf where uncapped
    thresholds_kw: list[float | None]  # per calendar month


def optimise_peak_shaving(
    inputs: YearInputs,
    plan: YearPlan,
    battery: Battery,
    design: CapacityDesign,
    tolerance_kwh: float,
    vat: float | None = None,
) -> ShavingRun:
    """Choose the import cap per month (per year for annual designs) by grid
    search, minimising energy cost + capacity charge, and run the overlay."""
    vat = vat_factor() if vat is None else vat
    n = len(inputs.index)
    no_bat_demand = demand_kw(inputs.residual, inputs.index, design)
    imp = np.empty(n)
    dis = np.empty(n)
    avail = np.empty(n)
    caps = np.full(n, INF)
    cost = 0.0

    for lo, hi in _segments(inputs, design):
        sel = inputs.measured[lo:hi]
        candidates = [INF]
        if sel.any():
            peak0 = float(no_bat_demand[lo:hi][sel].max())
            candidates += [peak0 * f for f in THRESHOLD_FRACTIONS if peak0 * f > 0.0]
        best: tuple[float, float, OverlayRun] | None = None
        worse_in_a_row = 0
        for thr_kw in candidates:
            cap = np.full(hi - lo, thr_kw * STEP_HOURS)
            run = run_overlay(inputs, plan, copy.copy(battery), cap, lo, hi, tolerance_kwh)
            charge = _period_charge(run.import_kwh, lo, hi, inputs, design, vat)
            objective = run.cost_dkk + charge
            if best is None or objective < best[0] - 1e-9:
                best = (objective, thr_kw, run)
                worse_in_a_row = 0
            else:
                worse_in_a_row += 1
            if (thr_kw == INF and charge == 0.0) or worse_in_a_row >= 2:
                break  # nothing to shave, or past the (assumed unimodal) optimum
        assert best is not None
        _, thr_kw, run = best
        battery = run.battery
        imp[lo:hi] = run.import_kwh
        dis[lo:hi] = run.discharge_kwh
        avail[lo:hi] = run.available_after_kwh
        caps[lo:hi] = thr_kw * STEP_HOURS
        cost += run.cost_dkk

    months = inputs.index.month.to_numpy()
    thresholds: list[float | None] = []
    for m in range(1, 13):
        sel = (months == m) & inputs.measured
        if not sel.any():
            thresholds.append(None)
            continue
        q = float(caps[sel].max())
        thresholds.append(None if q == INF else q / STEP_HOURS)
    return ShavingRun(
        cost_dkk=cost,
        import_kwh=imp,
        discharge_kwh=dis,
        available_after_kwh=avail,
        cap_kwh=caps,
        thresholds_kw=thresholds,
    )


# --- scenario evaluation -------------------------------------------------------------


def _year1_setup(request: SimulationRequest):
    """Year-1 inputs mirroring simulate.simulate_lifetime (same prices and plans)."""
    defaults = load_defaults()
    start_year = int(defaults["start_year"])
    spot = load_spot(request.site.price_area)
    n = len(spot.index)
    pv = pv_generation(request.pv, n)
    load = consumption_series(request.consumption, n)
    prices = build_prices(spot, request.site, request.scenario.tax_scenario, start_year)
    strategies = make_strategies(defaults, request.battery.roundtrip_efficiency)
    day_starts = _day_start_indices(spot.index)
    plans = {s.name: build_year_plan(prices.buy, pv, load, day_starts, s) for s in strategies}
    return defaults, spot.index, pv, load, prices, plans


def _round_list(values: list[float | None]) -> list[float | None]:
    return [None if v is None else round(v, 3) for v in values]


def evaluate_capacity_tariff(request: SimulationRequest) -> CapacityTariffResult | None:
    """Year-1 capacity-tariff scenario; None when the request does not enable it."""
    cfg = getattr(request, "capacity_tariff", None)
    if cfg is None or not cfg.enabled:
        return None
    design = CapacityDesign.from_config(cfg.design_id)
    defaults, index, pv, load, prices, plans = _year1_setup(request)
    tolerance = float(defaults["energy_balance_tolerance_kwh"])
    vat = vat_factor()
    inputs = build_year_inputs(index, pv, load, prices, design)
    n = len(index)

    no_battery = capacity_charge(inputs.residual, index, design, vat)
    strategies: dict[str, CapacityTariffStrategyResult] = {}
    for name, plan in plans.items():
        base = run_overlay(
            inputs, plan, Battery(request.battery, 1.0, STEP_HOURS), np.full(n, INF), 0, n, tolerance
        )
        base_charge = capacity_charge(base.import_kwh, index, design, vat)
        shaving = optimise_peak_shaving(
            inputs, plan, Battery(request.battery, 1.0, STEP_HOURS), design, tolerance, vat
        )
        shaving_charge = capacity_charge(shaving.import_kwh, index, design, vat)
        lost = shaving.cost_dkk - base.cost_dkk
        cap_savings = no_battery.total_dkk - shaving_charge.total_dkk
        strategies[name] = CapacityTariffStrategyResult(
            charge_without_battery_dkk=no_battery.total_dkk,
            charge_with_battery_dkk=base_charge.total_dkk,
            charge_with_peak_shaving_dkk=shaving_charge.total_dkk,
            peak_shaving_savings_dkk=base_charge.total_dkk - shaving_charge.total_dkk,
            capacity_savings_dkk=cap_savings,
            lost_arbitrage_dkk=lost,
            net_extra_savings_dkk=cap_savings - lost,
            thresholds_kw=_round_list(shaving.thresholds_kw),
            peak_kw_without_battery=_round_list(no_battery.peaks_kw),
            peak_kw_with_peak_shaving=_round_list(shaving_charge.peaks_kw),
        )

    b = strategies["price_optimized"]
    realism = request.scenario.realism_factor
    return CapacityTariffResult(
        design_id=design.id,
        name_da=design.name_da,
        rate_dkk_per_kw=design.rate_dkk_per_kw,
        measure=design.measure,
        strategies=strategies,
        extra_savings_dkk_low=realism * b.capacity_savings_dkk - b.lost_arbitrage_dkk,
        extra_savings_dkk_high=b.net_extra_savings_dkk,
        assumptions=_assumptions(design, realism),
    )


def _assumptions(design: CapacityDesign, realism: float) -> list[str]:
    meta = load_capacity_tariffs().get("meta", {})
    per = "pr. måned" if design.measure == "monthly" else "pr. år"
    avg = "kvarters" if design.averaging_minutes == 15 else "times"
    return [
        (
            f"Effektbetaling er et HYPOTETISK fremtidigt scenarie: '{design.name_da}', "
            f"{design.rate_dkk_per_kw:.0f} kr./kW {per} ekskl. moms, målt som højeste "
            f"{avg}gennemsnit. Ingen netselskaber opkræver i dag effektbetaling af almindelige "
            "husholdninger; design og sats er illustrative"
            + (" (ikke verificeret)." if not meta.get("verified") else ".")
        ),
        (
            "Effektbetaling: batteriet holder en reserve klar til spidslastperioden og begrænser "
            "nettrækket til en grænse, der vælges pr. måned (pr. år ved årlig måling), så "
            "nettobesparelsen bliver størst. Forbruget antages kendt på forhånd; den lave ende "
            f"af intervallet skalerer effektbesparelsen med realismefaktor {realism:.2f}."
        ),
        (
            "Effektbetaling: tabt arbitrage (reserve, ekstra opladning fra nettet og ekstra tab) "
            "er fratrukket. Tallene gælder år 1 og indgår ikke i tilbagebetalingstid og "
            "nutidsværdi."
        ),
    ]


def apply_capacity_tariff(request: SimulationRequest, result: SimulationResult) -> SimulationResult:
    """economics.run_simulation hook: attach the scenario block when requested.

    Returns `result` untouched when the request has no enabled capacity_tariff.
    """
    scenario = evaluate_capacity_tariff(request)
    if scenario is None:
        return result
    return result.model_copy(
        update={
            "capacity_tariff": scenario,
            "assumptions": result.assumptions + scenario.assumptions,
        }
    )
