"""Optional capacity-tariff ("effektbetaling") scenario with a peak-shaving overlay.

Danish DSOs have discussed adding a capacity component to household tariffs:
a charge per kW of peak demand (e.g. the monthly max 15-min demand within the
17-21 window). This module is a self-contained, opt-in what-if:

1. `capacity_charge()` prices a grid-import series under a design from
   config/capacity_tariffs.yaml (all designs hypothetical, `TODO verify`).
2. `run_overlay()` re-runs year 1 of a strategy's *existing* dispatch plan
   (the simulate.DispatchContext built from its YearPlan, including strategy
   B's lookahead reserve/target thresholds) with a peak-shaving overlay on top:
     - a per-slot import cap in measured slots (window hours / months),
     - a reserve: outside the slots that need shaving, normal discharge may not
       draw the battery below the energy still needed for shaving later that
       day, and if the battery holds less than that it tops up (PV surplus
       first, then grid, never pushing a measured slot above the cap),
     - in measured slots above the cap the battery discharges at least the
       excess, whatever the base plan says.
   With no cap (threshold = inf) the overlay reproduces simulate.dispatch_year
   (and hence simulate.run_year) exactly (tested), so the overlay is a pure
   mask/wrapper on the base plan.
3. The cap is chosen per month (per year for annual designs) by a simple grid
   search over fractions of the no-battery peak, minimising energy cost plus
   capacity charge for that period; "no cap" is always a candidate.

The chosen overlay year is accounted by simulate.account_year, so the same
per-step energy balance and SoC invariants are enforced (violations raise
simulate.EnergyBalanceError).

Only year 1 is simulated (the scenario is an add-on figure, not part of the
payback/NPV); the result block states so in its assumption lines (texts.py,
Danish and English).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING

import numpy as np
import pandas as pd

from .capacity_tariff_models import (
    CapacityTariffResult,
    CapacityTariffStrategyResult,
    load_capacity_tariffs,
)
from .components.battery import Battery
from .data import STEP_HOURS, DataError
from .prices import PriceSet, vat_factor
from .simulate import (
    DispatchContext,
    DispatchTrace,
    LifetimeContext,
    YearRun,
    _day_start_indices,
    account_year,
    dispatch_year,
)
from .texts import DEFAULT_LANGUAGE, format_number, normalize_language, text

if TYPE_CHECKING:
    from .models import SimulationRequest, SimulationResult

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
    name_en: str
    measure: str  # "monthly" | "annual"
    averaging_minutes: int  # 15 | 60
    window_hours: frozenset[int] | None
    months: frozenset[int] | None
    rate_dkk_per_kw: float  # ex VAT; per month (monthly) or per year (annual)

    def name(self, language: str = DEFAULT_LANGUAGE) -> str:
        return self.name_en if normalize_language(language) == "en" else self.name_da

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
            name_en=str(cfg.get("name_en") or cfg["name_da"]),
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
    """Year-1 per-slot inputs shared by every overlay run (all strategies)."""

    index: pd.DatetimeIndex
    pv: np.ndarray
    load: np.ndarray
    prices: PriceSet
    measured: np.ndarray  # bool
    day_starts: np.ndarray  # first slot of each local day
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
    day_starts: np.ndarray | None = None,
) -> YearInputs:
    n = len(index)
    if day_starts is None:
        day_starts = _day_start_indices(index)
    day_starts = np.asarray(day_starts, dtype=np.int64)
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
        day_end=ends[day_of],
        hour_group=hour_groups(index),
    )


@dataclass
class BatteryState:
    soc: float
    stored_pv: float
    stored_grid: float

    @classmethod
    def of(cls, battery: Battery) -> BatteryState:
        return cls(battery.soc, battery.stored_pv, battery.stored_grid)


@dataclass
class OverlayRun:
    """Active steps of an overlay run over slots [lo, hi), in the same
    (t, a, b) record form as simulate.dispatch_year, plus per-slot import."""

    t: list[int]
    a: list[float]  # charge step: c_pv (>= 0); discharge step: -delivered
    b: list[float]  # charge step: c_g; discharge step: PV fraction
    end: BatteryState
    import_kwh: np.ndarray  # per slot in [lo, hi)
    cost_dkk: float  # energy cost of [lo, hi) (objective only; see account_year)


def _need_after(excess: np.ndarray, day_end: np.ndarray, lo: int, hi: int) -> np.ndarray:
    """Bus-side energy still needed for shaving from slot t to the end of its day."""
    cs = np.cumsum(excess)
    end_rel = np.minimum(day_end[lo:hi], hi) - lo - 1
    return cs[end_rel] - cs + excess


def run_overlay(
    inputs: YearInputs,
    ctx: DispatchContext,
    battery: Battery,
    state: BatteryState,
    cap_kwh: np.ndarray,
    lo: int,
    hi: int,
) -> OverlayRun:
    """Dispatch slots [lo, hi) (day-aligned) with the peak-shaving overlay on
    top of the strategy's plan (`ctx`, from simulate.build_dispatch_context).

    `cap_kwh` is the per-step import cap for slots [lo, hi) (inf = no cap);
    `battery` supplies the window/efficiency/power parameters and `state` the
    starting SoC and origin buckets. The overlay:
      - holds a reserve: outside the slots that need shaving, normal discharge
        may not take the deliverable energy below what is still needed for
        shaving later that day; if the battery holds less than that it tops
        up (PV surplus first, then grid, never pushing a capped slot above
        the cap),
      - in capped slots above the cap discharges at least the excess.
    With an all-inf cap every overlay term vanishes and the loop performs
    exactly simulate.dispatch_year's float operations in the same order, so
    the records are identical (tested).
    """
    if lo not in set(inputs.day_starts.tolist()):
        raise ValueError("overlay segments must start on a day boundary")
    m = hi - lo
    soc_min = battery.soc_min
    soc_max = battery.soc_max
    eff = battery.efficiency
    rt = eff * eff
    ps = battery.power_step_kwh

    res_seg = ctx.res[lo:hi]
    capped = inputs.measured[lo:hi] & np.isfinite(cap_kwh)
    excess_arr = np.where(
        capped, np.maximum(res_seg - np.where(capped, cap_kwh, 0.0), 0.0), 0.0
    )
    need_l = _need_after(excess_arr, inputs.day_end, lo, hi).tolist()
    excess_l = excess_arr.tolist()
    cap_l = np.where(capped, cap_kwh, INF).tolist()
    res_raw_l = res_seg.tolist()
    pvs_l = np.minimum(ctx.pvs[lo:hi], ps).tolist()
    ps_d = battery.discharge_step_kwh  # advanced-mode hook
    res_l = np.minimum(res_seg, ps_d).tolist()
    pvs_pos = (ctx.pvs[lo:hi] > 0.0).tolist()
    pv_cand = ctx.pv_cand_l
    grid_ok = ctx.grid_ok_l
    dis_cand = ctx.dis_cand_l
    day_of = ctx.day_of_l
    budgets = ctx.budgets
    reserve = ctx.reserve_l
    target = ctx.target_l
    has_reserve = ctx.has_reserve

    soc = state.soc
    spv = state.stored_pv
    sgr = state.stored_grid
    rec_t: list[int] = []
    rec_a: list[float] = []
    rec_b: list[float] = []
    cg_seg = np.zeros(m)
    d_seg = np.zeros(m)
    cpv_seg = np.zeros(m)

    cur_day = -1
    gb = 0.0
    for k in range(m):
        t = lo + k
        day = day_of[t]
        if day != cur_day:
            # dispatch_year resets the budget on the day's first charge slot;
            # the budget is only read in charge slots, so this is equivalent.
            cur_day = day
            gb = budgets[day]
        need = need_l[k]
        ex = excess_l[k]
        short = need - (soc - soc_min) * eff  # > 0: shaving reserve not covered
        c_pv = 0.0
        c_g = 0.0
        if pv_cand[t] or (short > 0.0 and pvs_pos[k]):
            drawn = pvs_l[k]
            headroom = (soc_max - soc) / eff
            if headroom < drawn:
                drawn = headroom
            if drawn > 0.0:
                stored = drawn * eff
                soc += stored
                spv += stored
                c_pv = drawn
                short -= stored * eff
        want = 0.0
        if gb > 0.0 and grid_ok[t]:
            want = (target[t] - (soc - soc_min)) / eff
            if gb < want:
                want = gb
        if short > 0.0 and ex == 0.0 and short / rt > want:
            want = short / rt  # reserve top-up from the grid
        if want > 0.0 and cap_l[k] != INF:
            room = cap_l[k] - res_raw_l[k]
            if room < want:
                want = room if room > 0.0 else 0.0
        if want > 0.0:
            drawn = min(want, ps - c_pv, (soc_max - soc) / eff)
            if drawn > 0.0:
                stored = drawn * eff
                soc += stored
                sgr += stored
                c_g = drawn
                gb -= drawn
                if gb < 0.0:
                    gb = 0.0
        if c_pv > 0.0 or c_g > 0.0:
            rec_t.append(t)
            rec_a.append(c_pv)
            rec_b.append(c_g)
            cpv_seg[k] = c_pv
            cg_seg[k] = c_g
        elif dis_cand[t] or ex > 0.0:
            usable = soc - soc_min
            if ex > 0.0:
                base = res_raw_l[k] - ex if dis_cand[t] else 0.0
            else:
                base = res_l[k]
            if has_reserve:
                spare = (usable - reserve[t]) * eff
                if spare < base:
                    base = spare
            if need > 0.0:
                free = usable * eff - need  # beyond the shaving reserve
                if free < base:
                    base = free
            if base < 0.0:
                base = 0.0
            delivered = ex + base
            if delivered > ps_d:
                delivered = ps_d
            avail = usable * eff
            if avail < delivered:
                delivered = avail
            if delivered > 0.0:
                drawn = delivered / eff
                frac = spv / usable
                soc -= drawn
                spv -= drawn * frac
                sgr -= drawn * (1.0 - frac)
                if spv < 0.0:
                    spv = 0.0
                if sgr < 0.0:
                    sgr = 0.0
                rec_t.append(t)
                rec_a.append(-delivered)
                rec_b.append(frac)
                d_seg[k] = delivered

    imp = res_seg + cg_seg - d_seg
    exp = ctx.pvs[lo:hi] - cpv_seg
    cost = float(imp @ inputs.prices.buy[lo:hi] - exp @ inputs.prices.sell[lo:hi])
    return OverlayRun(
        t=rec_t,
        a=rec_a,
        b=rec_b,
        end=BatteryState(soc, spv, sgr),
        import_kwh=imp,
        cost_dkk=cost,
    )


def trace_from_records(
    rec_t: list[int],
    rec_a: list[float],
    rec_b: list[float],
    start: BatteryState,
    end: BatteryState,
    battery: Battery,
) -> DispatchTrace:
    """DispatchTrace from (t, a, b) records, rebuilt exactly as dispatch_year does."""
    eff = battery.efficiency
    va = np.asarray(rec_a, dtype=float)
    vb = np.asarray(rec_b, dtype=float)
    is_dis = va < 0.0
    d = np.where(is_dis, -va, 0.0)
    c_pv = np.where(is_dis, 0.0, va)
    c_g = np.where(is_dis, 0.0, vb)
    k = len(va)
    inc = np.empty(2 * k + 1)
    inc[0] = start.soc
    inc[1::2] = np.where(is_dis, -(d / eff), c_pv * eff)
    inc[2::2] = np.where(is_dis, 0.0, c_g * eff)
    return DispatchTrace(
        t=np.asarray(rec_t, dtype=np.int64),
        c_pv=c_pv,
        c_g=c_g,
        d=d,
        pv_frac=np.where(is_dis, vb, 0.0),
        soc_after=np.cumsum(inc)[2::2],
        soc_start=start.soc,
        soc_end=end.soc,
        stored_pv_end=end.stored_pv,
        stored_grid_end=end.stored_grid,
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

    trace: DispatchTrace
    year: YearRun  # simulate.account_year of the overlay trace (invariants checked)
    import_kwh: np.ndarray
    cap_kwh: np.ndarray  # per slot, inf where uncapped
    thresholds_kw: list[float | None]  # per calendar month


def optimise_peak_shaving(
    inputs: YearInputs,
    ctx: DispatchContext,
    battery: Battery,
    design: CapacityDesign,
    tolerance_kwh: float,
    vat: float | None = None,
) -> ShavingRun:
    """Choose the import cap per month (per year for annual designs) by grid
    search, minimising energy cost + capacity charge, and run the overlay.
    `battery` is not mutated (it supplies parameters and the start state)."""
    vat = vat_factor() if vat is None else vat
    n = len(inputs.index)
    no_bat_demand = demand_kw(inputs.residual, inputs.index, design)
    imp = np.empty(n)
    caps = np.full(n, INF)
    rec_t: list[int] = []
    rec_a: list[float] = []
    rec_b: list[float] = []
    start = BatteryState.of(battery)
    state = start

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
            run = run_overlay(inputs, ctx, battery, state, cap, lo, hi)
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
        state = run.end
        imp[lo:hi] = run.import_kwh
        caps[lo:hi] = thr_kw * STEP_HOURS
        rec_t += run.t
        rec_a += run.a
        rec_b += run.b

    trace = trace_from_records(rec_t, rec_a, rec_b, start, state, battery)
    year = account_year(
        inputs.pv, inputs.load, inputs.prices, ctx, trace, battery, tolerance_kwh
    )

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
        trace=trace, year=year, import_kwh=imp, cap_kwh=caps, thresholds_kw=thresholds
    )


def import_series(ctx: DispatchContext, trace: DispatchTrace) -> np.ndarray:
    """Per-slot grid import of a dispatched year (as in simulate.account_year)."""
    c_g = np.zeros(ctx.n)
    d = np.zeros(ctx.n)
    c_g[trace.t] = trace.c_g
    d[trace.t] = trace.d
    return ctx.res + c_g - d


# --- scenario evaluation -------------------------------------------------------------


def _round_list(values: list[float | None]) -> list[float | None]:
    return [None if v is None else round(v, 3) for v in values]


def evaluate_capacity_tariff(
    request: SimulationRequest, language: str = DEFAULT_LANGUAGE
) -> CapacityTariffResult | None:
    """Year-1 capacity-tariff scenario; None when the request does not enable it.

    Uses the same year-1 prices, profiles, plans and dispatch contexts as the
    main simulation (simulate.LifetimeContext, memoised); the no-cap baseline
    is simulate.dispatch_year/account_year itself.
    """
    cfg = getattr(request, "capacity_tariff", None)
    if cfg is None or not cfg.enabled:
        return None
    design = CapacityDesign.from_config(cfg.design_id)
    life = LifetimeContext(request.model_copy(update={"capacity_tariff": None}))
    index = life.spot.index
    vat = life.vat
    inputs = build_year_inputs(
        index, life.pv, life.load, life.year1_prices, design, life.day_starts
    )
    price_id = life.price_id(0)

    no_battery = capacity_charge(inputs.residual, index, design, vat)
    strategies: dict[str, CapacityTariffStrategyResult] = {}
    for strategy in life.strategies:
        _, ctx = life.plan_and_context(strategy, price_id)
        battery = Battery(request.battery, 1.0, STEP_HOURS)
        base_trace = dispatch_year(ctx, Battery(request.battery, 1.0, STEP_HOURS))
        base = account_year(
            life.pv, life.load, life.year1_prices, ctx, base_trace, battery, life.tolerance
        )
        base_charge = capacity_charge(import_series(ctx, base_trace), index, design, vat)
        shaving = optimise_peak_shaving(inputs, ctx, battery, design, life.tolerance, vat)
        shaving_charge = capacity_charge(shaving.import_kwh, index, design, vat)
        lost = shaving.year.cost_dkk - base.cost_dkk
        cap_savings = no_battery.total_dkk - shaving_charge.total_dkk
        strategies[strategy.name] = CapacityTariffStrategyResult(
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
        name=design.name(language),
        rate_dkk_per_kw=design.rate_dkk_per_kw,
        measure=design.measure,
        strategies=strategies,
        extra_savings_dkk_low=realism * b.capacity_savings_dkk - b.lost_arbitrage_dkk,
        extra_savings_dkk_high=b.net_extra_savings_dkk,
        assumptions=_assumptions(design, realism, language),
    )


def _assumptions(
    design: CapacityDesign, realism: float, language: str = DEFAULT_LANGUAGE
) -> list[str]:
    meta = load_capacity_tariffs().get("meta", {})
    per = text(language, "ct_per_month" if design.measure == "monthly" else "ct_per_year")
    avg = text(language, "ct_avg_15" if design.averaging_minutes == 15 else "ct_avg_60")
    return [
        text(
            language,
            "ct_hypothetical",
            name=design.name(language),
            rate=format_number(language, design.rate_dkk_per_kw),
            per=per,
            avg=avg,
            verified="" if meta.get("verified") else text(language, "ct_not_verified"),
        ),
        text(language, "ct_overlay", realism=format_number(language, realism, 2)),
        text(language, "ct_year1"),
    ]


def apply_capacity_tariff(
    request: SimulationRequest, result: SimulationResult, language: str = DEFAULT_LANGUAGE
) -> SimulationResult:
    """economics.build_result hook: attach the scenario block when requested.

    Returns `result` untouched when the request has no enabled capacity_tariff.
    """
    scenario = evaluate_capacity_tariff(request, language)
    if scenario is None:
        return result
    return result.model_copy(
        update={
            "capacity_tariff": scenario,
            "assumptions": result.assumptions + scenario.assumptions,
        }
    )
