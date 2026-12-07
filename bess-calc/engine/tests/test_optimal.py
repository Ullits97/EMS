"""Strategy C (opt-in optimised dispatch): optimiser correctness on tiny
hand-solvable cases, brute-force agreement, constraints, energy balance,
decomposition, ordering vs A on the golden cases, and flag-off identity."""

from __future__ import annotations

import itertools
import random
from types import SimpleNamespace

import numpy as np
import pytest
from golden_cases import GOLDEN_CASES, result_fingerprint

from besscalc.components.battery import Battery
from besscalc.components.consumption import consumption_series
from besscalc.components.pv import pv_generation
from besscalc.data import load_spot
from besscalc.dispatch.optimal import (
    BatteryParams,
    OptimalConfig,
    Targets,
    decision_points,
    load_forecast,
    pv_forecast,
    rolling_targets,
    settle_year,
    solve_full_horizon,
)
from besscalc.economics import run_simulation
from besscalc.models import BatterySpec
from besscalc.optimal_economics import run_simulation_optimal, simulate_optimal_lifetime
from besscalc.prices import build_prices
from besscalc.simulate import baseline_cost


def _battery(cap=10.0, power_kw=40.0, rte=1.0, dod=1.0) -> Battery:
    spec = BatterySpec(
        name="t",
        capacity_kwh=cap,
        power_kw=power_kw,
        roundtrip_efficiency=rte,
        depth_of_discharge=dod,
        price_dkk_installed=1.0,
    )
    return Battery(spec)


def _prices(buy, sell):
    buy = np.asarray(buy, float)
    return SimpleNamespace(
        buy=buy,
        sell=np.asarray(sell, float),
        spot_component=buy * 0.6,
        tariff_tax_component=buy * 0.4,
    )


def _solve_and_settle(buy, sell, pv, load, bat_kwargs, levels=201, wear=0.0, trace=None):
    pv, load = np.asarray(pv, float), np.asarray(load, float)
    prices = _prices(buy, sell)
    bat = _battery(**bat_kwargs)
    tg, _ = solve_full_horizon(
        prices.buy, prices.sell, pv, load, BatteryParams.from_battery(bat), levels, wear
    )
    run, _ = settle_year(pv, load, prices, tg, bat, 1e-6, baseline_cost(pv, load, prices), trace)
    return run


# ---------------------------------------------------------------- hand-solvable


def test_two_step_arbitrage_lossless():
    # Buy 1 kWh extra at 1 to avoid buying at 3: cost 2*1 instead of 1 + 3.
    run = _solve_and_settle([1, 3], [0, 0], [0, 0], [1, 1], {})
    assert run.cost_dkk == pytest.approx(2.0, abs=1e-6)
    assert run.savings_total_dkk == pytest.approx(2.0, abs=1e-6)


def test_two_step_spread_below_losses_is_not_traded():
    # Roundtrip 0.81: buying at 1 to save 1.1 is a loss (1/0.81 = 1.23 > 1.1).
    run = _solve_and_settle([1, 1.1], [0, 0], [0, 0], [1, 1], {"rte": 0.81})
    assert run.charge_kwh == pytest.approx(0.0, abs=1e-9)
    assert run.savings_total_dkk == pytest.approx(0.0, abs=1e-9)


def test_two_step_arbitrage_with_losses():
    # Deliver 1 kWh in step 2 (price 2) by charging 1/0.81 kWh at price 1.
    # 91 levels over 10 kWh put the needed 1/0.9 kWh exactly on a grid node.
    run = _solve_and_settle([1, 2], [0, 0], [0, 0], [1, 1], {"rte": 0.81}, levels=91)
    assert run.cost_dkk == pytest.approx(1 + 1 / 0.81, abs=1e-6)
    # Off-grid optimum: charge targets are grid nodes, error < one node of energy.
    coarse = _solve_and_settle([1, 2], [0, 0], [0, 0], [1, 1], {"rte": 0.81}, levels=201)
    assert 1 + 1 / 0.81 - 1e-9 <= coarse.cost_dkk <= 1 + 1 / 0.81 + 0.05 / 0.9 * 1


def test_pv_surplus_stored_for_evening():
    # 2 kWh surplus at sell 0.1; evening needs 1 kWh at 2. Store 1, export 1.
    run = _solve_and_settle([1, 2], [0.1, 0.1], [2, 0], [0, 1], {})
    assert run.cost_dkk == pytest.approx(-0.1, abs=1e-6)
    assert run.export_kwh == pytest.approx(1.0, abs=1e-6)


def test_no_battery_export_even_if_selling_pays():
    # Selling at 4 would pay, but battery-to-grid export is disallowed: the
    # battery only charges what step 2's 0.5 kWh load needs.
    trace: dict = {}
    run = _solve_and_settle([0.0, 5.0], [0.0, 4.0], [0, 0], [0, 0.5], {}, trace=trace)
    assert run.export_kwh == pytest.approx(0.0, abs=1e-9)
    assert trace["d"][1] == pytest.approx(0.5, abs=1e-6)
    assert run.cost_dkk == pytest.approx(0.0, abs=1e-6)


def test_power_limit_binding():
    # 4 kW -> 1 kWh per 15-min step. Charge 1+1 cheap, discharge 1+1 of 2+2 load.
    run = _solve_and_settle([1, 1, 5, 5], [0] * 4, [0] * 4, [0, 0, 2, 2], {"power_kw": 4.0})
    assert run.cost_dkk == pytest.approx(1 + 1 + 5 + 5, abs=1e-6)


def test_soc_bound_binding():
    # 1 kWh usable: only one step's peak can be covered.
    run = _solve_and_settle([1, 1, 5, 5], [0] * 4, [0] * 4, [0, 0, 2, 2], {"cap": 1.0})
    assert run.cost_dkk == pytest.approx(1 + 1 * 5 + 2 * 5, abs=1e-6)


def test_wear_cost_suppresses_marginal_cycles():
    # Spread 0.04 is profitable without wear but not with 0.05/kWh wear.
    free = _solve_and_settle([1.0, 1.04], [0, 0], [0, 0], [1, 1], {}, wear=0.0)
    worn = _solve_and_settle([1.0, 1.04], [0, 0], [0, 0], [1, 1], {}, wear=0.05)
    assert free.savings_total_dkk == pytest.approx(0.04, abs=1e-6)
    assert worn.charge_kwh == pytest.approx(0.0, abs=1e-9)


def _brute_force(buy, sell, pv, load, cap, power, eta, levels):
    """Enumerate SoC trajectories on a grid; exact cost of each, minimum."""
    grid = np.linspace(0.0, cap, levels)
    best = np.inf
    for path in itertools.product(range(levels), repeat=len(buy)):
        soc, cost, ok = 0.0, 0.0, True
        for t, j in enumerate(path):
            delta = grid[j] - soc
            res, sur = max(load[t] - pv[t], 0.0), max(pv[t] - load[t], 0.0)
            if delta >= 0:
                c = delta / eta
                if c > power + 1e-12:
                    ok = False
                    break
                c_pv = min(c, sur)
                imp, exp = res + c - c_pv, sur - c_pv
            else:
                d = -delta * eta
                if d > min(power, res) + 1e-12:
                    ok = False
                    break
                imp, exp = res - d, sur
            cost += buy[t] * imp - sell[t] * exp
            soc = grid[j]
        if ok:
            best = min(best, cost)
    return best


@pytest.mark.parametrize("seed", range(6))
def test_matches_brute_force_on_random_tiny_cases(seed):
    rng = random.Random(seed)
    T = 4
    buy = [rng.uniform(0.5, 4.0) for _ in range(T)]
    sell = [rng.uniform(0.0, 0.5) for _ in range(T)]
    pv = [rng.choice([0.0, rng.uniform(0, 2)]) for _ in range(T)]
    load = [rng.uniform(0, 2) for _ in range(T)]
    rte = rng.choice([1.0, 0.9])
    run = _solve_and_settle(
        buy, sell, pv, load, {"cap": 2.0, "power_kw": 6.0, "rte": rte}, levels=41
    )
    brute = _brute_force(buy, sell, pv, load, 2.0, 1.5, rte**0.5, 13)
    # DP (continuous actions on a 41-node value grid) is at least as good as
    # the 13-level trajectory enumeration, and never better than possible.
    assert run.cost_dkk <= brute + 1e-9
    finer = _brute_force(buy, sell, pv, load, 2.0, 1.5, rte**0.5, 21)
    assert run.cost_dkk <= finer + 1e-9
    assert run.cost_dkk >= finer - 0.15


# ------------------------------------------------------------- full-year checks


def _year_inputs(case):
    req = GOLDEN_CASES[case]()
    spot = load_spot(req.site.price_area)
    n = len(spot)
    pv = pv_generation(req.pv, n)
    load = consumption_series(req.consumption, n)
    prices = build_prices(spot, req.site, req.scenario.tax_scenario, 2026)
    return req, spot.index, pv, load, prices


@pytest.mark.parametrize("case", ["a_no_pv_dk2_radius", "b_pv_battery_dk1_n1"])
def test_constraints_and_decomposition_full_year(case):
    req, index, pv, load, prices = _year_inputs(case)
    cfg = OptimalConfig(soc_levels=61)
    bat = Battery(req.battery)
    tg = rolling_targets(
        index,
        prices.buy,
        prices.sell,
        pv_forecast(pv, cfg),
        load_forecast(load, 7),
        BatteryParams.from_battery(bat),
        cfg,
    )
    trace: dict = {}
    run, _ = settle_year(pv, load, prices, tg, bat, 1e-6, baseline_cost(pv, load, prices), trace)
    P = bat.power_step_kwh
    c = trace["c_pv"] + trace["c_g"]
    d = trace["d"]
    res = np.maximum(load - pv, 0.0)
    assert (c <= P + 1e-9).all() and (d <= P + 1e-9).all()
    assert not ((c > 0) & (d > 0)).any(), "simultaneous charge and discharge"
    assert (d <= res + 1e-9).all(), "battery exported to the grid"
    assert (trace["c_g"][(pv - load) > trace["c_pv"] + 1e-9] == 0).all(), (
        "grid charge with spare PV"
    )
    assert trace["soc"].min() >= bat.soc_min - 1e-6 and trace["soc"].max() <= bat.soc_max + 1e-6
    # Energy balance over the year (per-step check raises inside settle_year).
    assert pv.sum() + run.import_kwh == pytest.approx(
        load.sum() + run.export_kwh + run.losses_kwh + (bat.soc - bat.soc_min), abs=1e-6
    )
    parts = (
        run.savings_self_consumption_dkk
        + run.savings_arbitrage_dkk
        + run.savings_tariff_avoidance_dkk
    )
    assert parts == pytest.approx(run.savings_total_dkk, abs=1.0)


def test_lookahead_reference_matches_exact_optimum():
    req, index, pv, load, prices = _year_inputs("b_pv_battery_dk1_n1")
    sl = slice(96 * 150, 96 * 171)  # three summer weeks
    idx, pv, load = index[sl], pv[sl], load[sl]
    p = SimpleNamespace(
        **{
            k: getattr(prices, k)[sl]
            for k in ("buy", "sell", "spot_component", "tariff_tax_component")
        }
    )
    cfg = OptimalConfig(soc_levels=61)
    base = baseline_cost(pv, load, p)
    bat = Battery(req.battery)
    exact_tg, _ = solve_full_horizon(
        p.buy, p.sell, pv, load, BatteryParams.from_battery(bat), 61, cfg.wear_cost_dkk_kwh
    )
    exact, _ = settle_year(pv, load, p, exact_tg, bat, 1e-6, base)
    bat = Battery(req.battery)
    tg = rolling_targets(
        idx, p.buy, p.sell, pv, load, BatteryParams.from_battery(bat), cfg, extra_days=2
    )
    rolling, _ = settle_year(pv, load, p, tg, bat, 1e-6, base)
    assert rolling.savings_total_dkk == pytest.approx(exact.savings_total_dkk, rel=0.01)


def test_decision_points_at_13():
    _, index, *_ = _year_inputs("a_no_pv_dk2_radius")
    day_starts, decisions = decision_points(index, 13)
    assert len(day_starts) == 365
    assert (index[decisions].hour == 13).all() and (index[decisions].minute == 0).all()


def test_load_forecast_uses_only_old_data():
    load = np.arange(96 * 10, dtype=float)
    fc = load_forecast(load, 1)
    assert fc[96 * 5] == load[96 * 3]  # two days back


@pytest.mark.parametrize("case", list(GOLDEN_CASES))
def test_golden_ordering_perfect_ge_realistic_ge_a(case):
    req = GOLDEN_CASES[case]()
    result = run_simulation_optimal(req)
    report = result.optimal_dispatch
    a = report.year1_savings_self_consumption_dkk
    tol = max(1.0, 0.002 * abs(a))
    assert report.year1_savings_perfect_dkk >= report.year1_savings_realistic_dkk - tol
    assert report.year1_savings_realistic_dkk >= a - tol
    c = result.strategies["optimal"]
    assert c.year1.savings_total_dkk <= c.year1_upper.savings_total_dkk + 1e-6
    assert c.label_da == "Optimeret styring (avanceret)"
    assert any("Optimeret styring" in line for line in result.assumptions)


def test_flag_off_identical_outputs():
    req = GOLDEN_CASES["b_pv_battery_dk1_n1"]()
    plain = run_simulation(req)
    with_c = run_simulation_optimal(req)
    assert set(plain.strategies) == {"self_consumption", "price_optimized"}
    assert "optimal_dispatch" not in plain.model_dump()
    fp_plain = result_fingerprint(plain)
    fp_c = {k: v for k, v in result_fingerprint(with_c).items() if not k.startswith("optimal.")}
    assert fp_plain == fp_c
    assert with_c.assumptions[: len(plain.assumptions)] == plain.assumptions
    assert len(with_c.assumptions) - len(plain.assumptions) in (4, 5)
    # Everything except the C additions is the plain result, field for field.
    rest = with_c.model_dump(exclude={"strategies", "assumptions", "optimal_dispatch"})
    assert rest == plain.model_dump(exclude={"strategies", "assumptions"})
    assert {k: v for k, v in with_c.strategies.items() if k != "optimal"} == plain.strategies
    assert plain.model_dump() == run_simulation(req).model_dump()


def test_optimal_uses_engine_aging_and_physics():
    req = GOLDEN_CASES["b_pv_battery_dk1_n1"]()
    result = run_simulation_optimal(req)
    deg = result.strategies["optimal"].degradation
    # Calendar + cycle aging along C's own path (cycle term > 0 when it cycles).
    assert deg.capacity_loss_cycle_pct > 0.0
    assert len(deg.soh_by_year_pct) == req.battery.lifetime_years
    assert deg.equivalent_full_cycles_year1 == result.optimal_dispatch.cycles_year1["optimal"]
    soh = deg.soh_by_year_pct
    assert all(x >= y for x, y in zip(soh, soh[1:]))


def test_optimal_discharge_power_cap():
    # Separate discharge cap (advanced-mode physics) bounds C's discharge too.
    spec = BatterySpec(
        name="t",
        capacity_kwh=10.0,
        power_kw=40.0,
        discharge_power_kw=4.0,
        roundtrip_efficiency=1.0,
        depth_of_discharge=1.0,
        price_dkk_installed=1.0,
    )
    pv, load = np.zeros(4), np.array([0.0, 0.0, 2.0, 2.0])
    prices = _prices([1, 1, 5, 5], [0] * 4)
    bat = Battery(spec)
    tg, _ = solve_full_horizon(
        prices.buy, prices.sell, pv, load, BatteryParams.from_battery(bat), 201, 0.0
    )
    trace: dict = {}
    run, _ = settle_year(pv, load, prices, tg, bat, 1e-6, baseline_cost(pv, load, prices), trace)
    assert trace["d"].max() == pytest.approx(1.0, abs=1e-9)
    assert run.cost_dkk == pytest.approx(1 + 1 + 5 + 5, abs=1e-6)


def test_optimal_english_assumptions():
    req = GOLDEN_CASES["b_pv_battery_dk1_n1"]()
    da = run_simulation_optimal(req)
    en = run_simulation_optimal(req, "en")
    assert en.strategies == da.strategies
    extra = en.assumptions[len(run_simulation(req, "en").assumptions) :]
    assert extra and all(
        "Optimised control" in line or "optimised control" in line for line in extra
    )
    assert not any(ch in line for line in extra for ch in "æøåÆØÅ")


def test_optimal_with_advanced_overrides_runs_on_effective_request():
    req = GOLDEN_CASES["b_pv_battery_dk1_n1"]()
    adv = type(req).model_validate(
        {**req.model_dump(), "advanced": {"battery": {"roundtrip_efficiency_pct": 85}}}
    )
    result = run_simulation_optimal(adv)
    plain = run_simulation(adv)
    assert result.advanced_used == plain.advanced_used
    assert result.strategies["price_optimized"] == plain.strategies["price_optimized"]
    assert "optimal" in result.strategies


def test_lifetime_sampling_close_to_full():
    req = GOLDEN_CASES["b_pv_battery_dk1_n1"]()
    req = req.model_copy(update={"battery": req.battery.model_copy(update={"lifetime_years": 5})})
    sampled = simulate_optimal_lifetime(req, OptimalConfig(soc_levels=61))
    full = simulate_optimal_lifetime(req, OptimalConfig(soc_levels=61, lifetime_sampling=False))
    assert sampled.exact_years == [1, 2, 3, 5]
    s = sum(r.savings_total_dkk for r in sampled.real_years)
    f = sum(r.savings_total_dkk for r in full.real_years)
    assert s == pytest.approx(f, rel=0.005)
    assert sampled.aging.soh[-1] == pytest.approx(full.aging.soh[-1], abs=0.002)


def test_targets_type():
    t = Targets(np.zeros(1), np.zeros(1), np.zeros(1))
    assert t.y_dis.shape == (1,)
