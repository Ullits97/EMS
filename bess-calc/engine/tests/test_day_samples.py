"""Optional day samples (request flag `include_day_samples`)."""

from __future__ import annotations

import numpy as np
import pytest

from besscalc.components.battery import Battery
from besscalc.components.consumption import consumption_series
from besscalc.components.pv import pv_generation
from besscalc.data import STEP_HOURS, load_defaults, load_spot
from besscalc.day_samples import SLOTS_PER_DAY, select_days
from besscalc.economics import run_simulation
from besscalc.prices import build_prices
from besscalc.simulate import _day_start_indices, build_year_plan, make_strategies, run_year

TOL = 96 * 0.001 * 3  # rounding to 3 decimals on up to 3 terms per slot


def _short(request, flag: bool):
    """Same request with a 2-year horizon (fast) and the flag set."""
    data = request.model_dump()
    data["battery"]["lifetime_years"] = 2
    data["include_day_samples"] = flag
    return type(request).model_validate(data)


@pytest.fixture
def results_pv(request_pv):
    off = run_simulation(_short(request_pv, False))
    on = run_simulation(_short(request_pv, True))
    return off, on


def test_flag_off_has_no_new_keys(request_pv):
    result = run_simulation(_short(request_pv, False))
    dumped = result.model_dump(mode="json")
    assert "day_samples" not in dumped
    assert "include_day_samples" not in dumped["input_echo"]


def test_flag_does_not_change_results(results_pv):
    off, on = results_pv
    on_dump = on.model_dump(mode="json")
    assert on_dump.pop("day_samples")
    assert on_dump["input_echo"].pop("include_day_samples") is True
    assert on_dump == off.model_dump(mode="json")


def test_shape_and_kinds(results_pv):
    _, on = results_pv
    days = on.day_samples.days
    assert [d.kind for d in days] == ["sunny_summer", "dark_winter", "max_spread"]
    assert len({d.date for d in days}) == 3
    for day in days:
        for series in (day.price_dkk_kwh, day.load_kwh, day.pv_kwh):
            assert len(series) == SLOTS_PER_DAY
        assert set(day.strategies) == {"self_consumption", "price_optimized"}
        for s in day.strategies.values():
            for series in s.model_dump().values():
                assert len(series) == SLOTS_PER_DAY
                assert all(round(v, 3) == v for v in series)
            assert all(0.0 <= v <= 100.0 for v in s.soc_pct)


def test_bus_energy_balance_per_sample_day(results_pv):
    _, on = results_pv
    for day in on.day_samples.days:
        for s in day.strategies.values():
            lhs = sum(day.pv_kwh) + sum(s.grid_import_kwh) + sum(s.discharge_kwh)
            rhs = sum(day.load_kwh) + sum(s.grid_export_kwh) + sum(s.charge_kwh)
            assert lhs == pytest.approx(rhs, abs=TOL), (day.kind, lhs, rhs)


def test_no_pv_skips_sunny_day(request_no_pv):
    result = run_simulation(_short(request_no_pv, True))
    kinds = [d.kind for d in result.day_samples.days]
    assert kinds == ["dark_winter", "max_spread"]
    for day in result.day_samples.days:
        assert sum(day.pv_kwh) == 0.0


def test_day_selection_deterministic(request_pv):
    a = run_simulation(_short(request_pv, True)).day_samples
    b = run_simulation(_short(request_pv, True)).day_samples
    assert a.model_dump_json() == b.model_dump_json()


def _year1_inputs(request):
    spot = load_spot(request.site.price_area)
    n = len(spot)
    pv = pv_generation(request.pv, n)
    load = consumption_series(request.consumption, n)
    prices = build_prices(spot, request.site, request.scenario.tax_scenario,
                          int(load_defaults()["start_year"]))
    return spot.index, pv, load, prices


def test_select_days_rules(request_pv):
    index, pv, load, prices = _year1_inputs(request_pv)
    picked = dict(select_days(index, pv, load, prices.buy))
    starts = _day_start_indices(index)
    counts = np.diff(list(starts) + [len(index)])
    full = [int(s) for s, c in zip(starts, counts) if c == SLOTS_PER_DAY]

    def day_sum(arr, s):
        return arr[s : s + SLOTS_PER_DAY].sum()

    summer = [s for s in full if index[s].month in (6, 7, 8)]
    assert day_sum(pv, picked["sunny_summer"]) == max(day_sum(pv, s) for s in summer)
    winter = [s for s in full if index[s].month in (12, 1, 2) and index[s].weekday() < 5]
    assert picked["dark_winter"] in winter
    assert day_sum(pv, picked["dark_winter"]) == min(day_sum(pv, s) for s in winter)
    spread = {s: np.ptp(prices.buy[s : s + SLOTS_PER_DAY]) for s in full}
    others = {picked["sunny_summer"], picked["dark_winter"]}
    assert spread[picked["max_spread"]] == max(v for s, v in spread.items() if s not in others)


def test_trace_matches_simulation_totals(request_pv):
    """The hook records exactly what the simulation books: per-step trace
    totals equal the YearRun totals, and the battery state at the end of the
    trace equals the battery after the run."""
    index, pv, load, prices = _year1_inputs(request_pv)
    tol = float(load_defaults()["energy_balance_tolerance_kwh"])
    for strategy in make_strategies(roundtrip_efficiency=request_pv.battery.roundtrip_efficiency):
        plan = build_year_plan(prices.buy, pv, load, _day_start_indices(index), strategy)
        plain = run_year(pv, load, prices, plan, Battery(request_pv.battery, 1.0, STEP_HOURS), tol)
        battery = Battery(request_pv.battery, 1.0, STEP_HOURS)
        trace: list = []
        traced = run_year(pv, load, prices, plan, battery, tol, trace=trace)
        assert traced == plain  # the hook never changes results
        arr = np.asarray(trace)
        assert arr.shape == (len(index), 5)
        assert arr[:, 0].sum() == pytest.approx(plain.charge_kwh)
        assert arr[:, 1].sum() == pytest.approx(plain.discharge_kwh)
        assert arr[:, 2].sum() == pytest.approx(plain.import_kwh)
        assert arr[:, 3].sum() == pytest.approx(plain.export_kwh)
        assert arr[-1, 4] == battery.soc
        # per-step bus balance: pv + import + discharge == load + export + charge
        np.testing.assert_allclose(pv + arr[:, 2] + arr[:, 1], load + arr[:, 3] + arr[:, 0],
                                   atol=1e-9)


def test_sample_day_matches_trace(request_pv):
    """Sample-day series are the rounded year-1 trace for that day."""
    index, pv, load, prices = _year1_inputs(request_pv)
    tol = float(load_defaults()["energy_balance_tolerance_kwh"])
    result = run_simulation(_short(request_pv, True))
    strategy = make_strategies(roundtrip_efficiency=request_pv.battery.roundtrip_efficiency)[1]
    plan = build_year_plan(prices.buy, pv, load, _day_start_indices(index), strategy)
    trace: list = []
    run_year(pv, load, prices, plan, Battery(request_pv.battery, 1.0, STEP_HOURS), tol, trace=trace)
    arr = np.asarray(trace)
    dates = np.asarray([ts.date().isoformat() for ts in index])
    for day in result.day_samples.days:
        sl = np.flatnonzero(dates == day.date)
        s = day.strategies[strategy.name]
        np.testing.assert_allclose(s.grid_import_kwh, arr[sl, 2], atol=6e-4)
        np.testing.assert_allclose(s.discharge_kwh, arr[sl, 1], atol=6e-4)
        np.testing.assert_allclose(day.price_dkk_kwh, prices.buy[sl], atol=6e-4)
