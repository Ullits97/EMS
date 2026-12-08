"""Strategy C — "Optimal styring (beta)": DP core, forecasts, lifetime and
when it is computed (dispatch/optimal.py, optimal_lifetime.py)."""

from __future__ import annotations

import numpy as np
import pytest

from besscalc.dispatch.optimal import (
    BatteryParams,
    OptimalConfig,
    load_forecast,
    lower_quantile_price,
    pv_forecast_factor,
    solve_full_horizon,
)
from besscalc.economics import run_simulation
from besscalc.models import ScenarioConfig, SimulationRequest
from besscalc.optimal_lifetime import (
    OptimalSolver,
    load_optimal_config,
    simulate_optimal_lifetime,
    wants_optimal,
)
from besscalc.simulate import LifetimeInputs, simulate_lifetime

# --------------------------------------------------------------------------- DP core


def _bp(eta=1.0, cap=2.0, power=10.0):
    return BatteryParams(
        soc_min=0.0, soc_max=cap, eta=eta, power_step_kwh=power, discharge_step_kwh=power
    )


def test_dp_hand_solved_arbitrage():
    """Charge 2 kWh at 1 DKK, deliver them at 3 DKK: value -4 DKK from empty."""
    buy = np.array([1.0, 1.0, 3.0, 3.0])
    load = np.array([0.0, 0.0, 1.0, 1.0])
    targets, v0 = solve_full_horizon(buy, buy * 0.0, np.zeros(4), load, _bp(), 5, 0.0)
    assert v0[0] == pytest.approx(-4.0)
    # Ties go to the least activity: idle in slot 0, fill up in slot 1.
    assert targets.y_grid[1] == pytest.approx(2.0)
    assert (targets.y_dis[2], targets.y_dis[3]) == pytest.approx((1.0, 0.0))  # cover the peak


def test_dp_efficiency_and_wear_price_the_trade():
    """With losses the trade is worth 2*(3*eta - 1/eta) minus wear; with a
    spread too small to pay the losses the battery stays idle."""
    buy = np.array([1.0, 1.0, 3.0, 3.0])
    load = np.array([0.0, 0.0, 1.0, 1.0])
    eta = 0.9
    bp = _bp(eta=eta, cap=10.0)
    # Deliver exactly 2 kWh: store 2/eta, charge 2/eta^2 from the grid.
    _, v0 = solve_full_horizon(buy, buy * 0.0, np.zeros(4), load, bp, 101, 0.1)
    assert v0[0] == pytest.approx(2.0 / eta**2 * 1.0 - 2.0 * 3.0 + 2.0 * 0.1, abs=0.05)
    flat = np.array([1.0, 1.0, 1.05, 1.05])
    _, v_flat = solve_full_horizon(flat, flat * 0.0, np.zeros(4), load, bp, 101, 0.0)
    assert v_flat[0] == pytest.approx(0.0)


def test_dp_respects_power_cap():
    buy = np.array([1.0, 3.0])
    load = np.array([0.0, 5.0])
    _, v0 = solve_full_horizon(buy, buy * 0.0, np.zeros(2), load, _bp(cap=10.0, power=1.0), 11, 0.0)
    assert v0[0] == pytest.approx(-2.0)  # only 1 kWh per step in and out


def test_dp_stores_pv_instead_of_exporting_cheaply():
    buy = np.array([2.0, 2.0])
    sell = np.array([0.5, 0.5])
    pv = np.array([1.0, 0.0])
    load = np.array([0.0, 1.0])
    targets, v0 = solve_full_horizon(buy, sell, pv, load, _bp(cap=1.0), 11, 0.0)
    assert targets.y_pv[0] == pytest.approx(1.0)
    assert v0[0] == pytest.approx(0.5 - 2.0)  # lost export, avoided import


# --------------------------------------------------------------------------- forecasts


def test_quantile_matches_numpy():
    rng = np.random.default_rng(1)
    for n in (1, 2, 7, 96, 140):
        v = rng.normal(1.0, 0.5, n)
        for q in (0.0, 0.25, 0.5, 1.0):
            assert lower_quantile_price(v, q) == pytest.approx(np.quantile(v, q), abs=1e-12)


def test_pv_forecast_factor_deterministic_and_nonnegative():
    cfg = OptimalConfig()
    a = pv_forecast_factor(35040, cfg)
    b = pv_forecast_factor(35040, OptimalConfig())
    assert np.array_equal(a, b)
    assert (a >= 0).all()
    assert abs(a.mean() - 1.0) < 0.05
    # Constant within an hour (day- and hour-level errors only).
    assert np.array_equal(a[0:4], np.full(4, a[0]))


def test_load_forecast_uses_lags_two_days_and_older():
    load = np.zeros(96 * 10)
    load[96 * 9 :] = 1.0  # only the last day has load
    fc = load_forecast(load, 7)
    assert fc[96 * 9 :].max() == 0.0  # today's actual load is not visible
    assert fc[: 96 * 1].max() == 0.0  # lag 2 wraps from day 8, not day 9 ... (cyclic)
    assert fc[96 * 4 : 96 * 5].max() == pytest.approx(1.0 / 7)  # day 9 = 4 + 5 days back


# --------------------------------------------------------------------------- lifetime


def test_c_at_least_b_prime_with_pv(request_pv):
    """With forecast errors C may lose a little to B′ in a day, but over a
    year it must not fall meaningfully behind (here it is clearly ahead)."""
    raw = simulate_lifetime(request_pv)
    opt = simulate_optimal_lifetime(request_pv)
    b1 = raw.years["price_optimized"][0].savings_total_dkk
    c1 = opt.years[0].savings_total_dkk
    assert c1 >= b1 - 0.02 * abs(b1)
    b_life = sum(r.savings_total_dkk for r in raw.years["price_optimized"])
    c_life = sum(r.savings_total_dkk for r in opt.years)
    assert c_life >= b_life - 0.02 * abs(b_life)


@pytest.mark.parametrize("fixture", ["request_pv", "request_no_pv"])
def test_perfect_forecast_c_beats_b_prime(fixture, request):
    req = request.getfixturevalue(fixture)
    req = req.model_copy(update={"battery": req.battery.model_copy(update={"lifetime_years": 1})})
    raw = simulate_lifetime(req)
    solver = OptimalSolver(LifetimeInputs(req), load_optimal_config())
    perfect = solver.solve(0, 1.0, perfect=True)
    b1 = raw.years["price_optimized"][0].savings_total_dkk
    assert perfect.savings_total_dkk >= b1
    # Forecast errors cost something, never gain (up to DP discretisation).
    forecast = solver.solve(0, 1.0)
    assert forecast.savings_total_dkk <= perfect.savings_total_dkk + 0.01 * abs(b1) + 1.0


def test_c_ages_along_its_own_path(request_pv):
    opt = simulate_optimal_lifetime(request_pv)
    horizon = request_pv.battery.lifetime_years
    assert len(opt.years) == horizon
    assert len(opt.aging.soh) == horizon + 1
    assert opt.aging.soh[-1] < opt.aging.soh[0]
    assert opt.exact_years[0] == 1 and opt.exact_years[-1] == horizon


# --------------------------------------------------------------------------- when computed


def test_wants_optimal(request_pv, request_no_pv):
    assert wants_optimal(request_pv) == (True, "pv")
    assert wants_optimal(request_no_pv)[0] is False
    forced = request_no_pv.model_copy(update={"scenario": ScenarioConfig(optimal_dispatch=True)})
    assert wants_optimal(forced) == (True, "requested")
    off = request_pv.model_copy(update={"scenario": ScenarioConfig(optimal_dispatch=False)})
    assert wants_optimal(off)[0] is False


def test_result_has_c_only_when_wanted(request_pv, request_no_pv):
    with_pv = run_simulation(request_pv)
    assert "optimal" in with_pv.strategies
    c = with_pv.strategies["optimal"]
    assert c.label_da == "Optimal styring (beta)"
    assert with_pv.optimal_dispatch.computed_because == "pv"
    assert c.year1.savings_total_dkk <= c.year1_upper.savings_total_dkk

    no_pv = run_simulation(request_no_pv)
    assert "optimal" not in no_pv.strategies
    assert no_pv.optimal_dispatch is None
    dumped = no_pv.model_dump(mode="json", exclude_none=False)
    assert "optimal_dispatch" not in dumped
    assert "optimal_dispatch" not in dumped["input_echo"]["scenario"]

    off = request_pv.model_copy(update={"scenario": ScenarioConfig(optimal_dispatch=False)})
    assert "optimal" not in run_simulation(off).strategies


def test_c_does_not_change_a_and_b_prime(request_pv):
    on = run_simulation(request_pv)
    off = run_simulation(
        request_pv.model_copy(update={"scenario": ScenarioConfig(optimal_dispatch=False)})
    )
    for name in ("self_consumption", "price_optimized"):
        assert on.strategies[name] == off.strategies[name]


def test_advanced_strategy_optimal_forces_c(request_no_pv):
    data = request_no_pv.model_dump(mode="json", exclude_none=True)
    data["advanced"] = {"economics": {"strategy": "optimal"}}
    req = SimulationRequest.model_validate(data)
    result = run_simulation(req)
    assert "optimal" in result.strategies
    assert result.optimal_dispatch.computed_because == "requested"
