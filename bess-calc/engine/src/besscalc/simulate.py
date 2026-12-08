"""Main simulation loop: full reference year at 15-min resolution, plus the
lifetime driver that re-runs the year with calendar degradation (SPEC §7).

Energy balance invariant (ported HEMS pattern), checked at runtime on every
step with battery activity and aggregated per year:

    pv + import == load + export + losses + delta_SoC

which is the SPEC §7.1 formulation `pv + import + discharge == load + export
+ charge + losses` with charge/discharge measured on the storage side.
delta_SoC is tracked by the battery recursion, so the check verifies the
battery physics against the cash-flow quantities. Violations raise.

Performance structure (results are bit-identical to the original
step-by-step implementation; `tests/test_parity.py` pins this):

* Dispatch (the SoC recursion) is the only sequential part. It does not
  depend on prices, only on the plan, PV/load and the battery, so it runs
  once per distinct (strategy, capacity factor) and is shared across years
  whose prices differ only by the flat elafgift/Energinet shift.
* The recursion visits only steps where something *can* happen: it jumps
  over slots where the battery is empty and cannot charge, or full and
  cannot discharge (precomputed "next candidate" tables). It records only
  the active steps.
* All cash-flow/energy accounting is vectorised with numpy. Sums that the
  original accumulated left-to-right use `np.cumsum(...)[-1]`, which is the
  same sequential summation, so totals match bit for bit.
* Reference data, year-1 prices, day plans and the candidate tables are
  cached across calls (e.g. the widget's "anbefal" sweep over packages).
"""

# Explicit compare-and-assign in the hot loop is faster than min()/max() calls.
# ruff: noqa: PLR1730, FURB136

from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from functools import lru_cache

import numpy as np
import pandas as pd

from .components.battery import Battery
from .components.consumption import consumption_series
from .components.pv import pv_generation
from .data import STEP_HOURS, data_dir, load_defaults, load_spot
from .dispatch import DispatchStrategy, PriceOptimizedStrategy, SelfConsumptionStrategy
from .engine_options import (  # advanced-mode hook
    CYCLE_LIFE_FADE,
    NO_OPTIONS,
    EngineOptions,
    apply_pv_options,
    composed_load_series,
)
from .models import ConsumptionSpec, PVSpec, SimulationRequest, SiteSpec
from .prices import PriceSet, build_prices, elafgift_for_year, energinet_flat, vat_factor
from .reuse import YearReuse, clear_lifetime_cache  # faster-sizing hook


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
    """Full-year slot permissions plus per-day grid-charge budgets."""

    pv_charge_ok: np.ndarray  # bool per slot
    grid_charge_ok: np.ndarray  # bool per slot
    discharge_ok: np.ndarray  # bool per slot
    day_starts: np.ndarray  # slot index where each local day begins
    grid_budgets_kwh: list[float]  # one per day, bus-side


def build_year_plan(
    buy: np.ndarray,
    pv: np.ndarray,
    load: np.ndarray,
    day_starts: np.ndarray,
    strategy: DispatchStrategy,
) -> YearPlan:
    """Concatenate per-day slot permissions into full-year arrays.

    Buy-price *rankings* within a day are invariant across simulation years
    (elafgift and the Energinet tariff shift the whole year by a constant),
    so one plan per strategy serves the whole lifetime.
    """
    n = len(buy)
    bounds = list(day_starts) + [n]
    pv_ok = np.empty(n, dtype=bool)
    grid_ok = np.empty(n, dtype=bool)
    dis_ok = np.empty(n, dtype=bool)
    budgets: list[float] = []
    for i in range(len(bounds) - 1):
        lo, hi = bounds[i], bounds[i + 1]
        plan = strategy.plan_day(buy[lo:hi], pv[lo:hi], load[lo:hi])
        pv_ok[lo:hi] = plan.pv_charge_ok
        grid_ok[lo:hi] = plan.grid_charge_ok
        dis_ok[lo:hi] = plan.discharge_ok
        budgets.append(float(plan.grid_charge_budget_kwh))
    return YearPlan(
        pv_charge_ok=pv_ok,
        grid_charge_ok=grid_ok,
        discharge_ok=dis_ok,
        day_starts=np.asarray(day_starts, dtype=np.int64),
        grid_budgets_kwh=budgets,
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


def dispatch_year(
    ctx: DispatchContext, battery: Battery, clipped: tuple[list, list] | None = None
) -> DispatchTrace:
    """Sequential SoC recursion. Reproduces Battery.charge/discharge exactly
    (same float operations, same order) on plain Python floats, visiting
    only slots where the battery can act. Mutates `battery` to the end state.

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
    if clipped is not None:  # faster-sizing hook: same lists for every lifetime year
        pvs_l, res_l = clipped
    else:
        pvs_l = np.minimum(ctx.pvs, ps).tolist()
        res_l = np.minimum(ctx.res, battery.discharge_step_kwh).tolist()  # discharge cap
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
                delivered = res_l[tt]
                if avail < delivered:
                    delivered = avail
                if delivered <= 0.0:
                    break  # empty: nothing can happen until the next charge slot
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
            drawn = min(gb, ps - c_pv, (soc_max - soc) / eff)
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
) -> YearRun:
    """Simulate one calendar year for one strategy. Mutates `battery` SoC."""
    ctx = build_dispatch_context(pv, load, plan)
    trace = dispatch_year(ctx, battery)
    return account_year(pv, load, prices, ctx, trace, battery, tolerance_kwh)


def make_strategies(
    defaults: dict | None = None, roundtrip_efficiency: float = 0.92
) -> list[DispatchStrategy]:
    cfg = (defaults or load_defaults()).get("strategy_b", {})
    return [
        SelfConsumptionStrategy(),
        PriceOptimizedStrategy(
            charge_quantile=cfg.get("charge_quantile", 0.25),
            discharge_quantile=cfg.get("discharge_quantile", 0.25),
            no_charge_quantile=cfg.get("no_charge_quantile", 0.75),
            roundtrip_efficiency=roundtrip_efficiency,
        ),
    ]


# --- cached per-call inputs ---------------------------------------------------
#
# Keys are plain hashable values extracted from the request. Cached arrays are
# made read-only so a caller cannot corrupt later simulations. Every key
# includes the spot file's (path, mtime, size) token, so re-ingested reference
# data is picked up without a restart.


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


@lru_cache(maxsize=32)
def _year1_prices(
    price_area: str,
    token: tuple,
    dso: str,
    markup: float,
    tax_scenario: str,
    year: int,
    extra: tuple | None = None,  # advanced-mode hook: EngineOptions.price_extra
) -> PriceSet:
    spot, _, _ = _reference_inputs(price_area, token)
    site = SiteSpec(price_area=price_area, dso=dso, supplier_markup_dkk_kwh=markup)
    if extra is None:
        p = build_prices(spot, site, tax_scenario, year)
    else:
        export_allowed, tariff_rates, spot_factor, tariff_factor = extra
        p = build_prices(
            spot,
            site,
            tax_scenario,
            year,
            tariff_rates=dict(tariff_rates),
            export_allowed=export_allowed,
            spot_factor=spot_factor,
            tariff_factor=tariff_factor,
        )
    for arr in (p.buy, p.sell, p.spot_component, p.tariff_tax_component):
        _frozen(arr)
    return p


@lru_cache(maxsize=32)
def _pv_load(token: tuple, n: int, pv_key: tuple | None, cons_key: tuple):
    pv_spec = None if pv_key is None else PVSpec(kwp=pv_key[0], orientation=pv_key[1])
    pv = pv_generation(pv_spec, n)
    if pv_key is not None and len(pv_key) > 2:  # advanced-mode hook: yield / clipping
        pv = apply_pv_options(pv, *pv_key[2:])
    if len(cons_key) > 2:  # advanced-mode hook: composed household + EV + heat pump
        load = composed_load_series(cons_key[2], n)
    else:
        load = consumption_series(ConsumptionSpec(annual_kwh=cons_key[0], profile=cons_key[1]), n)
    return _frozen(pv), _frozen(load)


# Each entry holds ~5 MB of per-slot lists; 16 covers a PV x battery sweep.
@lru_cache(maxsize=16)
def _plan_and_context(price_key: tuple, pv_key, cons_key, strategy_key: tuple):
    prices = _year1_prices(*price_key)
    _, day_starts, _ = _reference_inputs(price_key[0], price_key[1])
    pv, load = _pv_load(price_key[1], len(prices.buy), pv_key, cons_key)
    strategy = _strategy_from_key(strategy_key)
    plan = build_year_plan(prices.buy, pv, load, day_starts, strategy)
    return plan, build_dispatch_context(pv, load, plan)


def _strategy_key(strategy: DispatchStrategy) -> tuple:
    if isinstance(strategy, PriceOptimizedStrategy):
        return (
            strategy.name,
            strategy.charge_quantile,
            strategy.discharge_quantile,
            strategy.no_charge_quantile,
            strategy.roundtrip_efficiency,
        )
    return (strategy.name,)


def _strategy_from_key(key: tuple) -> DispatchStrategy:
    if key[0] == PriceOptimizedStrategy.name:
        return PriceOptimizedStrategy(*key[1:])
    if key[0] == SelfConsumptionStrategy.name:
        return SelfConsumptionStrategy()
    raise ValueError(f"unknown strategy {key[0]!r}")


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


def clear_caches() -> None:
    """Drop all cached reference inputs/plans (e.g. after re-ingesting data)."""
    for fn in (_reference_inputs, _year1_prices, _pv_load, _plan_and_context):
        fn.cache_clear()
    clear_lifetime_cache()  # faster-sizing hook


def simulate_lifetime(
    request: SimulationRequest, options: EngineOptions | None = None
) -> LifetimeRaw:
    """Simulate year 1 in full detail and re-run every lifetime year with
    linearly degraded capacity and the year-indexed tax timeline.

    `options` (advanced mode, engine_options.py) adds installer knobs on the
    same path; None or a neutral instance gives the regular calculation."""
    opts = NO_OPTIONS if options is None else options  # advanced-mode hook
    defaults = load_defaults()
    tolerance = float(defaults["energy_balance_tolerance_kwh"])
    start_year = int(defaults["start_year"])

    area = request.site.price_area
    token = _reference_token(area)
    _, _, reference_year = _reference_inputs(area, token)
    tax_scenario = request.scenario.tax_scenario
    site_key = (area, token, request.site.dso, float(request.site.supplier_markup_dkk_kwh))
    price_key = (*site_key, tax_scenario, start_year, *opts.price_extra(0))
    pv_key = None if request.pv is None else (float(request.pv.kwp), request.pv.orientation)
    if pv_key is not None:
        pv_key = (*pv_key, *opts.pv_extra())  # advanced-mode hook
    cons_key = (float(request.consumption.annual_kwh), request.consumption.profile)
    if opts.composed_load is not None:  # advanced-mode hook
        cons_key = (*cons_key, opts.composed_load)

    year1_prices = _year1_prices(*price_key)
    n = len(year1_prices.buy)
    pv, load = _pv_load(token, n, pv_key, cons_key)

    vat = vat_factor()
    elafgift_y1 = elafgift_for_year(tax_scenario, start_year)
    energinet_y1 = energinet_flat(start_year)

    strategies = make_strategies(defaults, request.battery.roundtrip_efficiency)
    contexts = {
        s.name: _plan_and_context(price_key, pv_key, cons_key, _strategy_key(s))
        for s in strategies
    }

    spec = request.battery
    deg_rate = spec.calendar_degradation_pct_yr / 100.0
    years: dict[str, list[YearRun]] = {s.name: [] for s in strategies}
    no_pv_years: list[float] = []
    zeros = np.zeros(n)

    # advanced-mode hook: cycle aging per strategy (0 unless opts.cycle_life).
    cycle_fade = {s.name: 0.0 for s in strategies}
    window = (
        spec.depth_of_discharge
        if opts.soc_window is None
        else opts.soc_window[1] - opts.soc_window[0]
    )
    usable_nominal = spec.capacity_kwh * window
    eff_dir = spec.roundtrip_efficiency**0.5

    # Memoised per distinct price set (elafgift/Energinet shift of year 1, or
    # an escalated year) / capacity factor: years that share them have
    # identical inputs, hence identical results.
    prices_by_delta: dict[object, tuple[PriceSet, float, float]] = {}
    trace_by_key: dict[tuple, tuple[DispatchTrace, Battery]] = {}
    run_by_key: dict[tuple, YearRun] = {}
    year_reuse = YearReuse()  # faster-sizing hook (reuse.py)

    for year_offset in range(spec.lifetime_years):
        sim_year = start_year + year_offset
        year_contexts = contexts
        plan_id = None
        if opts.escalating and year_offset > 0:
            # advanced-mode hook: escalated prices are rebuilt and re-planned.
            year_key = (*site_key, tax_scenario, sim_year, *opts.price_extra(year_offset))
            delta: object = ("year", sim_year)
            plan_id = sim_year
            year_contexts = {
                s.name: _plan_and_context(year_key, pv_key, cons_key, _strategy_key(s))
                for s in strategies
            }
            if delta not in prices_by_delta:
                prices = _year1_prices(*year_key)
                prices_by_delta[delta] = (
                    prices,
                    baseline_cost(zeros, load, prices),
                    baseline_cost(pv, load, prices),
                )
        else:
            delta = (
                (elafgift_for_year(tax_scenario, sim_year) - elafgift_y1)
                + (energinet_flat(sim_year) - energinet_y1)
            ) * vat
            if delta not in prices_by_delta:
                if delta == 0.0:
                    prices = year1_prices
                else:
                    prices = PriceSet(
                        buy=year1_prices.buy + delta,
                        sell=year1_prices.sell,
                        spot_component=year1_prices.spot_component,
                        tariff_tax_component=year1_prices.tariff_tax_component + delta,
                    )
                prices_by_delta[delta] = (
                    prices,
                    baseline_cost(zeros, load, prices),
                    baseline_cost(pv, load, prices),
                )
        prices, no_pv_cost, base_cost = prices_by_delta[delta]
        no_pv_years.append(no_pv_cost)
        for strategy in strategies:
            soh = 1.0 - deg_rate * year_offset - cycle_fade[strategy.name]
            if opts.end_of_life is not None and soh < opts.end_of_life:
                # advanced-mode hook: retired battery, no savings this year.
                years[strategy.name].append(retired_year(base_cost))
                continue
            capacity_factor = max(soh, 0.05)
            run_key = (strategy.name, capacity_factor, delta, plan_id)
            run = run_by_key.get(run_key)
            if run is None:
                _, ctx = year_contexts[strategy.name]
                trace_key = (strategy.name, capacity_factor, plan_id)
                if trace_key not in trace_by_key:
                    battery = Battery(
                        spec,
                        capacity_factor,
                        STEP_HOURS,
                        soc_window=opts.soc_window,
                        charge_power_kw=opts.charge_power_kw,
                        discharge_power_kw=opts.discharge_power_kw,
                    )
                    clipped = year_reuse.clipped(ctx, battery)  # faster-sizing hook
                    trace_by_key[trace_key] = (dispatch_year(ctx, battery, clipped), battery)
                trace, battery = trace_by_key[trace_key]
                run = year_reuse.account(  # faster-sizing hook: idle years share one result
                    trace, (strategy.name, delta, plan_id), lambda: account_year(
                        pv, load, prices, ctx, trace, battery, tolerance, baseline_cost_dkk=base_cost
                    )
                )
                run_by_key[run_key] = run
            years[strategy.name].append(dataclasses.replace(run))
            if opts.cycle_life is not None and usable_nominal > 0:  # advanced-mode hook
                cycles = (run.discharge_kwh / eff_dir) / usable_nominal
                cycle_fade[strategy.name] += CYCLE_LIFE_FADE * cycles / opts.cycle_life

    return LifetimeRaw(
        years=years, reference_year=reference_year, start_year=start_year, no_pv_years=no_pv_years
    )
