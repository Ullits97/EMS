"""Value-based marginal wear cost (wear.py, docs/slid.md)."""

from __future__ import annotations

import numpy as np
import pytest
from golden_cases import GOLDEN_CASES

from besscalc import reuse
from besscalc.advanced import AdvancedOverrides, BatteryOverrides, cycle_life_80
from besscalc.degradation import EOL_SOH
from besscalc.dispatch import PriceOptimizedStrategy
from besscalc.economics import run_simulation
from besscalc.engine_options import EngineOptions
from besscalc.simulate import LifetimeInputs, simulate_lifetime
from besscalc.wear import (
    estimate_wear,
    load_wear_config,
    round_wear,
    simulate_with_wear,
)


@pytest.fixture(scope="module")
def golden_b():
    return GOLDEN_CASES["b_pv_battery_dk1_n1"]()


@pytest.fixture(scope="module")
def golden_b_result(golden_b):
    return run_simulation(golden_b)


def _gate(wear: float) -> np.ndarray:
    # Buy at 1.00, the load after noon pays 1.20: 1.20 * 0.92 = 1.104 > 1.00, so the
    # wear-blind gate charges; a wear cost above 1.20 - 1.00 / 0.92 = 0.113 blocks it.
    prices = np.where(np.arange(96) < 48, 1.00, 1.20)
    strategy = PriceOptimizedStrategy(roundtrip_efficiency=0.92, lookahead_hours=0, wear_dkk_kwh=wear)
    return strategy.plan_day(prices, np.zeros(96), np.ones(96)).grid_charge_ok


def test_wear_gates_grid_charging_by_spread_after_losses_and_wear():
    assert _gate(0.0)[:48].all()
    assert _gate(0.10)[:48].all()
    assert not _gate(0.12).any()


def test_zero_wear_plan_is_the_wear_blind_plan():
    prices = np.random.default_rng(1).uniform(0.5, 3.0, 96)
    pv = np.random.default_rng(2).uniform(0.0, 1.0, 96)
    load = np.random.default_rng(3).uniform(0.0, 1.0, 96)
    a = PriceOptimizedStrategy(power_kw=5, usable_kwh=9).plan_day(prices, pv, load)
    b = PriceOptimizedStrategy(power_kw=5, usable_kwh=9, wear_dkk_kwh=0.0).plan_day(prices, pv, load)
    for field in ("grid_charge_ok", "discharge_reserve_kwh", "grid_charge_target_kwh"):
        assert np.array_equal(getattr(a, field), getattr(b, field))


def test_more_wear_means_fewer_cycles(golden_b):
    cycles = [simulate_lifetime(golden_b, None, w).aging["price_optimized"].efc[0] for w in (0.0, 0.3, 1.0)]
    assert cycles[0] > cycles[1] > cycles[2]


def test_wear_formula_from_capacity_loss_and_value_of_capacity(golden_b):
    raw = simulate_lifetime(golden_b, None, 0.0)
    life = LifetimeInputs(golden_b)
    est = estimate_wear(life, golden_b, raw, 0.0, load_wear_config())
    soh = raw.aging["price_optimized"].soh
    eta = life.battery(1.0).efficiency
    rate = golden_b.scenario.discount_rate
    n = golden_b.battery.lifetime_years
    for k in (0, 7, n - 1):
        loss = (1 - EOL_SOH) / (golden_b.battery.cycle_life * soh[k]) / eta
        value = sum(est.capacity_value[j] / (1 + rate) ** (j - k) for j in range(k + 1, n))
        assert est.loss_per_kwh[k] == pytest.approx(loss)
        assert est.by_year[k] == pytest.approx(loss * value)
    assert est.by_year[-1] == 0.0  # capacity lost in the last year has no value left
    assert all(m >= 0 for m in est.capacity_value)
    d = [r.discharge_kwh for r in raw.years["price_optimized"]]
    assert est.wear_dkk_kwh == pytest.approx(sum(x * w for x, w in zip(d, est.by_year)) / sum(d))
    # 6000 cycles to 80 %: ~3.5e-5 kWh capacity per delivered kWh; worth a few øre.
    assert 3e-5 < est.loss_per_kwh[0] < 4e-5
    assert 0.02 < est.wear_dkk_kwh < 0.3


def test_fixed_point_converges_and_keeps_the_wear_zero_comparison(golden_b):
    reuse.clear_lifetime_cache()
    raw = simulate_with_wear(golden_b)
    w = raw.wear
    cfg = load_wear_config()
    assert w.source == "computed"
    assert 2 <= w.passes <= cfg.max_passes
    assert w.wear_dkk_kwh == round_wear(w.history[-2])
    assert abs(w.history[-1] - w.wear_dkk_kwh) <= max(cfg.tol_dkk_kwh, cfg.tol_rel * w.wear_dkk_kwh)
    zero = simulate_lifetime(golden_b, None, 0.0)
    assert list(w.zero_years) == zero.years["price_optimized"]
    final = simulate_lifetime(golden_b, None, w.wear_dkk_kwh)
    assert raw.years == final.years  # A untouched, B′ = the final pass


def test_wear_cost_is_not_double_counted(golden_b, golden_b_result):
    """Savings are the booked cash flows of the dispatch run with the wear cost;
    nothing is subtracted for wear on top (it is booked as lost capacity)."""
    wear = golden_b_result.wear_cost.wear_cost_dkk_kwh
    raw = simulate_lifetime(golden_b, None, wear)
    upper = golden_b_result.strategies["price_optimized"].lifetime_upper
    booked = sum(r.baseline_cost_dkk - r.cost_dkk for r in raw.years["price_optimized"])
    assert upper.savings_total_dkk == pytest.approx(booked, abs=1e-6)


def test_computed_wear_does_not_leave_value_on_the_table(golden_b_result):
    info = golden_b_result.wear_cost
    assert info.wear_cost_dkk_kwh > 0
    assert info.with_wear.npv_dkk >= info.without_wear.npv_dkk - 1.0
    assert info.with_wear.equivalent_full_cycles_avg < info.without_wear.equivalent_full_cycles_avg
    assert info.with_wear.soh_end_of_life_pct >= info.without_wear.soh_end_of_life_pct
    assert golden_b_result.optimal_dispatch.wear_cost_dkk_kwh == info.wear_cost_dkk_kwh
    text = " ".join(golden_b_result.assumptions)
    assert "Slid i styringen" in text and "uden slidomkostning" in text


def test_advanced_wear_override_steers_b_and_c(golden_b):
    adv = AdvancedOverrides(battery=BatteryOverrides(wear_cost_dkk_kwh=0.5))
    result = run_simulation(golden_b.model_copy(update={"advanced": adv}))
    assert result.wear_cost.source == "override"
    assert result.wear_cost.wear_cost_dkk_kwh == 0.5
    assert result.wear_cost.passes == 1 and result.wear_cost.without_wear is None
    assert result.optimal_dispatch.wear_cost_dkk_kwh == 0.5
    assert any("slidomkostningen i styringen sat til 0,5 kr./kWh" in a for a in result.assumptions)
    direct = simulate_lifetime(golden_b, EngineOptions(wear_cost_dkk_kwh=0.5), 0.5)
    assert result.strategies["price_optimized"].degradation.equivalent_full_cycles_year1 == (
        pytest.approx(direct.aging["price_optimized"].efc[0])
    )


def test_cycle_life_stated_to_other_end_of_life():
    assert cycle_life_80(BatteryOverrides(cycle_life=6000, cycle_life_eol_pct=70), 1) == 4000
    assert cycle_life_80(BatteryOverrides(cycle_life_eol_pct=60), 6000) == 3000
    assert cycle_life_80(BatteryOverrides(), 6000) == 6000


def test_old_results_without_wear_fields_still_validate(golden_b_result):
    from besscalc.models import SimulationResult

    data = golden_b_result.model_dump(mode="json")
    data.pop("wear_cost")
    assert SimulationResult.model_validate(data).wear_cost is None
