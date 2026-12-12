"""Price-year scenarios (besscalc/price_scenarios.py, besscalc/historic_prices.py)."""

from __future__ import annotations

import dataclasses
import json

import numpy as np
import pandas as pd
import pytest
from golden_cases import GOLDEN_CASES

from besscalc import reuse
from besscalc.data import load_spot
from besscalc.economics import run_simulation
from besscalc.engine_options import EngineOptions
from besscalc.historic_prices import (
    _history,
    aligned_year,
    history_token,
    history_years,
    scenario_spot,
    weekday_shift,
)
from besscalc.price_scenarios import (
    PriceScenarioConfig,
    load_price_scenario_config,
    simulate_scenarios,
    wants_price_scenarios,
)
from besscalc.reuse import lifetime_key
from besscalc.simulate import _reference_token, simulate_lifetime

YEARS = (2021, 2022, 2023, 2024)


def _with_flag(request, flag=True):
    return request.model_copy(
        update={"scenario": request.scenario.model_copy(update={"price_scenarios": flag})}
    )


@pytest.fixture(scope="module")
def golden_b_result():
    return run_simulation(_with_flag(GOLDEN_CASES["b_pv_battery_dk1_n1"]()))


# ---- historic_prices: data, alignment, normalisation ---------------------------------


def test_history_covers_the_configured_years():
    assert history_years() == list(YEARS)
    df = _history(history_token())
    assert list(df.columns) == ["DK1", "DK2"]
    assert len(df) == 3 * 8760 + 8784  # 2024 is a leap year
    assert np.isfinite(df.to_numpy()).all()
    cfg_years = [d.year for d in load_price_scenario_config().scenarios]
    assert cfg_years == [*YEARS, 2025]


@pytest.mark.parametrize("year,shift", [(2021, -2), (2022, -3), (2023, 3), (2024, 2), (2025, 0)])
def test_weekday_shift(year, shift):
    assert weekday_shift(year, 2025) == shift
    src = pd.Timestamp(f"{year}-01-01") + pd.Timedelta(days=shift)
    assert src.weekday() == pd.Timestamp("2025-01-01").weekday()


@pytest.mark.parametrize("area", ["DK1", "DK2"])
@pytest.mark.parametrize("year", YEARS)
def test_alignment_matches_weekdays_and_wall_clock(area, year):
    """Every reference day carries one source day's prices, at the same local
    hour, on the same weekday and at most 3 days (+1 after the leap day, or a
    wrapped week at the year's ends) from the same date."""
    spot = load_spot(area)
    out = aligned_year(area, year, history_token())
    assert out.shape == (len(spot),) and np.isfinite(out).all()
    hourly = _history(history_token())[area]
    src = hourly[hourly.index.year == year]
    shift = weekday_shift(year, 2025)
    for ref_day in pd.date_range("2025-01-01", "2025-12-31", freq="7D").append(
        pd.DatetimeIndex(["2025-03-30", "2025-10-26", "2025-12-31", "2025-01-01"])
    ):
        i = ref_day.dayofyear - 1
        j = i + shift
        n_days = 366 if year == 2024 else 365
        j = j + 7 if j < 0 else (j - 7 if j >= n_days else j)
        src_day = pd.Timestamp(f"{year}-01-01") + pd.Timedelta(days=j)
        assert src_day.weekday() == ref_day.weekday()
        ref_slots = spot.index.normalize().tz_localize(None) == ref_day
        src_slots = src.index.normalize().tz_localize(None) == src_day
        got = out[ref_slots]
        want = src[src_slots]
        by_hour = want.groupby(want.index.hour).first()
        for t, value in zip(spot.index[ref_slots], got):
            if t.hour in by_hour.index:
                if t.dst() == pd.Timedelta(0) and t.hour == 2 and len(want[want.index.hour == 2]) == 2:
                    assert value == want[want.index.hour == 2].iloc[1]  # second 02:00 of Oct DST
                else:
                    assert value == by_hour[t.hour]
            else:  # March DST source day: the missing 02:00 takes 01:00
                assert t.hour == 2 and value == by_hour[1]


@pytest.mark.parametrize("area", ["DK1", "DK2"])
def test_normalisation_keeps_the_pattern_and_sets_the_reference_mean(area):
    ref = load_spot(area)
    target = ref.to_numpy().mean()
    for year in YEARS:
        spot, factor = scenario_spot(area, year, history_token())
        raw = aligned_year(area, year, history_token())
        assert spot.index.equals(ref.index)
        assert spot.to_numpy().mean() == pytest.approx(target, rel=1e-12)
        assert np.array_equal(spot.to_numpy(), raw * factor)
        assert 0.3 < factor < 1.3  # 2022 (crisis level) ~0.37; the others near 1
        # Hourly source years: held flat over every hour's four slots.
        values = spot.to_numpy()
        assert np.array_equal(np.repeat(values[::4], 4), values)
    same, factor = scenario_spot(area, 2025, history_token())
    assert factor == 1.0 and same.equals(ref)


def test_config_lists_ascending_years_with_2022_outside_the_range():
    cfg = load_price_scenario_config()
    assert [(d.year, d.in_range) for d in cfg.scenarios] == [
        (2021, True), (2022, False), (2023, True), (2024, True), (2025, True)
    ]
    assert all(d.note_da for d in cfg.scenarios) and cfg.method_da
    with pytest.raises(ValueError):
        PriceScenarioConfig.from_dict({"scenarios": [{"year": 2023, "note_da": "x"},
                                                     {"year": 2021, "note_da": "y"}]})
    with pytest.raises(ValueError):
        PriceScenarioConfig.from_dict({"scenarios": [{"year": 2022, "note_da": "x",
                                                      "in_range": False}]})


# ---- engine integration --------------------------------------------------------------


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


def test_reference_year_equals_headline_and_rest_unchanged(golden_b_result):
    request = GOLDEN_CASES["b_pv_battery_dk1_n1"]()
    plain = run_simulation(request).model_dump(mode="json")
    full = golden_b_result.model_dump(mode="json")
    # Everything but the new block, the echoed flag and one assumption line is unchanged.
    scenario_line = full["assumptions"].pop()
    assert scenario_line.startswith("Prisscenarier")
    assert "2022 (kun til sammenligning)" in scenario_line
    full.pop("price_scenarios")
    full["input_echo"]["scenario"].pop("price_scenarios")
    assert full == plain

    b = golden_b_result.strategies["price_optimized"]
    horizon = request.battery.lifetime_years
    ref = golden_b_result.price_scenarios.scenarios[-1]
    assert (ref.year, ref.reference, ref.in_range) == (2025, True, True)
    assert ref.normalisation_factor == 1.0
    fig = ref.strategies["price_optimized"]
    assert fig.year1_savings_dkk == b.year1.savings_total_dkk
    assert fig.annual_savings_dkk_avg == pytest.approx(b.lifetime.savings_total_dkk / horizon)
    assert fig.npv_dkk in (b.npv_dkk, b.npv_dkk_high)


@pytest.mark.parametrize("case", ["a_no_pv_dk2_radius", "b_pv_battery_dk1_n1"])
def test_price_years_differ_and_bracket_by_spread(case):
    result = run_simulation(_with_flag(GOLDEN_CASES[case]()))
    block = result.price_scenarios
    by_year = {s.year: s for s in block.scenarios}
    avg = {y: s.strategies["price_optimized"].annual_savings_dkk_avg for y, s in by_year.items()}
    assert len({round(v, 6) for v in avg.values()}) == 5  # every year its own result
    # B′ earns from intraday spreads: the calmest normalised year saves least.
    spreads = {y: s.daily_spread_dkk_kwh for y, s in by_year.items() if s.in_range}
    assert min(spreads, key=spreads.get) == min(
        (y for y in spreads), key=lambda y: avg[y]
    )
    for s in block.scenarios:
        for f in s.strategies.values():
            assert np.isfinite([f.year1_savings_dkk, f.annual_savings_dkk_avg, f.npv_dkk]).all()


def _cfg(sampling: bool) -> PriceScenarioConfig:
    return dataclasses.replace(load_price_scenario_config(), lifetime_sampling=sampling)


@pytest.mark.parametrize("case", ["a_no_pv_dk2_radius", "b_pv_battery_dk1_n1"])
def test_reference_year_without_sampling_reproduces_the_regular_run(case):
    request = GOLDEN_CASES[case]()
    raw = simulate_lifetime(request)
    runs = simulate_scenarios(request, _cfg(False), years=[2025])
    for name in ("self_consumption", "price_optimized"):
        for mine, ref in zip(runs[2025].years[name], raw.years[name]):
            assert mine.savings_total_dkk == pytest.approx(ref.savings_total_dkk, rel=1e-9, abs=1e-6)
        assert runs[2025].aging[name].soh == pytest.approx(raw.aging[name].soh, rel=1e-12)


@pytest.mark.parametrize("case", ["a_no_pv_dk2_radius", "b_pv_battery_dk1_n1"])
def test_lifetime_sampling_error_is_small(case):
    request = GOLDEN_CASES[case]()
    exact = simulate_scenarios(request, _cfg(False), years=[2021, 2022, 2024])
    sampled = simulate_scenarios(request, _cfg(True), years=[2021, 2022, 2024])
    for year in exact:
        for name in ("self_consumption", "price_optimized"):
            e = sum(r.savings_total_dkk for r in exact[year].years[name])
            s = sum(r.savings_total_dkk for r in sampled[year].years[name])
            assert s == pytest.approx(e, rel=0.002, abs=1.0), (year, name)
            # Year 1 is always simulated exactly.
            assert sampled[year].years[name][0] == exact[year].years[name][0]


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


def test_cache_key_follows_the_history_file(monkeypatch):
    """A regenerated history file must not reuse cached scenario runs."""
    from besscalc import price_scenarios

    request = _with_flag(GOLDEN_CASES["a_no_pv_dk2_radius"]())
    reuse.clear_lifetime_cache()
    run_simulation(request)
    misses = reuse.get_lifetime_cache().stats()["misses"]
    real = history_token()
    monkeypatch.setattr(price_scenarios, "history_token", lambda: (real[0], -1, real[2]))
    price_scenarios.cached_scenarios(request, load_price_scenario_config())
    assert reuse.get_lifetime_cache().stats()["misses"] > misses


def test_scenario_block_shape(golden_b_result):
    block = golden_b_result.price_scenarios
    assert [s.key for s in block.scenarios] == ["2021", "2022", "2023", "2024", "2025"]
    assert [s.label_da for s in block.scenarios] == ["2021", "2022", "2023", "2024", "2025"]
    assert block.range_years == [2021, 2023, 2024, 2025]
    assert block.reference_year == 2025
    assert [s.reference for s in block.scenarios] == [False, False, False, False, True]
    assert block.basis_strategy == "price_optimized"
    assert block.exact_years[0] == 1 and block.exact_years[-1] == 15
    assert block.note_da and block.method_da and all(s.description_da for s in block.scenarios)
    assert "energikrise" in block.scenarios[1].description_da
    assert "optimal" not in block.scenarios[0].strategies
    assert all(0.2 < s.daily_spread_dkk_kwh < 1.0 for s in block.scenarios)
