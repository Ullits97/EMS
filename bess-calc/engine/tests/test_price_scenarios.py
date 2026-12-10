"""Low / middle / high price scenarios (besscalc/price_scenarios.py)."""

from __future__ import annotations

import dataclasses
import json

import numpy as np
import pytest
from golden_cases import GOLDEN_CASES

from besscalc import reuse
from besscalc.data import load_spot
from besscalc.economics import run_simulation
from besscalc.engine_options import EngineOptions
from besscalc.price_scenarios import (
    load_price_scenario_config,
    scale_intraday,
    simulate_scenarios,
    wants_price_scenarios,
)
from besscalc.reuse import lifetime_key
from besscalc.simulate import _day_start_indices, _reference_token, simulate_lifetime


def _with_flag(request, flag=True):
    return request.model_copy(
        update={"scenario": request.scenario.model_copy(update={"price_scenarios": flag})}
    )


@pytest.fixture(scope="module")
def golden_b_result():
    return run_simulation(_with_flag(GOLDEN_CASES["b_pv_battery_dk1_n1"]()))


def test_scale_intraday_keeps_day_means_and_scales_spreads():
    spot = load_spot("DK1")
    values = spot.to_numpy(dtype=float)
    starts = _day_start_indices(spot.index)
    bounds = [int(s) for s in starts] + [len(values)]
    for factor in (0.8, 1.2):
        scaled = scale_intraday(values, starts, factor)
        for lo, hi in zip(bounds[:-1], bounds[1:]):
            day, new = values[lo:hi], scaled[lo:hi]
            assert new.mean() == pytest.approx(day.mean(), abs=1e-12)
            assert np.ptp(new) == pytest.approx(factor * np.ptp(day), abs=1e-12)
    assert np.allclose(scale_intraday(values, starts, 1.0), values, rtol=0, atol=1e-15)


def test_config_middle_is_reference_and_factors_bracket_it():
    cfg = load_price_scenario_config()
    low, middle, high = cfg.scenarios
    assert (low.key, middle.key, high.key) == ("low", "middle", "high")
    assert middle.volatility_factor == 1.0
    assert 0 < low.volatility_factor < 1.0 < high.volatility_factor


def test_opt_in_only():
    request = GOLDEN_CASES["a_no_pv_dk2_radius"]()
    plain = run_simulation(request)
    assert plain.price_scenarios is None
    dumped = plain.model_dump(mode="json")
    assert "price_scenarios" not in dumped
    assert "price_scenarios" not in dumped["input_echo"]["scenario"]
    assert run_simulation(_with_flag(request, False)).price_scenarios is None
    assert not wants_price_scenarios(_with_flag(request), EngineOptions())


def test_flag_is_economic_only_for_the_lifetime_cache():
    request = GOLDEN_CASES["b_pv_battery_dk1_n1"]()
    token = _reference_token(request.site.price_area)
    assert lifetime_key(request, token) == lifetime_key(_with_flag(request), token)


def test_middle_equals_headline_and_rest_unchanged(golden_b_result):
    request = GOLDEN_CASES["b_pv_battery_dk1_n1"]()
    plain = run_simulation(request).model_dump(mode="json")
    full = golden_b_result.model_dump(mode="json")
    # Everything but the new block, the echoed flag and one assumption line is unchanged.
    scenario_line = full["assumptions"].pop()
    assert scenario_line.startswith("Prisscenarier")
    full.pop("price_scenarios")
    full["input_echo"]["scenario"].pop("price_scenarios")
    assert full == plain

    b = golden_b_result.strategies["price_optimized"]
    horizon = request.battery.lifetime_years
    middle = golden_b_result.price_scenarios.scenarios[1]
    assert middle.key == "middle"
    fig = middle.strategies["price_optimized"]
    assert fig.year1_savings_dkk == b.year1.savings_total_dkk
    assert fig.annual_savings_dkk_avg == pytest.approx(b.lifetime.savings_total_dkk / horizon)
    assert fig.npv_dkk in (b.npv_dkk, b.npv_dkk_high)


@pytest.mark.parametrize("case", ["a_no_pv_dk2_radius", "b_pv_battery_dk1_n1"])
def test_more_volatility_saves_more(case):
    result = run_simulation(_with_flag(GOLDEN_CASES[case]()))
    low, middle, high = result.price_scenarios.scenarios
    for name in ("self_consumption", "price_optimized"):
        lo, mid, hi = (s.strategies[name] for s in (low, middle, high))
        assert lo.annual_savings_dkk_avg <= mid.annual_savings_dkk_avg + 1e-6
        assert mid.annual_savings_dkk_avg <= hi.annual_savings_dkk_avg + 1e-6
        assert lo.npv_dkk <= mid.npv_dkk + 1e-6 <= hi.npv_dkk + 2e-6
    b = [s.strategies["price_optimized"].annual_savings_dkk_avg for s in (low, middle, high)]
    assert b[0] < b[1] < b[2]  # B′ earns from intraday spreads


def _cfg(sampling: bool, factors=(0.8, 1.0, 1.2)):
    cfg = load_price_scenario_config()
    defs = tuple(
        dataclasses.replace(d, volatility_factor=f) for d, f in zip(cfg.scenarios, factors)
    )
    return dataclasses.replace(cfg, scenarios=defs, lifetime_sampling=sampling)


@pytest.mark.parametrize("case", ["a_no_pv_dk2_radius", "b_pv_battery_dk1_n1"])
def test_unit_factor_without_sampling_reproduces_the_regular_run(case):
    request = GOLDEN_CASES[case]()
    raw = simulate_lifetime(request)
    runs = simulate_scenarios(request, _cfg(False, (1.0, 1.0, 1.0)))
    for name in ("self_consumption", "price_optimized"):
        for mine, ref in zip(runs["low"].years[name], raw.years[name]):
            assert mine.savings_total_dkk == pytest.approx(ref.savings_total_dkk, rel=1e-9, abs=1e-6)
        assert runs["low"].aging[name].soh == pytest.approx(raw.aging[name].soh, rel=1e-12)


@pytest.mark.parametrize("case", ["a_no_pv_dk2_radius", "b_pv_battery_dk1_n1"])
def test_lifetime_sampling_error_is_small(case):
    request = GOLDEN_CASES[case]()
    exact = simulate_scenarios(request, _cfg(False))
    sampled = simulate_scenarios(request, _cfg(True))
    for which in ("low", "high"):
        for name in ("self_consumption", "price_optimized"):
            e = sum(r.savings_total_dkk for r in exact[which].years[name])
            s = sum(r.savings_total_dkk for r in sampled[which].years[name])
            assert s == pytest.approx(e, rel=0.002, abs=1.0), (which, name)
            # Year 1 is always simulated exactly.
            assert sampled[which].years[name][0] == exact[which].years[name][0]


def test_cache_reuses_scenarios_and_matches_uncached():
    request = _with_flag(GOLDEN_CASES["a_no_pv_dk2_radius"]())
    reuse.clear_lifetime_cache()
    first = run_simulation(request).model_dump(mode="json")
    misses = reuse.get_lifetime_cache().stats()["misses"]
    again = run_simulation(
        request.model_copy(
            update={"battery": request.battery.model_copy(update={"price_dkk_installed": 50000.0})}
        )
    )
    assert reuse.get_lifetime_cache().stats()["misses"] == misses  # all hits
    assert again.price_scenarios.scenarios[0].strategies["price_optimized"].npv_dkk == (
        pytest.approx(first["price_scenarios"]["scenarios"][0]["strategies"]["price_optimized"]
                      ["npv_dkk"] - 5000.0)
    )
    reuse.set_enabled(False)
    try:
        plain = run_simulation(request).model_dump(mode="json")
    finally:
        reuse.set_enabled(True)
    assert json.dumps(plain, sort_keys=True) == json.dumps(first, sort_keys=True)


def test_scenario_block_shape(golden_b_result):
    block = golden_b_result.price_scenarios
    assert [s.key for s in block.scenarios] == ["low", "middle", "high"]
    assert [s.label_da for s in block.scenarios] == ["Lav", "Middel", "Høj"]
    assert block.basis_strategy == "price_optimized"
    assert block.exact_years[0] == 1 and block.exact_years[-1] == 15
    assert block.note_da and all(s.description_da for s in block.scenarios)
    assert "optimal" not in block.scenarios[0].strategies
