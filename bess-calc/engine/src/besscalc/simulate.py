"""Main simulation loop: full reference year at 15-min resolution, plus the
lifetime driver that re-runs the year with combined calendar + cycle
degradation, each strategy along its own aging path (SPEC §7).

Energy balance invariant (ported HEMS pattern), checked at runtime on every
step with battery activity and aggregated per year:

    pv + import == load + export + losses + delta_SoC

which is the SPEC §7.1 formulation `pv + import + discharge == load + export
+ charge + losses` with charge/discharge measured on the storage side.
delta_SoC is tracked by the battery recursion, so the check verifies the
battery physics against the cash-flow quantities. Violations raise.

Performance structure (results are bit-identical to the straightforward
step-by-step implementation kept in `tests/reference_loop.py`;
`tests/test_parity.py` pins this):

* Dispatch (the SoC recursion) is the only sequential part. It depends on
  prices only through the plan (strategy B's thresholds use absolute price
  levels), so it runs once per distinct (strategy, plan, capacity factor)
  and is shared across years with identical inputs.
* The recursion visits only steps where something *can* happen: it jumps
  over slots where the battery is empty and cannot charge, or full and
  cannot discharge (precomputed "next candidate" tables). It records only
  the active steps.
* All cash-flow/energy accounting is vectorised with numpy. Sums that the
  original accumulated left-to-right use `np.cumsum(...)[-1]`, which is the
  same sequential summation, so totals match bit for bit.
* Reference data, year-1 prices, day plans and the candidate tables are
  cached across calls (e.g. the widget's "anbefal" sweep over packages and
  the sensitivity cases).
"""

# Explicit compare-and-assign in the hot loop is faster than min()/max() calls.
# ruff: noqa: PLR1730, FURB136

from __future__ import annotations

import dataclasses
from collections import OrderedDict
from dataclasses import dataclass, field
from functools import lru_cache

import numpy as np
import pandas as pd

from .components.battery import Battery
from .components.consumption import consumption_series, evening_peak_kw
from .components.pv import pv_generation
from .data import STEP_HOURS, data_dir, load_defaults, load_spot
from .degradation import AgingPath, equivalent_full_cycles
from .dispatch import DispatchStrategy, PriceOptimizedStrategy, SelfConsumptionStrategy
from .meter_data import series_digest  # meter-data hook
from .models import ConsumptionSpec, PVSpec, SimulationRequest, SiteSpec, TaxScenario
from .prices import PriceSet, build_prices, elafgift_for_year, energinet_flat, vat_factor


class EnergyBalanceError(RuntimeError):
    """The per-step energy balance invariant was violated."""


@dataclass
class YearRun:
    """Raw (unscaled) results of simulating one strategy for one year."""

    cost_dkk: float
    baseline_cost_dkk: float
    savings_self_consumption_dkk: float
    savings_arbitrage_dkk: float
    savings_tariff_avoidance_dkk: float
    import_kwh: float
    export_kwh: float
    charge_kwh: float
    discharge_kwh: float
    losses_kwh: float

    @property
    def savings_total_dkk(self) -> float:
        return self.baseline_cost_dkk - self.cost_dkk


@dataclass
class LifetimeRaw:
    """Raw per-year results for both strategies over the battery lifetime."""

    years: dict[str, list[YearRun]]  # strategy name -> YearRun per year (index 0 = year 1)
    reference_year: int
    start_year: int
    no_pv_years: list[float]  # grid cost with neither PV nor battery, per year (index 0 = year 1)
    aging: dict[str, AgingPath] = field(default_factory=dict)  # strategy name -> SoH path
    evening_peak_kw: float = 0.0  # typical high evening peak of the household load [kW]


def _day_start_indices(index: pd.DatetimeIndex) -> np.ndarray:
    """First slot index of each local day (variable day length across DST)."""
    days = index.normalize()
    return np.unique(days, return_index=True)[1]


def _seq_sum(values: np.ndarray) -> float:
    """Left-to-right float sum (identical to a Python `+=` loop from 0.0).

    np.sum uses pairwise summation, which differs in the last bits; cumsum is
    strictly sequential.
    """
    if len(values) == 0:
        return 0.0
    return float(np.cumsum(values)[-1])


@dataclass
class YearPlan:
    """Full-year slot permissions, per-day grid-charge budgets and per-slot
    SoC thresholds (see DayPlan)."""

    pv_charge_ok: np.ndarray  # bool per slot
    grid_charge_ok: np.ndarray  # bool per slot
    discharge_ok: np.ndarray  # bool per slot
    day_starts: np.ndarray  # slot index where each local day begins
    grid_budgets_kwh: list[float]  # one per day, bus-side
    discharge_reserve_kwh: np.ndarray  # storage-side energy kept back per slot
    grid_charge_target_kwh: np.ndarray  # storage-side grid-charge ceiling per slot


def build_year_plan(
    buy: np.ndarray,
    pv: np.ndarray,
    load: np.ndarray,
    day_starts: np.ndarray,
    strategy: DispatchStrategy,
) -> YearPlan:
    """Concatenate per-day slot permissions and SoC thresholds into
    full-year arrays. Each day sees the next day as lookahead.

    The plan is battery-state independent (thresholds are compared with the
    actual SoC during dispatch), so it is reused across degraded lifetime
    years; it is rebuilt only when the absolute price level changes
    (strategy B's profitability gate), see `simulate_lifetime`.
    """
    n = len(buy)
    bounds = [int(s) for s in day_starts] + [n]
    pv_ok = np.empty(n, dtype=bool)
    grid_ok = np.empty(n, dtype=bool)
    dis_ok = np.empty(n, dtype=bool)
    reserve = np.zeros(n)
    target = np.full(n, np.inf)
    budgets: list[float] = []
    days = []
    for i in range(len(bounds) - 1):
        lo, hi = bounds[i], bounds[i + 1]
        nxt = bounds[i + 2] if i + 2 < len(bounds) else hi
        lookahead = (buy[hi:nxt], pv[hi:nxt], load[hi:nxt])
        days.append((buy[lo:hi], pv[lo:hi], load[lo:hi], lookahead))
    for i, plan in enumerate(strategy.plan_days(days)):
        lo, hi = bounds[i], bounds[i + 1]
        pv_ok[lo:hi] = plan.pv_charge_ok
        grid_ok[lo:hi] = plan.grid_charge_ok
        dis_ok[lo:hi] = plan.discharge_ok
        if plan.discharge_reserve_kwh is not None:
            reserve[lo:hi] = plan.discharge_reserve_kwh
        if plan.grid_charge_target_kwh is not None:
            target[lo:hi] = plan.grid_charge_target_kwh
        budgets.append(float(plan.grid_charge_budget_kwh))
    return YearPlan(
        pv_charge_ok=pv_ok,
        grid_charge_ok=grid_ok,
        discharge_ok=dis_ok,
        day_starts=np.asarray(day_starts, dtype=np.int64),
        grid_budgets_kwh=budgets,
        discharge_reserve_kwh=reserve,
        grid_charge_target_kwh=target,
    )


def _next_true_table(mask: np.ndarray) -> list[int]:
    """table[t] = smallest t' >= t with mask[t'] (n if none); length n + 1."""
    n = len(mask)
    idx = np.where(mask, np.arange(n), n)
    nxt = np.minimum.accumulate(idx[::-1])[::-1]
    return nxt.tolist() + [n]


@dataclass
class DispatchContext:
    """Battery-independent per-slot inputs for the SoC recursion (one per plan)."""

    n: int
    pvs: np.ndarray  # PV surplus [kWh]
    res: np.ndarray  # residual load [kWh]
    pv_cand_l: list[bool]  # pvs > 0 and PV charging allowed
    grid_ok_l: list[bool]
    dis_cand_l: list[bool]  # res > 0 and discharge allowed
    day_of_l: list[int]
    budgets: list[float]
    next_charge: list[int]  # next slot that may charge (PV or grid)
    next_discharge: list[int]  # next slot that may discharge
    charge_cand_l: list[bool]  # slot may charge (PV or grid)
    dis_list: list[int]  # ascending slots that may discharge
    dis_pos: list[int]  # dis_pos[t] = position in dis_list of first slot >= t
    reserve_l: list[float]  # storage-side energy kept back per slot (strategy B)
    target_l: list[float]  # storage-side grid-charge ceiling per slot (strategy B)
    has_reserve: bool  # any reserve > 0 (else the reserve checks are skipped)


def build_dispatch_context(pv: np.ndarray, load: np.ndarray, plan: YearPlan) -> DispatchContext:
    n = len(load)
    diff = pv - load
    pos = diff > 0.0
    pvs = np.where(pos, diff, 0.0)
    res = np.where(pos, 0.0, -diff)
    day_of = np.zeros(n, dtype=np.int64)
    if len(plan.day_starts) > 1:
        day_of[plan.day_starts[1:]] = 1
    day_of = np.cumsum(day_of)  # day index per slot
    # Days whose budget starts at 0 can never grid-charge.
    day_budget_pos = np.asarray(plan.grid_budgets_kwh, dtype=float) > 0.0
    pv_cand = (pvs > 0.0) & plan.pv_charge_ok
    grid_cand = plan.grid_charge_ok & day_budget_pos[day_of]
    dis_cand = (res > 0.0) & plan.discharge_ok
    return DispatchContext(
        n=n,
        pvs=pvs,
        res=res,
        pv_cand_l=pv_cand.tolist(),
        grid_ok_l=plan.grid_charge_ok.tolist(),
        dis_cand_l=dis_cand.tolist(),
        day_of_l=day_of.tolist(),
        budgets=list(plan.grid_budgets_kwh),
        next_charge=_next_true_table(pv_cand | grid_cand),
        next_discharge=_next_true_table(dis_cand),
        charge_cand_l=(pv_cand | grid_cand).tolist(),
        dis_list=np.flatnonzero(dis_cand).tolist(),
        dis_pos=np.concatenate([np.cumsum(dis_cand) - dis_cand, [int(dis_cand.sum())]])
        .astype(np.int64)
        .tolist(),
        reserve_l=plan.discharge_reserve_kwh.tolist(),
        target_l=plan.grid_charge_target_kwh.tolist(),
        has_reserve=bool((plan.discharge_reserve_kwh > 0.0).any()),
    )


@dataclass
class DispatchTrace:
    """Active steps of one year's SoC recursion (all other steps are idle)."""

    t: np.ndarray  # slot indices with battery activity, ascending
    c_pv: np.ndarray  # bus-side PV charge
    c_g: np.ndarray  # bus-side grid charge
    d: np.ndarray  # bus-side delivered discharge
    pv_frac: np.ndarray  # PV-origin share of the discharge
    soc_after: np.ndarray  # SoC after the step
    soc_start: float
    soc_end: float
    stored_pv_end: float
    stored_grid_end: float


def dispatch_year(ctx: DispatchContext, battery: Battery) -> DispatchTrace:
    """Sequential SoC recursion. Reproduces Battery.charge/discharge exactly
    (same float operations, same order) on plain Python floats, visiting
    only slots where the battery can act. Mutates `battery` to the end state.

    Strategy B's per-slot thresholds are applied against the actual SoC:
    grid charging stops at `grid_charge_target_kwh` (usable, storage side),
    and a discharge may only use the stored energy above
    `discharge_reserve_kwh`.

    Per active step it records only (t, a, b): a charge step stores
    (c_pv, c_g) with a >= 0; a discharge step stores (-delivered, pv_frac)
    with a < 0. Everything else is reconstructed vectorised.
    """
    n = ctx.n
    soc0 = soc = battery.soc
    spv = battery.stored_pv
    sgr = battery.stored_grid
    soc_min = battery.soc_min
    soc_max = battery.soc_max
    eff = battery.efficiency
    ps = battery.power_step_kwh

    # min(x, ps, cap) == min(min(x, ps), cap): pre-apply the power cap.
    pvs_l = np.minimum(ctx.pvs, ps).tolist()
    res_l = np.minimum(ctx.res, battery.discharge_step_kwh).tolist()  # advanced-mode hook
    pv_cand = ctx.pv_cand_l
    grid_ok = ctx.grid_ok_l
    dis_cand = ctx.dis_cand_l
    day_of = ctx.day_of_l
    budgets = ctx.budgets
    nxt_c = ctx.next_charge
    nxt_d = ctx.next_discharge
    charge_cand = ctx.charge_cand_l
    dis_list = ctx.dis_list
    dis_pos = ctx.dis_pos
    reserve = ctx.reserve_l
    target = ctx.target_l
    has_reserve = ctx.has_reserve

    rec_t: list[int] = []
    rec_a: list[float] = []
    rec_b: list[float] = []
    put_t = rec_t.append
    put_a = rec_a.append
    put_b = rec_b.append

    cur_day = -1
    gb = 0.0
    # Skip rules: with soc >= soc_max every charge attempt draws 0 (headroom
    # <= 0); with (soc - soc_min) * eff <= 0 every discharge delivers 0. Slots
    # where neither can act leave the state untouched and are jumped over.
    a = nxt_c[0] if soc < soc_max else n
    b = nxt_d[0] if (soc - soc_min) * eff > 0.0 else n
    t = a if a < b else b
    while t < n:
        if not charge_cand[t]:
            # Discharge-only stretch up to the next slot that may charge:
            # tight loop over the discharge candidates in between.
            stop = nxt_c[t]
            for j in range(dis_pos[t], dis_pos[stop]):
                tt = dis_list[j]
                usable = soc - soc_min
                avail = usable * eff
                if avail <= 0.0:
                    break  # empty: nothing can happen until the next charge slot
                delivered = res_l[tt]
                if has_reserve:
                    spare = usable - reserve[tt]
                    if spare <= 0.0:
                        continue  # energy held back for dearer load later
                    spare *= eff
                    if spare < delivered:
                        delivered = spare
                if avail < delivered:
                    delivered = avail
                if delivered <= 0.0:
                    continue
                drawn = delivered / eff
                frac = spv / usable  # usable > 0 since delivered > 0
                soc -= drawn
                spv -= drawn * frac
                sgr -= drawn * (1.0 - frac)
                if spv < 0.0:
                    spv = 0.0
                if sgr < 0.0:
                    sgr = 0.0
                put_t(tt)
                put_a(-delivered)
                put_b(frac)
            t = stop
            continue
        day = day_of[t]
        if day != cur_day:
            cur_day = day
            gb = budgets[day]
        c_pv = 0.0
        c_g = 0.0
        if pv_cand[t]:
            drawn = pvs_l[t]
            headroom = (soc_max - soc) / eff
            if headroom < drawn:
                drawn = headroom
            if drawn > 0.0:
                stored = drawn * eff
                soc += stored
                spv += stored
                c_pv = drawn
        if gb > 0.0 and grid_ok[t]:
            want = (target[t] - (soc - soc_min)) / eff
            if gb < want:
                want = gb
            if want > 0.0:
                drawn = min(want, ps - c_pv, (soc_max - soc) / eff)
                if drawn > 0.0:
                    stored = drawn * eff
                    soc += stored
                    sgr += stored
                    c_g = drawn
                    gb -= drawn
        if c_pv > 0.0 or c_g > 0.0:
            put_t(t)
            put_a(c_pv)
            put_b(c_g)
        elif dis_cand[t]:
            usable = soc - soc_min
            delivered = res_l[t]
            if has_reserve:
                spare = (usable - reserve[t]) * eff
                if spare < delivered:
                    delivered = spare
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
                put_t(t)
                put_a(-delivered)
                put_b(frac)
        t += 1
        if t >= n:
            break
        a = nxt_c[t] if soc < soc_max else n
        b = nxt_d[t] if (soc - soc_min) * eff > 0.0 else n
        t = a if a < b else b

    battery.soc = soc
    battery.stored_pv = spv
    battery.stored_grid = sgr

    va = np.asarray(rec_a, dtype=float)
    vb = np.asarray(rec_b, dtype=float)
    is_dis = va < 0.0
    d = np.where(is_dis, -va, 0.0)
    c_pv_a = np.where(is_dis, 0.0, va)
    c_g_a = np.where(is_dis, 0.0, vb)
    # SoC after each step, rebuilt with the identical sequential additions
    # (soc += c_pv*eff; soc += c_g*eff  |  soc -= d/eff) via cumsum.
    k = len(va)
    inc = np.empty(2 * k + 1)
    inc[0] = soc0
    inc[1::2] = np.where(is_dis, -(d / eff), c_pv_a * eff)
    inc[2::2] = np.where(is_dis, 0.0, c_g_a * eff)
    soc_after = np.cumsum(inc)[2::2]
    return DispatchTrace(
        t=np.asarray(rec_t, dtype=np.int64),
        c_pv=c_pv_a,
        c_g=c_g_a,
        d=d,
        pv_frac=np.where(is_dis, vb, 0.0),
        soc_after=soc_after,
        soc_start=soc0,
        soc_end=soc,
        stored_pv_end=spv,
        stored_grid_end=sgr,
    )


def baseline_cost(pv: np.ndarray, load: np.ndarray, prices: PriceSet) -> float:
    """Grid cost without a battery (same PV), vectorized."""
    net = load - pv
    imp = np.maximum(net, 0.0)
    exp = np.maximum(-net, 0.0)
    # BLAS ddot (multi-threaded for long vectors, slow under CPU contention):
    # simulate_lifetime calls this once per distinct price set, not per run.
    return float(imp @ prices.buy - exp @ prices.sell)


def account_year(
    pv: np.ndarray,
    load: np.ndarray,
    prices: PriceSet,
    ctx: DispatchContext,
    trace: DispatchTrace,
    battery: Battery,
    tolerance_kwh: float,
    baseline_cost_dkk: float | None = None,
) -> YearRun:
    """Vectorised cash-flow/energy accounting and invariant checks for one
    dispatched year. `battery` supplies the window/efficiency parameters."""
    n = ctx.n
    eff = battery.efficiency
    loss_c = 1.0 - eff  # bus->storage loss fraction
    loss_d = 1.0 / eff - 1.0  # storage->bus loss per delivered kWh
    t = trace.t
    c_pv, c_g, d, frac = trace.c_pv, trace.c_g, trace.d, trace.pv_frac

    # Per-slot import/export over the whole year (idle slots: battery = 0).
    c_pv_full = np.zeros(n)
    c_g_full = np.zeros(n)
    d_full = np.zeros(n)
    c_pv_full[t] = c_pv
    c_g_full[t] = c_g
    d_full[t] = d
    imp = ctx.res + c_g_full - d_full
    exp = ctx.pvs - c_pv_full
    cost = _seq_sum(imp * prices.buy - exp * prices.sell)

    # Value decomposition: each accumulator receives at most one term per
    # active slot, in slot order, exactly as the original loop.
    sell_t = prices.sell[t]
    spot_t = prices.spot_component[t]
    grid_t = prices.tariff_tax_component[t]
    is_dis = d > 0.0
    spot_value = d * spot_t
    sc = _seq_sum(np.where(is_dis, spot_value * frac, -(c_pv * sell_t)))
    arb = _seq_sum(np.where(is_dis, spot_value * (1.0 - frac), -(c_g * spot_t)))
    tar = _seq_sum(np.where(is_dis, d * grid_t, -(c_g * grid_t)))

    c = c_pv + c_g
    step_loss = c * loss_c + d * loss_d
    charge_tot = _seq_sum(c)
    discharge_tot = _seq_sum(d)
    losses_tot = _seq_sum(step_loss)

    # Per-step invariants (active slots only, like the original).
    soc = trace.soc_after
    soc_bad = (soc < battery.soc_min - tolerance_kwh) | (soc > battery.soc_max + tolerance_kwh)
    delta_soc = c * eff - d / eff
    err = pv[t] + imp[t] - load[t] - exp[t] - step_loss - delta_soc
    err_bad = (err > tolerance_kwh) | (err < -tolerance_kwh)
    bad = soc_bad | err_bad
    if bad.any():
        k = int(np.argmax(bad))
        if soc_bad[k]:
            raise EnergyBalanceError(f"SoC {soc[k]:.9f} outside window at step {int(t[k])}")
        raise EnergyBalanceError(
            f"Energy balance violated by {err[k]:.3e} kWh at step {int(t[k])}"
        )

    # Year-aggregate consistency between bookkeeping and battery state.
    expected_soc = battery.soc_min + charge_tot * eff - discharge_tot / eff
    if abs(expected_soc - trace.soc_end) > tolerance_kwh * n:
        raise EnergyBalanceError("Year-aggregate SoC bookkeeping diverged from battery state")
    buckets = trace.stored_pv_end + trace.stored_grid_end
    if abs(buckets - (trace.soc_end - battery.soc_min)) > tolerance_kwh * n:
        raise EnergyBalanceError("Battery origin buckets diverged from SoC")

    if baseline_cost_dkk is None:
        baseline_cost_dkk = baseline_cost(pv, load, prices)
    return YearRun(
        cost_dkk=cost,
        baseline_cost_dkk=baseline_cost_dkk,
        savings_self_consumption_dkk=sc,
        savings_arbitrage_dkk=arb,
        savings_tariff_avoidance_dkk=tar,
        import_kwh=_seq_sum(imp),
        export_kwh=_seq_sum(exp),
        charge_kwh=charge_tot,
        discharge_kwh=discharge_tot,
        losses_kwh=losses_tot,
    )


def run_year(
    pv: np.ndarray,
    load: np.ndarray,
    prices: PriceSet,
    plan: YearPlan,
    battery: Battery,
    tolerance_kwh: float,
    trace: list | None = None,  # day-view hook: per-step rows appended when given
) -> YearRun:
    """Simulate one calendar year for one strategy. Mutates `battery` SoC."""
    ctx = build_dispatch_context(pv, load, plan)
    dispatched = dispatch_year(ctx, battery)
    run = account_year(pv, load, prices, ctx, dispatched, battery, tolerance_kwh)
    if trace is not None:  # day-view hook
        trace.extend(map(tuple, slot_series(ctx, dispatched).tolist()))
    return run


def slot_series(ctx: DispatchContext, trace: DispatchTrace) -> np.ndarray:
    """day-view hook: per-slot rows of a dispatched year, shape (n, 5):
    (charge_bus, discharge_bus, grid_import, grid_export, soc after the slot),
    rebuilt from the sparse DispatchTrace exactly as account_year books them."""
    n = ctx.n
    c_pv = np.zeros(n)
    c_g = np.zeros(n)
    d = np.zeros(n)
    c_pv[trace.t] = trace.c_pv
    c_g[trace.t] = trace.c_g
    d[trace.t] = trace.d
    last = np.searchsorted(trace.t, np.arange(n), side="right") - 1
    soc = np.full(n, trace.soc_start)
    has = last >= 0
    soc[has] = trace.soc_after[last[has]]
    return np.column_stack([c_pv + c_g, d, ctx.res + c_g - d, ctx.pvs - c_pv, soc])


def year1_day_samples(request: SimulationRequest, language: str = "da"):
    """day-view hook: sample days of simulation year 1 (both strategies, full
    capacity), from the same memoised plans/contexts as simulate_lifetime."""
    from .day_samples import build_day_samples

    life = LifetimeContext(request)
    price_id = life.price_id(0)
    rows = {}
    for strategy in life.strategies:
        _, ctx = life.plan_and_context(strategy, price_id)
        battery = Battery(request.battery, 1.0, STEP_HOURS)
        rows[strategy.name] = slot_series(ctx, dispatch_year(ctx, battery))
    window = Battery(request.battery, 1.0, STEP_HOURS)
    return build_day_samples(
        life.spot.index,
        life.pv,
        life.load,
        life.year1_prices.buy,
        rows,
        window.soc_min,
        window.soc_max,
        language,
    )


def make_strategies(
    defaults: dict | None = None,
    roundtrip_efficiency: float = 0.92,
    power_kw: float | None = None,
    usable_kwh: float | None = None,
) -> list[DispatchStrategy]:
    cfg = (defaults or load_defaults()).get("strategy_b", {})
    return [
        SelfConsumptionStrategy(),
        PriceOptimizedStrategy(
            no_charge_quantile=cfg.get("no_charge_quantile", 0.75),
            roundtrip_efficiency=roundtrip_efficiency,
            power_kw=power_kw,
            usable_kwh=usable_kwh,
            lookahead_hours=cfg.get("lookahead_hours", 12.0),
        ),
    ]



# --- cached per-call inputs ---------------------------------------------------
#
# Keys are plain hashable values extracted from the request. Cached arrays are
# made read-only so a caller cannot corrupt later simulations. Every key
# includes the reference files' (path, mtime, size) token, so re-ingested
# reference data is picked up without a restart.


def _frozen(arr: np.ndarray) -> np.ndarray:
    arr.setflags(write=False)
    return arr


def _reference_token(price_area: str) -> tuple:
    """Identity of the reference files a simulation reads (path, mtime, size)."""
    token = []
    for name in (
        f"spot_{price_area.lower()}.parquet",
        "pv_profiles.parquet",
        "consumption_profiles.parquet",
    ):
        path = data_dir() / name
        try:
            st = path.stat()
            token.append((str(path), st.st_mtime_ns, st.st_size))
        except OSError:
            token.append((str(path), None, None))
    return tuple(token)


@lru_cache(maxsize=8)
def _reference_inputs(price_area: str, token: tuple):
    spot = load_spot(price_area)
    day_starts = _frozen(_day_start_indices(spot.index))
    return spot, day_starts, int(spot.index[0].year)


@lru_cache(maxsize=64)
def _year_prices(
    price_area: str,
    token: tuple,
    dso: str,
    markup: float,
    tax_scenario: str,
    year: int,
    spot_factor: float = 1.0,
    tariff_factor: float = 1.0,
    site_extra: tuple = (),  # advanced-mode hook: see _site_extra
) -> PriceSet:
    spot, _, _ = _reference_inputs(price_area, token)
    extra = {k: dict(v) if isinstance(v, tuple) else v for k, v in site_extra}
    site = SiteSpec(price_area=price_area, dso=dso, supplier_markup_dkk_kwh=markup, **extra)
    p = build_prices(
        spot, site, tax_scenario, year, spot_factor=spot_factor, tariff_factor=tariff_factor
    )
    for arr in (p.buy, p.sell, p.spot_component, p.tariff_tax_component):
        _frozen(arr)
    return p


def _year1_prices(
    price_area: str, token: tuple, dso: str, markup: float, tax_scenario: str, year: int
) -> PriceSet:
    """Unadjusted prices of the first simulated year (kept for callers/tests)."""
    return _year_prices(price_area, token, dso, markup, tax_scenario, year)


def _shift_prices(base: PriceSet, delta: float) -> PriceSet:
    """Year prices that differ from `base` only by a flat (elafgift/Energinet) shift."""
    if delta == 0.0:
        return base
    return PriceSet(
        buy=base.buy + delta,
        sell=base.sell,
        spot_component=base.spot_component,
        tariff_tax_component=base.tariff_tax_component + delta,
    )


# A price identity fully determines a year's PriceSet:
#   (site_key, tax_scenario, start_year, year1_multipliers, year_key)
# with year_key ("shift", delta) for years whose spot/tariff multipliers equal
# year 1's (prices = year-1 prices + flat shift of the year-indexed elafgift
# and Energinet tariff), else ("full", calendar_year, multipliers).


def _prices_for(price_id: tuple) -> PriceSet:
    site_key, tax_scenario, start_year, mult_y1, year_key = price_id
    site, extra = site_key[:4], site_key[4:]  # advanced-mode hook: site extras
    kw = {"site_extra": extra} if extra else {}
    if year_key[0] == "shift":
        base = _year_prices(*site, tax_scenario, start_year, *mult_y1, **kw)
        return _shift_prices(base, year_key[1])
    _, year, mult = year_key
    return _year_prices(*site, tax_scenario, year, *mult, **kw)


def _site_extra(site: SiteSpec) -> tuple:
    """advanced-mode hook: price-relevant site settings beyond (area, dso,
    markup), as hashable (field, value) pairs; empty for plain requests."""
    extra: list[tuple] = []
    if not site.export_allowed:
        extra.append(("export_allowed", False))
    if site.tariff_rates_dkk_kwh:
        extra.append(("tariff_rates_dkk_kwh", tuple(sorted(site.tariff_rates_dkk_kwh.items()))))
    return tuple(extra)


def _pv_key(pv: PVSpec | None) -> tuple | None:
    """PV cache key: (kwp, orientation) plus the advanced-mode yield/clip
    settings when set (plain requests keep the original 2-tuple)."""
    if pv is None:
        return None
    key: tuple = (float(pv.kwp), pv.orientation)
    if pv.yield_factor is not None or pv.inverter_limit_kw is not None:
        key = (*key, pv.yield_factor, pv.inverter_limit_kw)  # advanced-mode hook
    return key


@lru_cache(maxsize=32)
def _pv_load(token: tuple, n: int, pv_key: tuple | None, cons_key: tuple):
    pv_spec = None
    if pv_key is not None:
        extra = {}
        if len(pv_key) > 2:  # advanced-mode hook: yield factor / inverter limit
            extra = {"yield_factor": pv_key[2], "inverter_limit_kw": pv_key[3]}
        pv_spec = PVSpec(kwp=pv_key[0], orientation=pv_key[1], **extra)
    load = _keyed(cons_key, "load")  # flex-alternatives hook: overriding load
    if load is None:
        load = _frozen(consumption_series(_cons_spec(cons_key), n))
    return _frozen(pv_generation(pv_spec, n)), load


# Household-load cache keys (_pv_load, _plan_and_context, _evening_peak) are
# never keyed on the profile alone: an uploaded series (meter-data hook) or an
# overriding load (flex-alternatives hook) adds a tagged content digest,
# ("series", sha256) or ("load", sha256), and the data is kept here by digest
# so the cached builders can rebuild it. Bounded like those caches.
_KEYED_DATA: OrderedDict[tuple, object] = OrderedDict()
_KEYED_DATA_MAX = 64


def _remember(tag: str, digest: object, data: object) -> tuple:
    key = (tag, digest)
    _KEYED_DATA[key] = data
    _KEYED_DATA.move_to_end(key)
    while len(_KEYED_DATA) > _KEYED_DATA_MAX:
        _KEYED_DATA.popitem(last=False)
    return key


def _cons_key(spec: ConsumptionSpec, load_override: np.ndarray | None = None) -> tuple:
    key = (float(spec.annual_kwh), spec.profile, spec.ev_charging, float(spec.ev_km_per_year))
    if spec.consumption_series is not None:  # meter-data hook
        series = tuple(spec.consumption_series)
        key = (*key, _remember("series", series_digest(series), series))
    advanced = {name: getattr(spec, name) for name in _ADVANCED_CONS_FIELDS}
    advanced = {k: v for k, v in advanced.items() if v is not None}
    if advanced:  # advanced-mode hook: explicit EV / heat-pump components
        items = tuple(sorted(advanced.items()))
        key = (*key, _remember("adv", items, items))  # hashable as is
    if load_override is not None:  # flex-alternatives hook
        load = _frozen(np.array(load_override, dtype=float))
        key = (*key, _remember("load", series_digest(load), load))
    return key


# advanced-mode hook: ConsumptionSpec fields that shape the load
_ADVANCED_CONS_FIELDS = (
    "ev_kwh_per_km",
    "ev_charger_kw",
    "ev_charge_start_hour",
    "ev_charge_end_hour",
    "hp_annual_kwh",
)


def _keyed(cons_key: tuple, tag: str):
    for extra in cons_key[4:]:
        if extra[0] == tag:
            return _KEYED_DATA[extra]
    return None


def _cons_spec(cons_key: tuple) -> ConsumptionSpec:
    annual, profile, ev_charging, ev_km = cons_key[:4]
    series = _keyed(cons_key, "series")  # meter-data hook
    advanced = _keyed(cons_key, "adv") or ()  # advanced-mode hook
    return ConsumptionSpec(
        annual_kwh=annual,
        profile=profile,
        ev_charging=ev_charging,
        ev_km_per_year=ev_km,
        consumption_series=None if series is None else list(series),
        **dict(advanced),
    )


@lru_cache(maxsize=32)
def _evening_peak(price_area: str, token: tuple, cons_key: tuple) -> float:
    spot, _, _ = _reference_inputs(price_area, token)
    _, load = _pv_load(token, len(spot), None, cons_key)
    return evening_peak_kw(load, spot.index, STEP_HOURS)


# Each entry holds ~7 MB of per-slot lists; 32 covers a PV x battery sweep
# with three flat tax/tariff levels (2026, 2027, 2028+), or one request plus
# its sensitivity cases.
@lru_cache(maxsize=32)
def _plan_and_context(price_id: tuple, pv_key, cons_key, strategy_key: tuple):
    prices = _prices_for(price_id)
    site_key = price_id[0]
    _, day_starts, _ = _reference_inputs(site_key[0], site_key[1])
    pv, load = _pv_load(site_key[1], len(prices.buy), pv_key, cons_key)
    strategy = _strategy_from_key(strategy_key)
    plan = build_year_plan(prices.buy, pv, load, day_starts, strategy)
    return plan, build_dispatch_context(pv, load, plan)


def _strategy_key(strategy: DispatchStrategy) -> tuple:
    if isinstance(strategy, PriceOptimizedStrategy):
        return (
            strategy.name,
            strategy.no_charge_quantile,
            strategy.roundtrip_efficiency,
            strategy.power_step_kwh,
            strategy.usable_kwh,
            strategy.lookahead_slots,
        )
    return (strategy.name,)


def _strategy_from_key(key: tuple) -> DispatchStrategy:
    if key[0] == PriceOptimizedStrategy.name:
        # step_hours=1 makes power_kw / lookahead_hours the per-step values.
        return PriceOptimizedStrategy(
            no_charge_quantile=key[1],
            roundtrip_efficiency=key[2],
            power_kw=key[3],
            usable_kwh=key[4],
            step_hours=1.0,
            lookahead_hours=float(key[5]),
        )
    if key[0] == SelfConsumptionStrategy.name:
        return SelfConsumptionStrategy()
    raise ValueError(f"unknown strategy {key[0]!r}")


def _price_independent(strategy: DispatchStrategy) -> bool:
    """Plans that ignore prices are shared across all price levels."""
    return isinstance(strategy, SelfConsumptionStrategy)


def clear_caches() -> None:
    """Drop all cached reference inputs/plans (e.g. after re-ingesting data)."""
    for fn in (_reference_inputs, _year_prices, _pv_load, _plan_and_context, _evening_peak):
        fn.cache_clear()


# --- lifetime driver ----------------------------------------------------------


@dataclass(frozen=True)
class PriceAdjustment:
    """What-if applied on top of the request's scenario (sensitivity cases).

    Factors multiply the spot price and the DSO + Energinet tariffs in every
    lifetime year; `tax_scenario` swaps the elafgift timeline.
    """

    spot_factor: float = 1.0
    tariff_factor: float = 1.0
    tax_scenario: TaxScenario | None = None


NO_ADJUSTMENT = PriceAdjustment()


class LifetimeContext:
    """Per-request inputs shared by all simulated years, plus the per-year
    price, plan and dispatch construction (all memoised). Lets callers such
    as the sensitivity analysis simulate only selected years."""

    def __init__(
        self,
        request: SimulationRequest,
        adjust: PriceAdjustment = NO_ADJUSTMENT,
        load_override: np.ndarray | None = None,  # flex-alternatives hook
    ):
        defaults = load_defaults()
        self.request = request
        self.adjust = adjust
        self.tolerance = float(defaults["energy_balance_tolerance_kwh"])
        self.start_year = int(defaults["start_year"])
        self.tax_scenario: TaxScenario = adjust.tax_scenario or request.scenario.tax_scenario

        area = request.site.price_area
        token = _reference_token(area)
        self.spot, self.day_starts, self.reference_year = _reference_inputs(area, token)
        self._site_key = (
            area,
            token,
            request.site.dso,
            float(request.site.supplier_markup_dkk_kwh),
            *_site_extra(request.site),  # advanced-mode hook (empty for plain requests)
        )
        self._mult_y1 = self.multipliers(0)
        self.pv_key = _pv_key(request.pv)  # advanced-mode hook: yield/clip in the key
        self.cons_key = _cons_key(request.consumption, load_override)

        self.vat = vat_factor()
        self.elafgift_y1 = self.elafgift(0)
        self.flat_y1 = self.flat_rates(0)
        self.year1_prices = self.prices(0)
        self.n = len(self.year1_prices.buy)
        self.pv, self.load = _pv_load(token, self.n, self.pv_key, self.cons_key)
        self._zeros = np.zeros(self.n)

        bat = request.battery
        self.strategies = make_strategies(
            defaults,
            bat.roundtrip_efficiency,
            bat.power_kw,
            bat.capacity_kwh * bat.depth_of_discharge,
        )
        self._strategy_keys = {s.name: _strategy_key(s) for s in self.strategies}
        self.calendar_rate = bat.calendar_degradation_pct_yr / 100.0
        self.cycle_life = bat.cycle_life
        self.end_of_life_soh = bat.end_of_life_soh  # advanced-mode hook

        self._year_costs: dict[tuple, tuple[float, float]] = {}
        self._traces: dict[tuple, tuple[DispatchTrace, Battery]] = {}
        self._runs: dict[tuple, YearRun] = {}

    # -- prices --------------------------------------------------------------

    def multipliers(self, year_offset: int) -> tuple[float, float]:
        """(spot, tariff) multipliers vs the reference year for a lifetime year."""
        sc = self.request.scenario
        return (
            self.adjust.spot_factor * (1.0 + sc.spot_escalation_rate) ** year_offset,
            self.adjust.tariff_factor * (1.0 + sc.tariff_escalation_rate) ** year_offset,
        )

    def elafgift(self, year_offset: int) -> float:
        return elafgift_for_year(self.tax_scenario, self.start_year + year_offset)

    def flat_rates(self, year_offset: int) -> tuple[float, float]:
        """(elafgift, Energinet tariff) of a lifetime year [DKK/kWh ex VAT,
        Energinet unscaled]: the year-indexed flat adders of the buy price."""
        year = self.start_year + year_offset
        return (elafgift_for_year(self.tax_scenario, year), energinet_flat(year))

    def price_id(self, year_offset: int) -> tuple:
        """Hashable identity of a lifetime year's prices (see `_prices_for`)."""
        mult = self.multipliers(year_offset)
        if mult != self._mult_y1:
            year_key = ("full", self.start_year + year_offset, mult)
        else:
            elaf, energinet = self.flat_rates(year_offset)
            flat = (elaf - self.flat_y1[0]) + (energinet - self.flat_y1[1]) * mult[1]
            year_key = ("shift", flat * self.vat)
        return (self._site_key, self.tax_scenario, self.start_year, self._mult_y1, year_key)

    def prices(self, year_offset: int) -> PriceSet:
        return _prices_for(self.price_id(year_offset))

    def _costs(self, price_id: tuple, prices: PriceSet) -> tuple[float, float]:
        """(no-PV-no-battery cost, with-PV-no-battery cost) for a price set."""
        if price_id not in self._year_costs:
            self._year_costs[price_id] = (
                baseline_cost(self._zeros, self.load, prices),
                baseline_cost(self.pv, self.load, prices),
            )
        return self._year_costs[price_id]

    # -- dispatch ------------------------------------------------------------

    def _plan_id(self, strategy: DispatchStrategy, price_id: tuple) -> tuple:
        # Strategy B's plan depends on the absolute price level (profitability
        # gate), so it is keyed by the year's prices; A's plan is shared.
        return self.price_id(0) if _price_independent(strategy) else price_id

    def plan_and_context(
        self, strategy: DispatchStrategy, price_id: tuple
    ) -> tuple[YearPlan, DispatchContext]:
        return _plan_and_context(
            self._plan_id(strategy, price_id),
            self.pv_key,
            self.cons_key,
            self._strategy_keys[strategy.name],
        )

    def _run_strategy(
        self,
        strategy: DispatchStrategy,
        soh: float,
        price_id: tuple,
        prices: PriceSet,
        base_cost: float,
    ) -> YearRun:
        """One strategy, one year, at capacity factor `soh` (memoised)."""
        run_key = (strategy.name, soh, price_id)
        run = self._runs.get(run_key)
        if run is None:
            _, ctx = self.plan_and_context(strategy, price_id)
            trace_key = (strategy.name, soh, self._plan_id(strategy, price_id))
            if trace_key not in self._traces:
                battery = Battery(self.request.battery, soh, STEP_HOURS)
                self._traces[trace_key] = (dispatch_year(ctx, battery), battery)
            trace, battery = self._traces[trace_key]
            run = account_year(
                self.pv,
                self.load,
                prices,
                ctx,
                trace,
                battery,
                self.tolerance,
                baseline_cost_dkk=base_cost,
            )
            self._runs[run_key] = run
        return dataclasses.replace(run)

    def run_year(
        self, year_offset: int, soh: dict[str, float]
    ) -> tuple[dict[str, YearRun], float]:
        """Simulate both strategies for one lifetime year (0 = year 1), each
        at its own state of health (`soh`: strategy name -> capacity factor).

        Returns per-strategy results and the no-PV, no-battery grid cost.
        """
        price_id = self.price_id(year_offset)
        prices = _prices_for(price_id)
        no_pv_cost, base_cost = self._costs(price_id, prices)
        runs = {
            s.name: (
                retired_year(base_cost)  # advanced-mode hook: below end of life
                if self.end_of_life_soh is not None and soh[s.name] < self.end_of_life_soh
                else self._run_strategy(s, soh[s.name], price_id, prices, base_cost)
            )
            for s in self.strategies
        }
        return runs, no_pv_cost

    def evening_peak_kw(self) -> float:
        """Typical high evening peak of the household load [kW] (cached)."""
        return _evening_peak(self._site_key[0], self._site_key[1], self.cons_key)

    def cycles(self, run: YearRun, soh: float) -> float:
        """Equivalent full cycles of a year run at the given state of health."""
        battery = Battery(self.request.battery, soh, STEP_HOURS)
        usable = battery.soc_max - battery.soc_min
        return equivalent_full_cycles(run.discharge_kwh / battery.efficiency, usable)


def retired_year(baseline_cost_dkk: float) -> YearRun:
    """advanced-mode hook: a year after end of life (battery idle, no savings)."""
    return YearRun(
        cost_dkk=baseline_cost_dkk,
        baseline_cost_dkk=baseline_cost_dkk,
        savings_self_consumption_dkk=0.0,
        savings_arbitrage_dkk=0.0,
        savings_tariff_avoidance_dkk=0.0,
        import_kwh=0.0,
        export_kwh=0.0,
        charge_kwh=0.0,
        discharge_kwh=0.0,
        losses_kwh=0.0,
    )


def simulate_lifetime(
    request: SimulationRequest,
    adjust: PriceAdjustment = NO_ADJUSTMENT,
    load_override: np.ndarray | None = None,  # flex-alternatives hook
) -> LifetimeRaw:
    """Simulate year 1 in full detail and re-run every lifetime year with the
    year-indexed tax timeline, optional spot/tariff escalation and degraded
    capacity.

    Each strategy ages along its own path: the year's discharge throughput
    (storage side) sets its equivalent full cycles, which together with the
    calendar rate determine next year's capacity."""
    ctx = LifetimeContext(request, adjust, load_override)
    years: dict[str, list[YearRun]] = {s.name: [] for s in ctx.strategies}
    aging = {s.name: AgingPath.start() for s in ctx.strategies}
    no_pv_years: list[float] = []
    for year_offset in range(request.battery.lifetime_years):
        soh = {name: path.soh[-1] for name, path in aging.items()}
        runs, no_pv_cost = ctx.run_year(year_offset, soh)
        no_pv_years.append(no_pv_cost)
        for name, run in runs.items():
            years[name].append(run)
            efc = ctx.cycles(run, soh[name])
            aging[name].advance(efc, ctx.calendar_rate, ctx.cycle_life)
    return LifetimeRaw(
        years=years,
        reference_year=ctx.reference_year,
        start_year=ctx.start_year,
        no_pv_years=no_pv_years,
        aging=aging,
        evening_peak_kw=ctx.evening_peak_kw(),
    )
