"""Strategy C — optimised dispatch ("Optimal styring (beta)").

Ported from claude/feature-optimal-dispatch (see docs/dispatch-optimization.md
there for the research notes). Exact dynamic programming over a discretised
state of charge, exploiting the convex structure of the problem so that each
DP step is a handful of vectorised numpy operations.

Problem per 15-min step t (storage-side SoC change ``delta``; bus-side charge
``c = delta / eta`` or delivered discharge ``d = -delta * eta``):

    minimise  sum_t  buy_t * import_t - sell_t * export_t + wear * d_t
    s.t.      soc_min <= soc_t <= soc_max,  c_t, d_t <= power * step_hours
              d_t <= residual load_t          (no battery-to-grid export, SPEC §7.2)
              grid charging only once the PV surplus is fully absorbed
              charge and discharge never in the same step (single ``delta``)

As a function of ``delta`` the stage cost is piecewise linear with slopes

    (buy - wear) * eta   discharge to cover residual load      (delta < 0)
    sell / eta           store PV surplus (lost export revenue) (0 < delta <= eta*surplus)
    buy / eta            charge from the grid                   (beyond the surplus)

which is convex whenever buy >= 0 and sell <= buy. With a convex cost-to-go
V_{t+1} (piecewise linear between grid nodes) the optimal decision is a
*target-level policy*: for each slope sigma the target y = argmin_y sigma*y +
V_{t+1}(y) is a grid node, and the optimal delta clips the distance to those
targets into the segment bounds. Rare non-convex steps (negative buy price
while there is residual load) are handled by comparing the discharge-only and
charge-only optima.

Information realism (MPC): one problem per day, solved at 13:00 when the next
day's day-ahead prices are published, with horizon to the end of the next day
(11-35 h) and *forecast* PV/load. All daily problems are independent, so the
backward passes are batched over days (rows). The resulting targets are then
executed against the *actual* PV/load, settled with the engine's Battery
physics and booked by simulate.account_year, exactly like strategies A and B′.

Forecasts: load = mean of the same slot 2..(1+N) days back; PV = actual PV x
a seeded multiplicative error (day-level sigma + hour-level sigma). The error
factor is computed once per reference-year length (``pv_forecast_factor``)
and shipped to the browser port as data, so both engines use identical noise.

Every operation is float64 and element-wise in a fixed order (argmin = first
minimum, the quantile is an explicit sort + linear interpolation), so the
browser port (standalone/engine.js) reproduces the targets bit for bit.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from functools import lru_cache
from types import SimpleNamespace

import numpy as np
import pandas as pd

from ..components.battery import GRID, PV, Battery

NAME = "optimal"
LABEL_DA = "Optimal styring (beta)"

_EPS = 1e-9
WINDOW_PENALTY = 100.0  # DKK per storage-side kWh outside a reserved SoC window (ancillary)


@dataclass(frozen=True)
class OptimalConfig:
    """Tuning of strategy C. Defaults live in config/optimal_dispatch.yaml."""

    soc_levels: int = 61  # DP grid nodes over the usable SoC window
    # Wear penalty per kWh discharged (bus side). None = the value-based marginal
    # wear cost computed per request (wear.py); a number fixes it.
    wear_cost_dkk_kwh: float | None = None
    decision_hour: int = 13  # local hour when next-day day-ahead prices are known
    terminal_value_quantile: float = (
        0.25  # stored energy at horizon end valued at this buy quantile
    )
    load_forecast_days: int = 7  # load forecast = mean of same slot 2..(1+N) days earlier
    pv_forecast_sigma_day: float = 0.30  # day-level relative PV forecast error (std)
    pv_forecast_sigma_hour: float = 0.15  # hour-level relative PV forecast error (std)
    forecast_seed: int = 20260613
    realism_factor: float = 0.95  # headline = A + realism * (C - A)
    lifetime_sampling: bool = True  # exact years at price-regime edges, linear in between
    perfect_extra_days: int = 2  # look-ahead of the perfect-foresight reference (tests/bench)

    @classmethod
    def from_dict(cls, cfg: dict | None) -> OptimalConfig:
        cfg = cfg or {}
        known = set(cls.__dataclass_fields__)
        return cls(**{k: v for k, v in cfg.items() if k in known})


@dataclass
class BatteryParams:
    soc_min: float
    soc_max: float
    eta: float  # per-direction efficiency
    power_step_kwh: float  # bus-side charge cap per step
    discharge_step_kwh: float  # bus-side discharge cap per step

    @classmethod
    def from_battery(cls, battery: Battery) -> BatteryParams:
        """The engine Battery's window, efficiency and power caps."""
        return cls(
            battery.soc_min,
            battery.soc_max,
            battery.efficiency,
            battery.power_step_kwh,
            battery.discharge_step_kwh,
        )


@dataclass
class Targets:
    """Per-step SoC targets (storage side) of the target-level policy."""

    y_dis: np.ndarray  # discharge to cover load down to this level
    y_pv: np.ndarray  # store PV surplus up to this level
    y_grid: np.ndarray  # charge from the grid up to this level


# --------------------------------------------------------------------------- core DP


def solve_batched(
    buy: np.ndarray,
    sell: np.ndarray,
    res: np.ndarray,
    sur: np.ndarray,
    valid: np.ndarray,
    terminal_value: np.ndarray,
    bp: BatteryParams,
    levels: int,
    wear: float,
    limits: tuple | None = None,
) -> tuple[Targets, np.ndarray]:
    """Backward DP for R independent problems of (padded) horizon H.

    ``limits`` (ancillary hook, optional): (charge cap, discharge cap, SoC
    floor, SoC ceiling) arrays (R, H) per step; the SoC bounds apply to the
    state after the step as a linear penalty (ancillary_sim.WINDOW_PENALTY).

    All arrays are (R, H); padded steps (``valid`` False) must be at the start
    (problems right-aligned so they share the terminal step). ``terminal_value``
    (R,) is the value per storage-side kWh above soc_min at the horizon end.
    Returns the per-step targets (R, H) and the value function at step 0 (R, K),
    measured relative to the no-battery cost (constant per step, so dropped).
    """
    R, H = buy.shape
    K = max(int(levels), 2)
    span = bp.soc_max - bp.soc_min
    dE = span / (K - 1) if span > 0 else 1.0
    inv_dE = 1.0 / dE
    y = bp.soc_min + dE * np.arange(K)  # (K,)
    eta, P, Pd = bp.eta, bp.power_step_kwh, bp.discharge_step_kwh
    V = -terminal_value[:, None] * (y[None, :] - bp.soc_min)  # (R, K)

    y_dis = np.empty((R, H))
    y_pv = np.empty((R, H))
    y_grid = np.empty((R, H))
    s = y[None, :]
    y_rev = y[::-1]
    flat_off = (np.arange(R) * K)[:, None]
    soc_min = bp.soc_min

    def interp(Vflat, pos):
        u = (pos - soc_min) * inv_dE
        np.clip(u, 0.0, K - 1, out=u)
        i0 = u.astype(np.int64)
        np.minimum(i0, K - 2, out=i0)
        w = u - i0
        i0 += flat_off
        v0 = Vflat[i0]
        return v0 + w * (Vflat[i0 + 1] - v0)

    hi = eta * P
    for h in range(H - 1, -1, -1):
        b = buy[:, h]
        r_ = res[:, h]
        su = sur[:, h]
        V_plain = V
        if limits is not None:  # ancillary hook: per-step caps, penalised SoC window
            P, Pd = limits[0][:, h], limits[1][:, h]
            hi = (eta * P)[:, None]
            pen = np.maximum(limits[2][:, h][:, None] - s, 0.0)
            pen += np.maximum(s - limits[3][:, h][:, None], 0.0)
            V = V + WINDOW_PENALTY * pen
        sl = np.minimum(sell[:, h], b)  # keep the charge side convex (sell <= buy)
        sig_g = b / eta
        sig_pv = sl / eta
        sig_d = (b - wear) * eta
        # Targets: argmin over grid nodes of sigma*y + V(y). Ties: least activity
        # (discharge: highest node, charging: lowest node).
        yd = y[K - 1 - np.argmin(sig_d[:, None] * y_rev + V[:, ::-1], axis=1)]
        yp = y[np.argmin(sig_pv[:, None] * y + V, axis=1)]
        yg = y[np.argmin(sig_g[:, None] * y + V, axis=1)]
        y_dis[:, h], y_pv[:, h], y_grid[:, h] = yd, yp, yg

        lo = (-np.minimum(Pd, r_) / eta)[:, None]
        a2 = (eta * np.minimum(su, P))[:, None]
        dd = np.minimum(np.maximum(yd[:, None] - s, lo), 0.0)
        dp = np.minimum(np.maximum(yp[:, None] - s, 0.0), a2)
        dg = np.minimum(np.maximum(yg[:, None] - s, a2), hi) - a2
        Vflat = V.ravel()
        # Stage costs relative to the no-battery cost of the step (common to both).
        cost_d = sig_d[:, None] * dd + interp(Vflat, s + dd)
        cost_c = (sig_pv[:, None] * dp + sig_g[:, None] * dg) + interp(Vflat, (s + dp) + dg)
        V_new = np.minimum(cost_d, cost_c)
        vh = valid[:, h]
        if not vh.all():
            V_new = np.where(vh[:, None], V_new, V_plain)
        V = V_new
    return Targets(y_dis, y_pv, y_grid), V


def solve_full_horizon(
    buy, sell, pv, load, bp: BatteryParams, levels: int, wear: float
) -> tuple[Targets, np.ndarray]:
    """Exact perfect-foresight DP over the whole series (single problem)."""
    net = np.asarray(load, dtype=float) - np.asarray(pv, dtype=float)
    res = np.maximum(net, 0.0)[None, :]
    sur = np.maximum(-net, 0.0)[None, :]

    def one(a):
        return np.asarray(a, dtype=float)[None, :]

    targets, V0 = solve_batched(
        one(buy), one(sell), res, sur, np.ones_like(res, dtype=bool), np.zeros(1), bp, levels, wear
    )
    return Targets(targets.y_dis[0], targets.y_pv[0], targets.y_grid[0]), V0[0]


# --------------------------------------------------------------------- rolling horizon


def decision_points(index: pd.DatetimeIndex, decision_hour: int) -> tuple[np.ndarray, np.ndarray]:
    """Slot indices of each local day's start and of each day's decision time
    (first slot of the day at or after `decision_hour`; the day's end if none)."""
    days = index.normalize()
    day_starts = np.unique(days, return_index=True)[1]
    hours = index.hour.to_numpy()
    decisions = []
    bounds = list(day_starts) + [len(index)]
    for i in range(len(day_starts)):
        lo, hi = bounds[i], bounds[i + 1]
        hits = np.nonzero(hours[lo:hi] >= decision_hour)[0]
        decisions.append(lo + int(hits[0]) if len(hits) else hi)
    return day_starts.astype(np.int64), np.asarray(decisions, dtype=np.int64)


def lower_quantile_price(values: np.ndarray, q: float) -> float:
    """Linear-interpolation quantile of `values` (numpy's default method),
    written out so the browser port computes the identical float."""
    v = np.sort(values)
    pos = q * (len(v) - 1)
    lo = int(math.floor(pos))
    hi = min(lo + 1, len(v) - 1)
    frac = pos - lo
    return float(v[lo] + (v[hi] - v[lo]) * frac)


def rolling_targets(
    day_starts: np.ndarray,
    decisions: np.ndarray,
    buy: np.ndarray,
    sell: np.ndarray,
    pv_fc: np.ndarray,
    load_fc: np.ndarray,
    bp: BatteryParams,
    cfg: OptimalConfig,
    extra_days: int = 0,
    wear: float | None = None,  # wear-cost hook: per-request value (wear.py)
    limits=None,  # ancillary hook: ancillary_sim.SlotLimits of a reserved battery
) -> Targets:
    """Targets for the whole year from daily re-optimisation (MPC).

    Problem 0 starts at slot 0 (prices of day 1 known since the day before);
    problem j>0 starts at day j-1's decision time. Each problem's horizon ends
    at the end of the day after its decision day (+ ``extra_days``), truncated
    at the end of the series. Problem j's targets are executed until problem
    j+1 starts.
    """
    n = len(buy)
    day_ends = np.append(day_starts[1:], n)
    nd = len(day_starts)
    starts = [0] + [int(decisions[d]) for d in range(nd - 1)]
    ends = [int(day_ends[min(extra_days, nd - 1)])]
    ends += [int(day_ends[min(d + 1 + extra_days, nd - 1)]) for d in range(nd - 1)]
    exec_end = starts[1:] + [n]
    R = len(starts)
    H = max(e - s for s, e in zip(starts, ends))

    net = load_fc - pv_fc
    res_all = np.maximum(net, 0.0)
    sur_all = np.maximum(-net, 0.0)

    # Right-aligned gather: column h of row r maps to slot ends[r] - H + h.
    ends_a = np.asarray(ends)
    starts_a = np.asarray(starts)
    cols = ends_a[:, None] - H + np.arange(H)[None, :]
    valid = cols >= starts_a[:, None]
    idx = np.clip(cols, 0, n - 1)
    B, S, Rr, Su = buy[idx], sell[idx], res_all[idx], sur_all[idx]

    # Terminal value: stored energy at horizon end worth a low quantile of the
    # horizon's buy prices (it can displace later imports), net of discharge
    # loss and of the wear its later discharge costs (else wear would push
    # energy into the horizon end). At the end of the year leftover energy is
    # not credited (as A/B′).
    if wear is None:
        wear = cfg.wear_cost_dkk_kwh or 0.0
    q = cfg.terminal_value_quantile
    tv = np.zeros(R)
    if q > 0:
        for r in range(R):
            if ends[r] < n:
                tv[r] = max(lower_quantile_price(buy[starts[r] : ends[r]], q) - wear, 0.0) * bp.eta

    lim = None
    if limits is not None:  # ancillary hook: gathered like the prices
        lim = (
            limits.charge_step[idx],
            limits.discharge_step[idx],
            limits.soc_lo[idx],
            limits.soc_hi[idx],
        )
    tg, _ = solve_batched(B, S, Rr, Su, valid, tv, bp, cfg.soc_levels, wear, limits=lim)
    y_dis = np.empty(n)
    y_pv = np.empty(n)
    y_grid = np.empty(n)
    for r in range(R):
        a, e = starts[r], exec_end[r]
        off = H - (ends[r] - a)
        y_dis[a:e] = tg.y_dis[r, off : off + e - a]
        y_pv[a:e] = tg.y_pv[r, off : off + e - a]
        y_grid[a:e] = tg.y_grid[r, off : off + e - a]
    return Targets(y_dis, y_pv, y_grid)


# --------------------------------------------------------------------------- forecasts


def load_forecast(load: np.ndarray, days: int, steps_per_day: int = 96) -> np.ndarray:
    """Seasonal-naive load forecast: mean of the same slot 2..(1+days) days back.

    Lags start at 2 days so every value is observable at the latest decision
    time that uses it (13:00 the day before, horizon up to 35 h). The reference
    year is treated as cyclic for the first days of January.
    """
    acc = np.zeros_like(load)
    for k in range(2, 2 + max(days, 1)):
        acc += np.roll(load, k * steps_per_day)
    return acc / max(days, 1)


@lru_cache(maxsize=8)
def _pv_forecast_factor_cached(
    n: int, seed: int, sigma_day: float, sigma_hour: float, steps_per_day: int
) -> np.ndarray:
    rng = np.random.default_rng(seed)
    n_days = -(-n // steps_per_day)
    e_day = np.repeat(rng.normal(0.0, sigma_day, n_days), steps_per_day)[:n]
    n_hours = -(-n // 4)
    e_hour = np.repeat(rng.normal(0.0, sigma_hour, n_hours), 4)[:n]
    factor = np.maximum(1.0 + e_day + e_hour, 0.0)
    factor.setflags(write=False)
    return factor


def pv_forecast_factor(n: int, cfg: OptimalConfig, steps_per_day: int = 96) -> np.ndarray:
    """Seeded multiplicative PV forecast error (day-level weather error +
    hour-level shape error), >= 0. Deterministic; depends only on the series
    length and the config, so standalone/build.py exports it as data."""
    return _pv_forecast_factor_cached(
        n, cfg.forecast_seed, cfg.pv_forecast_sigma_day, cfg.pv_forecast_sigma_hour, steps_per_day
    )


def pv_forecast(pv: np.ndarray, cfg: OptimalConfig) -> np.ndarray:
    """Day-ahead PV forecast proxy: actual PV x the seeded error factor."""
    if not pv.any():
        return pv.copy()
    return pv * pv_forecast_factor(len(pv), cfg)


# --------------------------------------------------------------------------- settlement


def settle_year(
    pv: np.ndarray,
    load: np.ndarray,
    prices,
    targets: Targets,
    battery: Battery,
    tolerance_kwh: float,
    baseline_cost_dkk: float,
    co2_g_per_kwh=None,  # co2 hook
    limits=None,  # ancillary hook
    on_trace=None,  # operation-chart hook: called with the year's DispatchTrace
):
    """Execute the target policy against actual PV/load and book the year.

    Physics are the engine's own: every charge/discharge goes through
    ``Battery.charge`` / ``Battery.discharge`` (SoC window, per-direction
    efficiency, charge and discharge power caps, PV/grid origin buckets), and
    the year is booked by ``simulate.account_year`` -- the same cash-flow,
    decomposition and energy-balance checks as strategies A and B′.
    """
    from ..simulate import DispatchTrace, EnergyBalanceError, account_year

    n = len(load)
    diff = pv - load
    pos = diff > 0.0
    pvs = np.where(pos, diff, 0.0)  # as simulate.build_dispatch_context
    res = np.where(pos, 0.0, -diff)
    pvs_l, res_l = pvs.tolist(), res.tolist()
    buy_l = np.asarray(prices.buy, dtype=float).tolist()
    bat_charge, bat_discharge = battery.charge, battery.discharge
    P = battery.power_step_kwh
    Pd = battery.discharge_step_kwh
    eff = battery.efficiency
    hi = eff * P
    if limits is None:
        yd_l, yp_l, yg_l = targets.y_dis.tolist(), targets.y_pv.tolist(), targets.y_grid.tolist()
        P_l = Pd_l = None
    else:  # ancillary hook: targets kept inside the reserved window, per-step caps
        yd_l = np.maximum(targets.y_dis, limits.soc_lo).tolist()
        yp_l = np.minimum(targets.y_pv, limits.soc_hi).tolist()
        yg_l = np.minimum(np.maximum(targets.y_grid, limits.soc_lo), limits.soc_hi).tolist()
        P_l = limits.charge_step.tolist()
        Pd_l = limits.discharge_step.tolist()
    soc_start = battery.soc
    act_t: list[int] = []
    act_cpv: list[float] = []
    act_cg: list[float] = []
    act_d: list[float] = []
    act_frac: list[float] = []
    act_soc: list[float] = []

    for t in range(n):
        pvs_t, res_t = pvs_l[t], res_l[t]
        s = battery.soc
        if P_l is not None:  # ancillary hook
            P, Pd = P_l[t], Pd_l[t]
            hi = eff * P
        # Target-level policy (see module docstring).
        dd = yd_l[t] - s
        lo = -min(Pd, res_t) / eff
        dd = 0.0 if dd > 0.0 else max(dd, lo)
        a2 = eff * min(pvs_t, P)
        dp = yp_l[t] - s
        dp = 0.0 if dp < 0.0 else min(dp, a2)
        dg = yg_l[t] - s
        dg = (a2 if dg < a2 else min(dg, hi)) - a2
        dc = dp + dg
        if dd < -_EPS and dc > _EPS:  # non-convex step (negative buy price)
            if buy_l[t] < 0.0:
                dd = 0.0
            else:
                dc = 0.0

        c_pv = c_g = d = frac = 0.0
        if dc > _EPS:
            want = dc / eff
            want_pv = min(pvs_t, want)
            if want_pv > 0.0:
                c_pv = bat_charge(want_pv, PV, P)
            want_g = want - want_pv
            if want_g > _EPS:
                c_g = bat_charge(want_g, GRID, P - c_pv)
        elif dd < -_EPS and res_t > 0.0:
            d, frac = bat_discharge(min(-dd * eff, res_t, Pd))
        if c_pv > 0.0 or c_g > 0.0 or d > 0.0:
            act_t.append(t)
            act_cpv.append(c_pv)
            act_cg.append(c_g)
            act_d.append(d)
            act_frac.append(frac)
            act_soc.append(battery.soc)

    t_arr = np.asarray(act_t, dtype=np.int64)
    d_arr = np.asarray(act_d, dtype=float)
    if (d_arr > res[t_arr] + tolerance_kwh).any():
        raise EnergyBalanceError("Battery export to the grid")
    dispatched = DispatchTrace(
        t=t_arr,
        c_pv=np.asarray(act_cpv, dtype=float),
        c_g=np.asarray(act_cg, dtype=float),
        d=d_arr,
        pv_frac=np.asarray(act_frac, dtype=float),
        soc_after=np.asarray(act_soc, dtype=float),
        soc_start=soc_start,
        soc_end=battery.soc,
        stored_pv_end=battery.stored_pv,
        stored_grid_end=battery.stored_grid,
    )
    ctx = SimpleNamespace(n=n, pvs=pvs, res=res)  # the fields account_year reads
    if on_trace is not None:  # operation-chart hook
        on_trace(dispatched)
    return account_year(
        pv, load, prices, ctx, dispatched, battery, tolerance_kwh, baseline_cost_dkk,
        co2_g_per_kwh=co2_g_per_kwh,  # co2 hook
    )
