"""Sensitivity analysis: case ordering, tornado, envelope, approximation
error vs full lifetime runs, and runtime budget."""

import time

import pytest
from golden_cases import case_a_no_pv, case_b_pv_battery

from besscalc.economics import run_simulation
from besscalc.sensitivity import (
    MAX_APPROXIMATION_ERROR_PCT,
    analyse_sensitivity,
    other_tax_scenario,
    run_simulation_with_sensitivity,
)
from besscalc.simulate import clear_caches, simulate_lifetime


def _short(request, years):
    battery = request.battery.model_copy(update={"lifetime_years": years})
    return request.model_copy(update={"battery": battery})


def _npv(analysis, key, strategy="price_optimized"):
    case = next(c for c in analysis.cases if c.key == key)
    return case.strategies[strategy]


@pytest.fixture(scope="module")
def no_pv_analysis():
    return analyse_sensitivity(case_a_no_pv())


@pytest.fixture(scope="module")
def pv_analysis():
    return analyse_sensitivity(case_b_pv_battery())


def test_case_set_and_labels(no_pv_analysis):
    keys = [c.key for c in no_pv_analysis.cases]
    assert keys == [
        "base", "spot_low", "spot_high", "tariffs_low", "tariffs_high", "tax_other",
        "discount_low", "discount_high",
    ]
    assert all(c.label_da for c in no_pv_analysis.cases)
    assert [c.exact for c in no_pv_analysis.cases] == [
        True, False, False, False, False, False, True, True
    ]


def test_higher_spot_raises_arbitrage_savings_without_pv(no_pv_analysis):
    low = _npv(no_pv_analysis, "spot_low")
    base = _npv(no_pv_analysis, "base")
    high = _npv(no_pv_analysis, "spot_high")
    assert low.annual_savings_dkk_low < base.annual_savings_dkk_low < high.annual_savings_dkk_low
    assert low.npv_dkk < base.npv_dkk < high.npv_dkk
    # Strategy A cannot do anything without PV, in any case.
    for case in no_pv_analysis.cases:
        a_case = case.strategies["self_consumption"]
        assert a_case.annual_savings_dkk_low == pytest.approx(0.0, abs=1e-6)


def test_higher_tariffs_raise_self_consumption_value(pv_analysis):
    for strategy in ("self_consumption", "price_optimized"):
        low = _npv(pv_analysis, "tariffs_low", strategy).annual_savings_dkk_low
        base = _npv(pv_analysis, "base", strategy).annual_savings_dkk_low
        high = _npv(pv_analysis, "tariffs_high", strategy).annual_savings_dkk_low
        assert low < base < high


def test_full_elafgift_raises_savings_vs_reduced(pv_analysis):
    # Base is low_2026_27: the other scenario has full elafgift in 2026-27 too.
    assert _npv(pv_analysis, "tax_other").npv_dkk > _npv(pv_analysis, "base").npv_dkk


def test_discount_rate_cases_are_exact_rediscounting(pv_analysis):
    base = _npv(pv_analysis, "base")
    lo = _npv(pv_analysis, "discount_low")
    hi = _npv(pv_analysis, "discount_high")
    assert lo.annual_savings_dkk_low == base.annual_savings_dkk_low
    assert lo.npv_dkk > base.npv_dkk > hi.npv_dkk


def test_base_case_matches_main_result(request_pv):
    request = _short(request_pv, 3)
    result = run_simulation_with_sensitivity(request)
    b = result.strategies["price_optimized"]
    base = _npv(result.sensitivity, "base")
    assert base.npv_dkk == pytest.approx(b.npv_dkk, abs=1e-6)
    assert base.npv_dkk_high == pytest.approx(b.npv_dkk_high, abs=1e-6)
    assert base.payback_years_high == b.payback_years_high
    assert result.sensitivity.base_npv_dkk == pytest.approx(b.npv_dkk, abs=1e-6)
    # Main figures are unchanged by requesting the sensitivity block.
    plain = run_simulation(request)
    assert plain.sensitivity is None
    assert plain.strategies == result.strategies


def test_tornado_sorted_and_brackets_base(pv_analysis):
    bars = pv_analysis.tornado
    assert {b.driver for b in bars} == {"spot", "tariffs", "tax", "discount_rate"}
    swings = [b.swing_dkk for b in bars]
    assert swings == sorted(swings, reverse=True)
    for bar in bars:
        assert bar.npv_low_dkk <= pv_analysis.base_npv_dkk <= bar.npv_high_dkk
        assert bar.swing_dkk == pytest.approx(bar.npv_high_dkk - bar.npv_low_dkk)


def test_envelope_contains_every_price_case(pv_analysis):
    env = pv_analysis.price_uncertainty
    for case in pv_analysis.cases:
        if case.driver == "discount_rate":
            continue
        econ = case.strategies["price_optimized"]
        assert env.npv_dkk_low <= econ.npv_dkk <= env.npv_dkk_high
        assert env.annual_savings_dkk_low <= econ.annual_savings_dkk_low
        assert econ.annual_savings_dkk_high <= env.annual_savings_dkk_high
    assert env.annual_savings_dkk_low < env.annual_savings_dkk_high


def test_assumptions_describe_cases(pv_analysis):
    text = " ".join(pv_analysis.assumptions)
    for fragment in ("Spotpriser", "Nettariffer", "Afgiftsscenarie", "Diskonteringsrente",
                     "tilnærmelse", "konfidensinterval"):
        assert fragment in text


def test_other_tax_scenario_roundtrip():
    assert other_tax_scenario("low_2026_27") == "normalized_post_2027"
    assert other_tax_scenario("normalized_post_2027") == "low_2026_27"


@pytest.mark.parametrize(
    "scenario",
    [
        {},
        {"tax_scenario": "normalized_post_2027", "spot_escalation_rate": 0.03,
         "tariff_escalation_rate": 0.01},
    ],
)
def test_approximation_error_vs_full_runs(request_pv, scenario):
    request = _short(request_pv, 6)
    request = request.model_copy(
        update={"scenario": request.scenario.model_copy(update=scenario)}
    )
    raw = simulate_lifetime(request)
    approx = analyse_sensitivity(request, raw)
    full = analyse_sensitivity(request, raw, approximate=False)
    price = request.battery.price_dkk_installed
    for a, f in zip(approx.cases, full.cases):
        for strategy in ("self_consumption", "price_optimized"):
            ea, ef = a.strategies[strategy], f.strategies[strategy]
            for field in ("npv_dkk", "npv_dkk_high"):
                err_pct = abs(getattr(ea, field) - getattr(ef, field)) / price * 100
                assert err_pct < MAX_APPROXIMATION_ERROR_PCT, (a.key, strategy, field)
            # Year 1 of every case is simulated, never extrapolated.
            assert ea.savings_year1_dkk_high == pytest.approx(ef.savings_year1_dkk_high)


def test_sensitivity_runtime_below_base_lifetime(request_pv):
    clear_caches()  # both timings below start without cached plans
    t0 = time.perf_counter()
    raw = simulate_lifetime(request_pv)
    base_s = time.perf_counter() - t0
    t0 = time.perf_counter()
    analyse_sensitivity(request_pv, raw)
    sens_s = time.perf_counter() - t0
    # Full runs per case would cost ~5x base. The shortcut simulates only a
    # few sample years per case, but each needs its own strategy-B plan
    # (thresholds follow absolute prices), so it costs about one cold base run.
    assert sens_s < 2.0 * base_s, (sens_s, base_s)
