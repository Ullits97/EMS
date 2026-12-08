"""Straightforward step-by-step reference implementation of the lifetime
simulation, driven through the `Battery` component (no skipping, no
vectorisation, no memoisation of runs). It is the specification the optimised
engine in `besscalc.simulate` (dispatch_year + account_year + the memoised
lifetime loop) must reproduce bit for bit; `parity_cases.py` regenerates
`parity_reference.json` with it, and `test_parity.py` compares the fast
engine against that file.

The year loop is the original `run_year` (pre-optimisation) extended with
strategy B′'s SoC thresholds (claude/improve-dispatch); the lifetime loop
re-plans B′ for every year's price level and ages every strategy along its
own calendar + cycle path (degradation.py). Keep it simple and obviously
correct rather than fast.
"""

from __future__ import annotations

import numpy as np

from besscalc.components.battery import GRID, PV, Battery
from besscalc.data import STEP_HOURS
from besscalc.degradation import AgingPath, equivalent_full_cycles
from besscalc.prices import PriceSet
from besscalc.simulate import (
    EnergyBalanceError,
    LifetimeInputs,
    LifetimeRaw,
    YearPlan,
    YearRun,
    baseline_cost,
    build_year_plan,
    request_strategies,
)


def reference_run_year(
    pv: np.ndarray,
    load: np.ndarray,
    prices: PriceSet,
    plan: YearPlan,
    battery: Battery,
    tolerance_kwh: float,
) -> YearRun:
    """Simulate one calendar year for one strategy. Mutates `battery` SoC."""
    n = len(load)
    pv_l = pv.tolist()
    load_l = load.tolist()
    buy_l = prices.buy.tolist()
    sell_l = prices.sell.tolist()
    spot_c = prices.spot_component.tolist()
    grid_c = prices.tariff_tax_component.tolist()
    pv_ok = plan.pv_charge_ok.tolist()
    grid_ok = plan.grid_charge_ok.tolist()
    dis_ok = plan.discharge_ok.tolist()
    budgets = plan.grid_budgets_kwh
    reserve_l = plan.discharge_reserve_kwh.tolist()
    target_l = plan.grid_charge_target_kwh.tolist()
    next_day_starts = [int(s) for s in plan.day_starts[1:]] + [n + 1]

    power_step = battery.power_step_kwh
    eff = battery.efficiency
    soc_min = battery.soc_min
    loss_c = 1.0 - eff  # bus->storage loss fraction
    loss_d = 1.0 / eff - 1.0  # storage->bus loss per delivered kWh

    cost = sc = arb = tar = 0.0
    imp_tot = exp_tot = charge_tot = discharge_tot = losses_tot = 0.0

    day_i = -1
    next_day_at = 0
    grid_budget = 0.0
    for t in range(n):
        if t == next_day_at:
            day_i += 1
            grid_budget = budgets[day_i]
            next_day_at = next_day_starts[day_i]
        lo = load_l[t]
        p = pv_l[t]
        diff = p - lo
        if diff > 0.0:
            pvs, res = diff, 0.0
        else:
            pvs, res = 0.0, -diff

        c_pv = c_g = d = 0.0
        if pvs > 0.0 and pv_ok[t]:
            c_pv = battery.charge(pvs, PV)
            if c_pv > 0.0:
                sc -= c_pv * sell_l[t]  # lost export revenue
        if grid_ok[t] and grid_budget > 0.0:
            want = (target_l[t] - (battery.soc - soc_min)) / eff
            want = min(want, grid_budget)
            if want > 0.0:
                c_g = battery.charge(want, GRID, power_step - c_pv)
            if c_g > 0.0:
                grid_budget -= c_g
                arb -= c_g * spot_c[t]
                tar -= c_g * grid_c[t]
        if res > 0.0 and dis_ok[t] and c_pv == 0.0 and c_g == 0.0:
            spare = battery.soc - soc_min - reserve_l[t]
            if spare > 0.0:
                d, pv_frac = battery.discharge(min(res, spare * eff))
            if d > 0.0:
                spot_value = d * spot_c[t]
                sc += spot_value * pv_frac
                arb += spot_value * (1.0 - pv_frac)
                tar += d * grid_c[t]

        imp = res + c_g - d
        exp = pvs - c_pv
        cost += imp * buy_l[t] - exp * sell_l[t]

        if c_pv > 0.0 or c_g > 0.0 or d > 0.0:
            c = c_pv + c_g
            step_loss = c * loss_c + d * loss_d
            charge_tot += c
            discharge_tot += d
            losses_tot += step_loss
            soc = battery.soc
            if soc < battery.soc_min - tolerance_kwh or soc > battery.soc_max + tolerance_kwh:
                raise EnergyBalanceError(f"SoC {soc:.9f} outside window at step {t}")
            delta_soc = c * eff - d / eff
            err = p + imp - lo - exp - step_loss - delta_soc
            if err > tolerance_kwh or err < -tolerance_kwh:
                raise EnergyBalanceError(f"Energy balance violated by {err:.3e} kWh at step {t}")
        imp_tot += imp
        exp_tot += exp

    expected_soc = battery.soc_min + charge_tot * eff - discharge_tot / eff
    if abs(expected_soc - battery.soc) > tolerance_kwh * n:
        raise EnergyBalanceError("Year-aggregate SoC bookkeeping diverged from battery state")
    buckets = battery.stored_pv + battery.stored_grid
    if abs(buckets - battery.usable_kwh) > tolerance_kwh * n:
        raise EnergyBalanceError("Battery origin buckets diverged from SoC")

    return YearRun(
        cost_dkk=cost,
        baseline_cost_dkk=baseline_cost(pv, load, prices),
        savings_self_consumption_dkk=sc,
        savings_arbitrage_dkk=arb,
        savings_tariff_avoidance_dkk=tar,
        import_kwh=imp_tot,
        export_kwh=exp_tot,
        charge_kwh=charge_tot,
        discharge_kwh=discharge_tot,
        losses_kwh=losses_tot,
    )


def reference_simulate_lifetime(request) -> LifetimeRaw:
    """Plain requests only: every year and strategy re-planned (A once) and
    run from scratch with a fresh Battery at the strategy's state of health."""
    life = LifetimeInputs(request)
    strategies = request_strategies(request)
    spec = request.battery
    calendar_rate = spec.calendar_degradation_pct_yr / 100.0
    years: dict[str, list[YearRun]] = {s.name: [] for s in strategies}
    aging = {s.name: AgingPath.start() for s in strategies}
    no_pv_years: list[float] = []
    plans: dict[tuple, YearPlan] = {}  # (strategy, buy-price level): plan building is slow
    for k in range(spec.lifetime_years):
        delta, _, prices, no_pv_cost, _ = life.year(k)
        no_pv_years.append(no_pv_cost)
        for s in strategies:
            buy = life.year1_prices.buy if s.name == "self_consumption" else prices.buy
            key = (s.name, 0.0 if s.name == "self_consumption" else delta)
            if key not in plans:
                plans[key] = build_year_plan(buy, life.pv, life.load, life.day_starts, s)
            path = aging[s.name]
            battery = Battery(spec, path.soh[-1], STEP_HOURS)
            run = reference_run_year(
                life.pv, life.load, prices, plans[key], battery, life.tolerance
            )
            years[s.name].append(run)
            efc = equivalent_full_cycles(
                run.discharge_kwh / battery.efficiency, battery.soc_max - battery.soc_min
            )
            path.advance(efc, calendar_rate, spec.cycle_life)
    return LifetimeRaw(
        years=years,
        reference_year=life.reference_year,
        start_year=life.start_year,
        no_pv_years=no_pv_years,
        aging=aging,
    )
