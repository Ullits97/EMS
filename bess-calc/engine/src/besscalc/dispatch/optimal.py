"""Strategy C — optimised dispatch (opt-in, see docs/dispatch-optimization.md).

Core: exact dynamic programming over a discretised state of charge, exploiting
the convex structure of the problem so that each DP step is a handful of
vectorised numpy operations instead of a search over all transitions.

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
V_{t+1} (piecewise linear between grid nodes) the optimal decision is then a
*target-level policy*: for each slope sigma, the target y = argmin_y sigma*y +
V_{t+1}(y) is a grid node, and the optimal delta clips the distance to those
targets into the segment bounds. This is exact for the interpolated value
function (no action discretisation: the battery can cover exactly a 0.1 kWh
residual even with a coarse SoC grid). Rare non-convex steps (negative buy
price while there is residual load) are handled by comparing the discharge-only
and charge-only optima.

Information realism (MPC): one problem per day, solved at 13:00 when the next
day's day-ahead prices are published, with horizon to the end of the next day
(11-35 h) and *forecast* PV/load. All daily problems are independent, so the
backward passes are batched over days (rows). The resulting targets are then
executed against the *actual* PV/load (the local controller follows the meter
in real time), settled with the same physics (Battery) and decomposition as
the rule-based strategies in simulate.run_year.

The perfect-foresight reference uses the same machinery with actual PV/load as
forecasts and a longer look-ahead; ``solve_full_horizon`` gives the exact
whole-year optimum (slow; used in tests to validate the look-ahead bound).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from ..components.battery import GRID, PV, Battery

LABEL_DA = "Optimeret styring (avanceret)"
NAME = "optimal"

_EPS = 1e-9


@dataclass(frozen=True)
class OptimalConfig:
    """Tuning of strategy C. Defaults live in config/defaults.yaml (optimal_dispatch)."""

    soc_levels: int = 121  # DP grid nodes over the usable SoC window
    wear_cost_dkk_kwh: float = 0.05  # degradation penalty per kWh discharged (bus side)
    decision_hour: int = 13  # local hour when next-day day-ahead prices are known
    perfect_extra_days: int = 2  # extra look-ahead days for the perfect-foresight reference
    terminal_value_quantile: float = (
        0.25  # stored energy at horizon end valued at this buy quantile
    )
    load_forecast_days: int = 7  # load forecast = mean of same slot 2..(1+N) days earlier
    pv_forecast_sigma_day: float = 0.30  # day-level relative PV forecast error (std)
    pv_forecast_sigma_hour: float = 0.15  # hour-level relative PV forecast error (std)
    forecast_seed: int = 20260613
    realism_factor: float = 0.95  # scales C-realistic gains vs A for the headline (see docs)
    lifetime_sampling: bool = True  # exact years at regime edges, linear interpolation between

    @classmethod
    def from_dict(cls, cfg: dict | None) -> OptimalConfig:
        cfg = cfg or {}
        known = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in cfg.items() if k in known})


@dataclass
class BatteryParams:
    soc_min: float
    soc_max: float
    eta: float  # per-direction efficiency
    power_step_kwh: float  # bus-side energy cap per step

    @classmethod
    def from_battery(cls, battery: Battery) -> BatteryParams:
        return cls(battery.soc_min, battery.soc_max, battery.efficiency, battery.power_step_kwh)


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
) -> tuple[Targets, np.ndarray]:
    """Backward DP for R independent problems of (padded) horizon H.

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
    y = bp.soc_min + dE * np.arange(K)  # (K,)
    eta, P = bp.eta, bp.power_step_kwh
    V = -terminal_value[:, None] * (y[None, :] - bp.soc_min)  # (R, K)

    y_dis = np.empty((R, H))
    y_pv = np.empty((R, H))
    y_grid = np.empty((R, H))
    s = y[None, :]
    y_rev = y[::-1]

    flat_off = (np.arange(R) * K)[:, None]

    def interp(Vflat, pos):
        u = (pos - bp.soc_min) * inv_dE
        np.clip(u, 0.0, K - 1, out=u)
        i0 = u.astype(np.int64)
        np.minimum(i0, K - 2, out=i0)
        w = u - i0
        i0 += flat_off
        v0 = Vflat[i0]
        return v0 + w * (Vflat[i0 + 1] - v0)

    inv_dE = 1.0 / dE
    hi = eta * P
    for h in range(H - 1, -1, -1):
        b = buy[:, h]
        r_ = res[:, h]
        su = sur[:, h]
        sl = np.minimum(sell[:, h], b)  # keep the charge side convex (sell <= buy)
        sig_g = b / eta
        sig_pv = sl / eta
        sig_d = (b - wear) * eta
        # Targets: argmin over grid nodes of sigma*y + V(y). Ties: least activity.
        yd = y[K - 1 - np.argmin((sig_d[:, None] * y_rev + V[:, ::-1]), axis=1)]
        yp = y[np.argmin(sig_pv[:, None] * y + V, axis=1)]
        yg = y[np.argmin(sig_g[:, None] * y + V, axis=1)]
        y_dis[:, h], y_pv[:, h], y_grid[:, h] = yd, yp, yg

        lo = (-np.minimum(P, r_) / eta)[:, None]
        a2 = (eta * np.minimum(su, P))[:, None]
        dd = np.clip(yd[:, None] - s, lo, 0.0)
        dp = np.clip(yp[:, None] - s, 0.0, a2)
        dg = np.clip(yg[:, None] - s, a2, hi) - a2
        Vflat = V.ravel()
        # Stage costs relative to the no-battery cost of the step (common to both).
        cost_d = sig_d[:, None] * dd + interp(Vflat, s + dd)
        cost_c = sig_pv[:, None] * dp + sig_g[:, None] * dg + interp(Vflat, s + dp + dg)
        V_new = np.minimum(cost_d, cost_c)
        vh = valid[:, h]
        if not vh.all():
            V_new = np.where(vh[:, None], V_new, V)
        V = V_new
    return Targets(y_dis, y_pv, y_grid), V


def solve_full_horizon(
    buy, sell, pv, load, bp: BatteryParams, levels: int, wear: float
) -> tuple[Targets, np.ndarray]:
    """Exact perfect-foresight DP over the whole series (single problem)."""
    net = load - pv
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
    """Slot indices of each local day's start and of each day's decision time."""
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


def rolling_targets(
    index: pd.DatetimeIndex,
    buy: np.ndarray,
    sell: np.ndarray,
    pv_fc: np.ndarray,
    load_fc: np.ndarray,
    bp: BatteryParams,
    cfg: OptimalConfig,
    extra_days: int = 0,
) -> Targets:
    """Targets for the whole year from daily re-optimisation (MPC).

    Problem 0 starts at slot 0 (prices of day 1 known since the day before);
    problem j>0 starts at day j-1's decision time. Each problem's horizon ends
    at the end of the day after its decision day (+ ``extra_days``), truncated
    at the end of the series. Problem j's targets are executed until problem
    j+1 starts.
    """
    n = len(buy)
    day_starts, decisions = decision_points(index, cfg.decision_hour)
    day_ends = np.append(day_starts[1:], n)
    nd = len(day_starts)
    starts = [0] + [int(decisions[d]) for d in range(nd - 1)]
    ends = [int(day_ends[min(0 + extra_days, nd - 1)])]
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
    # horizon's buy prices (it can displace later imports), net of discharge loss.
    q = cfg.terminal_value_quantile
    if q <= 0:
        tv = np.zeros(R)
    else:
        masked = np.where(valid, B, np.nan)
        tv = np.maximum(np.nanquantile(masked, q, axis=1), 0.0) * bp.eta
    tv[ends_a >= n] = 0.0  # end of the year: leftover energy is not credited (as A/B)

    tg, _ = solve_batched(B, S, Rr, Su, valid, tv, bp, cfg.soc_levels, cfg.wear_cost_dkk_kwh)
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


def pv_forecast(pv: np.ndarray, cfg: OptimalConfig, steps_per_day: int = 96) -> np.ndarray:
    """Day-ahead PV forecast proxy: actual PV with seeded multiplicative error
    (day-level weather error + hour-level shape error). Deterministic."""
    if not pv.any():
        return pv.copy()
    rng = np.random.default_rng(cfg.forecast_seed)
    n = len(pv)
    n_days = -(-n // steps_per_day)
    e_day = np.repeat(rng.normal(0.0, cfg.pv_forecast_sigma_day, n_days), steps_per_day)[:n]
    n_hours = -(-n // 4)
    e_hour = np.repeat(rng.normal(0.0, cfg.pv_forecast_sigma_hour, n_hours), 4)[:n]
    return pv * np.maximum(1.0 + e_day + e_hour, 0.0)


# --------------------------------------------------------------------------- settlement


def settle_year(
    pv: np.ndarray,
    load: np.ndarray,
    prices,
    targets: Targets,
    battery: Battery,
    tolerance_kwh: float,
    baseline_cost_dkk: float,
    trace: dict | None = None,
):
    """Execute the target policy against actual PV/load with Battery physics
    and the exact accounting of simulate.run_year (energy balance checked per
    step; self-consumption / arbitrage / tariff decomposition)."""
    from ..simulate import EnergyBalanceError, YearRun

    n = len(load)
    pv_l, load_l = pv.tolist(), load.tolist()
    buy_l, sell_l = prices.buy.tolist(), prices.sell.tolist()
    spot_c, grid_c = prices.spot_component.tolist(), prices.tariff_tax_component.tolist()
    yd_l, yp_l, yg_l = targets.y_dis.tolist(), targets.y_pv.tolist(), targets.y_grid.tolist()

    bat_charge, bat_discharge = battery.charge, battery.discharge
    P = battery.power_step_kwh
    eff = battery.efficiency
    loss_c, loss_d = 1.0 - eff, 1.0 / eff - 1.0
    cost = sc = arb = tar = 0.0
    imp_tot = exp_tot = charge_tot = discharge_tot = losses_tot = grid_tot = 0.0
    if trace is not None:
        trace.update(soc=np.empty(n), c_pv=np.zeros(n), c_g=np.zeros(n), d=np.zeros(n))

    for t in range(n):
        lo_, p = load_l[t], pv_l[t]
        diff = p - lo_
        if diff > 0.0:
            pvs, res = diff, 0.0
        else:
            pvs, res = 0.0, -diff
        s = battery.soc
        # Target-level policy (see module docstring).
        dd = yd_l[t] - s
        lo = -min(P, res) / eff
        dd = 0.0 if dd > 0.0 else (max(dd, lo))
        a2 = eff * min(pvs, P)
        dp = yp_l[t] - s
        dp = 0.0 if dp < 0.0 else (min(dp, a2))
        dg = yg_l[t] - s
        hi = eff * P
        dg = (a2 if dg < a2 else (min(dg, hi))) - a2
        dc = dp + dg
        if dd < -_EPS and dc > _EPS:  # non-convex step (negative buy price)
            if buy_l[t] < 0.0:
                dd = 0.0
            else:
                dc = 0.0

        c_pv = c_g = d = 0.0
        if dc > _EPS:
            want = dc / eff
            want_pv = min(pvs, want)
            if want_pv > 0.0:
                c_pv = bat_charge(want_pv, PV)
                if c_pv > 0.0:
                    sc -= c_pv * sell_l[t]
            want_g = want - want_pv
            if want_g > _EPS:
                c_g = bat_charge(want_g, GRID, P - c_pv)
                if c_g > 0.0:
                    arb -= c_g * spot_c[t]
                    tar -= c_g * grid_c[t]
        elif dd < -_EPS and res > 0.0:
            d, pv_frac = bat_discharge(min(-dd * eff, res))
            if d > 0.0:
                spot_value = d * spot_c[t]
                sc += spot_value * pv_frac
                arb += spot_value * (1.0 - pv_frac)
                tar += d * grid_c[t]

        imp = res + c_g - d
        exp = pvs - c_pv
        if imp < -tolerance_kwh or exp < -tolerance_kwh:
            raise EnergyBalanceError(f"Battery export or negative flow at step {t}")
        cost += imp * buy_l[t] - exp * sell_l[t]
        if c_pv > 0.0 or c_g > 0.0 or d > 0.0:
            c = c_pv + c_g
            step_loss = c * loss_c + d * loss_d
            charge_tot += c
            grid_tot += c_g
            discharge_tot += d
            losses_tot += step_loss
            soc = battery.soc
            if soc < battery.soc_min - tolerance_kwh or soc > battery.soc_max + tolerance_kwh:
                raise EnergyBalanceError(f"SoC {soc:.9f} outside window at step {t}")
            if c > P + tolerance_kwh or d > P + tolerance_kwh:
                raise EnergyBalanceError(f"Power limit exceeded at step {t}")
            delta_soc = c * eff - d / eff
            err = p + imp - lo_ - exp - step_loss - delta_soc
            if err > tolerance_kwh or err < -tolerance_kwh:
                raise EnergyBalanceError(f"Energy balance violated by {err:.3e} kWh at step {t}")
        imp_tot += imp
        exp_tot += exp
        if trace is not None:
            trace["soc"][t] = battery.soc
            trace["c_pv"][t], trace["c_g"][t], trace["d"][t] = c_pv, c_g, d

    expected_soc = battery.soc_min + charge_tot * eff - discharge_tot / eff
    if abs(expected_soc - battery.soc) > tolerance_kwh * n:
        raise EnergyBalanceError("Year-aggregate SoC bookkeeping diverged from battery state")

    run = YearRun(
        cost_dkk=cost,
        baseline_cost_dkk=baseline_cost_dkk,
        savings_self_consumption_dkk=sc,
        savings_arbitrage_dkk=arb,
        savings_tariff_avoidance_dkk=tar,
        import_kwh=imp_tot,
        export_kwh=exp_tot,
        charge_kwh=charge_tot,
        discharge_kwh=discharge_tot,
        losses_kwh=losses_tot,
    )
    return run, grid_tot
