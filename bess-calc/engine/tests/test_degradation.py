"""Degradation: combined calendar + cycle aging per strategy (SPEC §7.3/§11).

Ported from claude/plus (degradation.py) onto the clean branch: every
strategy ages along its own path, so capacity fades with throughput.
"""

import pytest

from besscalc.degradation import (
    EOL_SOH,
    SOH_FLOOR,
    AgingPath,
    age_one_year,
    end_of_life_year,
    equivalent_full_cycles,
    soh_schedule,
)
from besscalc.economics import run_simulation
from besscalc.models import ScenarioConfig
from besscalc.simulate import simulate_lifetime


def test_calendar_only_when_no_cycles():
    soh = soh_schedule([0.0] * 15, calendar_rate=0.015, cycle_life=6000)
    assert len(soh) == 16
    for year, value in enumerate(soh):
        assert value == pytest.approx(1.0 - 0.015 * year)


def test_cycle_term_scales_with_throughput():
    base = age_one_year(1.0, 0.0, 0.0, 6000)
    one = age_one_year(1.0, 300.0, 0.0, 6000)
    two = age_one_year(1.0, 600.0, 0.0, 6000)
    assert base.cycle_loss == 0.0
    assert one.cycle_loss == pytest.approx(300 * 0.20 / 6000)
    assert two.cycle_loss == pytest.approx(2 * one.cycle_loss)
    assert two.soh_next < one.soh_next < base.soh_next


def test_rated_cycle_life_reaches_eol_threshold():
    # cycle_life cycles with no calendar aging lands exactly on 80% SoH.
    soh = soh_schedule([1000.0] * 6, calendar_rate=0.0, cycle_life=6000)
    assert soh[-1] == pytest.approx(EOL_SOH)
    assert end_of_life_year(soh) == 6


def test_calendar_and_cycle_losses_add():
    step = age_one_year(0.9, 500.0, 0.02, 5000)
    assert step.calendar_loss == pytest.approx(0.02)
    assert step.cycle_loss == pytest.approx(500 * 0.2 / 5000)
    assert step.soh_next == pytest.approx(0.9 - 0.02 - 0.02)


def test_floor_respected():
    soh = soh_schedule([5000.0] * 20, calendar_rate=0.05, cycle_life=3000)
    assert min(soh) == pytest.approx(SOH_FLOOR)
    assert all(v >= SOH_FLOOR - 1e-12 for v in soh)
    path = AgingPath.start()
    for _ in range(20):
        path.advance(5000.0, 0.05, 3000)
    # Reported losses are those actually applied, so they reconcile with SoH.
    assert 1.0 - path.calendar_loss - path.cycle_loss == pytest.approx(path.soh[-1])


def test_end_of_life_year_none_when_never_reached():
    assert end_of_life_year([1.0, 0.99, 0.98]) is None


def test_equivalent_full_cycles():
    assert equivalent_full_cycles(900.0, 9.0) == pytest.approx(100.0)
    assert equivalent_full_cycles(10.0, 0.0) == 0.0
    assert equivalent_full_cycles(-1.0, 9.0) == 0.0


def test_capacity_fades_with_throughput(request_pv):
    """The strategy that cycles more loses more capacity, and the smaller
    capacity feeds back into its later years (less energy moved)."""
    raw = simulate_lifetime(request_pv)
    horizon = request_pv.battery.lifetime_years
    for name, path in raw.aging.items():
        assert len(path.soh) == horizon + 1
        assert len(path.efc) == horizon
        assert all(a >= b for a, b in zip(path.soh, path.soh[1:])), name
        assert path.efc[0] > 0
    a = raw.aging["self_consumption"]
    b = raw.aging["price_optimized"]
    assert b.efc[0] > a.efc[0]
    assert b.soh[-1] < a.soh[-1]
    # Cycle term on top of calendar aging: below the calendar-only schedule.
    calendar_only = 1.0 - request_pv.battery.calendar_degradation_pct_yr / 100.0 * horizon
    assert b.soh[-1] < calendar_only - 0.05


def test_shorter_cycle_life_fades_faster_and_earns_less(request_pv):
    weak = request_pv.model_copy(
        update={"battery": request_pv.battery.model_copy(update={"cycle_life": 3000})}
    )
    base = simulate_lifetime(request_pv)
    worse = simulate_lifetime(weak)
    for name in ("self_consumption", "price_optimized"):
        assert worse.aging[name].soh[-1] < base.aging[name].soh[-1]
        # Year 1 is identical (new battery); later years move less energy.
        assert worse.years[name][0] == base.years[name][0]
        assert worse.years[name][-1].discharge_kwh < base.years[name][-1].discharge_kwh


def test_efc_matches_storage_side_throughput(request_pv):
    raw = simulate_lifetime(request_pv)
    bat = request_pv.battery
    eff = bat.roundtrip_efficiency**0.5
    usable_y1 = bat.capacity_kwh * bat.depth_of_discharge
    for name, years in raw.years.items():
        expected = years[0].discharge_kwh / eff / usable_y1
        assert raw.aging[name].efc[0] == pytest.approx(expected)


def test_no_pv_self_consumption_is_calendar_only(request_no_pv):
    # Strategy A cannot cycle without PV: pure calendar aging.
    result = run_simulation(request_no_pv)
    deg = result.strategies["self_consumption"].degradation
    rate = request_no_pv.battery.calendar_degradation_pct_yr
    assert deg.equivalent_full_cycles_total == pytest.approx(0.0)
    assert deg.capacity_loss_cycle_pct == pytest.approx(0.0)
    for year, value in enumerate(deg.soh_by_year_pct):
        assert value == pytest.approx(100.0 - rate * year, abs=1e-3)


def test_degradation_summary_fields(request_pv):
    result = run_simulation(request_pv)
    horizon = request_pv.battery.lifetime_years
    assert set(result.strategies) == {"self_consumption", "price_optimized", "optimal"}
    for s in result.strategies.values():
        deg = s.degradation
        assert len(deg.soh_by_year_pct) == horizon
        assert deg.soh_by_year_pct[0] == pytest.approx(100.0)
        assert deg.equivalent_full_cycles_avg == pytest.approx(
            deg.equivalent_full_cycles_total / horizon
        )
        assert deg.cycle_life_used_pct == pytest.approx(
            deg.equivalent_full_cycles_total / request_pv.battery.cycle_life * 100
        )
        assert 100.0 - deg.capacity_loss_calendar_pct - deg.capacity_loss_cycle_pct == (
            pytest.approx(deg.soh_end_of_life_pct)
        )
        assert deg.reaches_end_of_life == (deg.end_of_life_year is not None)
        if deg.end_of_life_year is not None:
            assert 1 <= deg.end_of_life_year <= horizon
    a = result.strategies["self_consumption"].degradation
    b = result.strategies["price_optimized"].degradation
    assert b.soh_end_of_life_pct < a.soh_end_of_life_pct


def test_intervals_sorted_with_degradation(request_pv):
    result = run_simulation(request_pv)
    for s in result.strategies.values():
        assert s.annual_savings_dkk_low <= s.annual_savings_dkk_high
        assert s.npv_dkk <= s.npv_dkk_high


def test_assumptions_describe_cycle_aging(request_pv):
    req = request_pv.model_copy(update={"scenario": ScenarioConfig(optimal_dispatch=False)})
    joined = " ".join(run_simulation(req).assumptions)
    assert "cyklusaldring" in joined
    assert "Prisoptimeret styring: ca." in joined
    assert "Standardstyring: ca." in joined
    assert "Optimal styring" not in joined
