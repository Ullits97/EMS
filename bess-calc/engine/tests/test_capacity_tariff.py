"""Optional capacity-tariff (effektbetaling) scenario: charge math, peak-shaving
overlay guarantees, energy balance, and the disabled-means-identical contract."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from besscalc.capacity_tariff import (
    INF,
    CapacityDesign,
    _year1_setup,
    build_year_inputs,
    capacity_charge,
    demand_kw,
    optimise_peak_shaving,
    run_overlay,
)
from besscalc.capacity_tariff_models import load_capacity_tariffs
from besscalc.components.battery import Battery
from besscalc.data import STEP_HOURS
from besscalc.economics import run_simulation
from besscalc.models import BatterySpec, SimulationRequest
from besscalc.prices import vat_factor
from besscalc.simulate import run_year

TOL = 1e-6


def _design(**overrides) -> CapacityDesign:
    base = dict(
        id="t",
        name_da="test",
        measure="monthly",
        averaging_minutes=15,
        window_hours=frozenset(range(17, 21)),
        months=None,
        rate_dkk_per_kw=10.0,
    )
    base.update(overrides)
    return CapacityDesign(**base)


def _index(days: int = 62) -> pd.DatetimeIndex:
    return pd.date_range("2025-01-01", periods=days * 96, freq="15min", tz="Europe/Copenhagen")


# --- charge math -------------------------------------------------------------------


def test_config_designs_load_and_are_marked_unverified():
    cfg = load_capacity_tariffs()
    assert cfg["meta"]["default_design"] in cfg["designs"]
    for design_id, raw in cfg["designs"].items():
        assert raw["verified"] is False
        CapacityDesign.from_config(design_id)  # parses


def test_monthly_window_charge_hand_computed():
    idx = _index(59)  # Jan + Feb 2025
    imp = np.full(len(idx), 0.1)  # 0.4 kW everywhere
    jan_peak = (idx.month == 1) & (idx.hour == 18) & (idx.day == 10) & (idx.minute == 15)
    feb_peak = (idx.month == 2) & (idx.hour == 17) & (idx.day == 3) & (idx.minute == 0)
    outside = (idx.month == 1) & (idx.hour == 12) & (idx.day == 5) & (idx.minute == 0)
    imp[jan_peak] = 0.75  # 3 kW
    imp[feb_peak] = 0.5  # 2 kW
    imp[outside] = 2.5  # 10 kW, outside the window: ignored
    out = capacity_charge(imp, idx, _design(), vat=1.25)
    assert out.peaks_kw[0] == pytest.approx(3.0)
    assert out.peaks_kw[1] == pytest.approx(2.0)
    assert out.peaks_kw[2] is None
    assert out.total_dkk == pytest.approx(10.0 * (3.0 + 2.0) * 1.25)


def test_annual_hourly_charge_uses_hour_average_and_single_max():
    idx = _index(59)
    imp = np.zeros(len(idx))
    # one 15-min spike of 4 kW -> hourly average 1 kW
    imp[(idx.month == 1) & (idx.day == 2) & (idx.hour == 3) & (idx.minute == 0)] = 1.0
    # a full hour at 1.5 kW in February
    imp[(idx.month == 2) & (idx.day == 2) & (idx.hour == 8)] = 0.375
    design = _design(measure="annual", averaging_minutes=60, window_hours=None, rate_dkk_per_kw=300)
    demand = demand_kw(imp, idx, design)
    assert demand.max() == pytest.approx(1.5)
    out = capacity_charge(imp, idx, design, vat=1.0)
    assert out.peaks_kw[0] == pytest.approx(1.0)
    assert out.total_dkk == pytest.approx(300 * 1.5)


def test_winter_only_months_are_not_measured():
    idx = pd.date_range("2025-04-01", periods=30 * 96, freq="15min", tz="Europe/Copenhagen")
    out = capacity_charge(np.ones(len(idx)), idx, _design(months=frozenset({10, 11, 12, 1, 2, 3})))
    assert out.total_dkk == 0.0
    assert all(p is None for p in out.peaks_kw)


def test_hourly_average_handles_dst_fall_back():
    idx = pd.date_range("2025-10-26", periods=100, freq="15min", tz="Europe/Copenhagen")
    design = _design(averaging_minutes=60, window_hours=None)
    demand = demand_kw(np.full(100, 0.25), idx, design)
    assert np.allclose(demand, 1.0)  # 25 local clock hours, each a full hour of 1 kW


# --- overlay -----------------------------------------------------------------------


@pytest.fixture(scope="module")
def year_setup(request_no_pv_module):
    return _year1_setup(request_no_pv_module)


@pytest.fixture(scope="module")
def request_no_pv_module():
    from besscalc.models import ConsumptionSpec, SiteSpec

    return SimulationRequest(
        battery=BatterySpec(
            name="cap",
            capacity_kwh=10.0,
            power_kw=5.0,
            roundtrip_efficiency=0.92,
            depth_of_discharge=0.9,
            price_dkk_installed=50000,
        ),
        consumption=ConsumptionSpec(annual_kwh=8000.0, profile="base_ev"),
        site=SiteSpec(price_area="DK2", dso="radius"),
    )


@pytest.mark.parametrize("strategy", ["self_consumption", "price_optimized"])
def test_uncapped_overlay_reproduces_run_year(request_pv, strategy):
    _defaults, index, pv, load, prices, plans = _year1_setup(request_pv)
    inputs = build_year_inputs(index, pv, load, prices, _design())
    n = len(index)
    overlay = run_overlay(
        inputs, plans[strategy], Battery(request_pv.battery), np.full(n, INF), 0, n, TOL
    )
    ref = run_year(pv, load, prices, plans[strategy], Battery(request_pv.battery), TOL)
    assert overlay.cost_dkk == pytest.approx(ref.cost_dkk, abs=1e-6)
    assert overlay.import_kwh.sum() == pytest.approx(ref.import_kwh, abs=1e-6)
    assert overlay.arb_dkk == pytest.approx(ref.savings_arbitrage_dkk, abs=1e-6)


@pytest.mark.parametrize("design_id", list(load_capacity_tariffs()["designs"]))
@pytest.mark.parametrize("strategy", ["self_consumption", "price_optimized"])
def test_threshold_never_violated_while_battery_can_deliver(
    year_setup, request_no_pv_module, design_id, strategy
):
    """In every measured slot above the cap, the battery was the binding limit:
    either empty after the step or discharging at full power."""
    _defaults, index, pv, load, prices, plans = year_setup
    design = CapacityDesign.from_config(design_id)
    inputs = build_year_inputs(index, pv, load, prices, design)
    battery = Battery(request_no_pv_module.battery)
    run = optimise_peak_shaving(inputs, plans[strategy], battery, design, TOL)
    over = inputs.measured & (run.import_kwh > run.cap_kwh + 1e-9)
    empty = run.available_after_kwh <= 1e-9
    full_power = run.discharge_kwh >= battery.power_step_kwh - 1e-9
    assert not (over & ~empty & ~full_power).any()


def test_big_battery_holds_cap_everywhere(year_setup, request_no_pv_module):
    _defaults, index, pv, load, prices, plans = year_setup
    design = _design()
    inputs = build_year_inputs(index, pv, load, prices, design)
    spec = request_no_pv_module.battery.model_copy(update={"capacity_kwh": 60.0, "power_kw": 20.0})
    n = len(index)
    cap_kw = 0.5
    run = run_overlay(
        inputs,
        plans["self_consumption"],
        Battery(spec),
        np.full(n, cap_kw * STEP_HOURS),
        0,
        n,
        TOL,
    )
    measured_imports = run.import_kwh[inputs.measured]
    assert measured_imports.max() <= cap_kw * STEP_HOURS + 1e-9
    # and the cap really bound something (the no-battery peak is above it)
    assert inputs.residual[inputs.measured].max() > cap_kw * STEP_HOURS


@pytest.mark.parametrize("seed", range(4))
def test_energy_balance_invariant_random_overlays(request_pv, seed):
    """run_overlay raises EnergyBalanceError on any per-step violation; also
    check aggregate conservation for random caps."""
    rng = np.random.default_rng(seed)
    _defaults, index, pv, load, prices, plans = _year1_setup(request_pv)
    design = CapacityDesign.from_config(
        rng.choice(sorted(load_capacity_tariffs()["designs"]))
    )
    inputs = build_year_inputs(index, pv, load, prices, design)
    n = len(index)
    cap = rng.uniform(0.0, 0.6, n)
    battery = Battery(request_pv.battery)
    run = run_overlay(inputs, plans["price_optimized"], battery, cap, 0, n, TOL)
    assert run.import_kwh.min() >= -1e-9  # no battery-to-grid export
    assert np.isfinite(run.cost_dkk)
    # Aggregate: imports = residual load + grid charging - discharge, with
    # discharge bounded by what was stored (battery started empty).
    assert run.import_kwh.sum() >= inputs.residual.sum() - run.discharge_kwh.sum() - 1e-6
    assert run.discharge_kwh.max() <= battery.power_step_kwh + 1e-9


# --- end-to-end --------------------------------------------------------------------


def test_disabled_or_absent_is_identical(request_pv):
    base = run_simulation(request_pv)
    disabled = run_simulation(
        SimulationRequest.model_validate(
            {
                **request_pv.model_dump(),
                "capacity_tariff": {"design_id": "monthly_peak_17_21", "enabled": False},
            }
        )
    )
    assert base.capacity_tariff is None and disabled.capacity_tariff is None
    assert "capacity_tariff" not in base.model_dump_json()
    assert "capacity_tariff" not in base.input_echo.model_dump_json()
    assert base.strategies == disabled.strategies
    assert base.assumptions == disabled.assumptions


def test_enabled_scenario_result(request_pv):
    req = SimulationRequest.model_validate(
        {**request_pv.model_dump(), "capacity_tariff": {"design_id": "monthly_peak_17_21"}}
    )
    base = run_simulation(request_pv)
    res = run_simulation(req)
    ct = res.capacity_tariff
    assert ct is not None and ct.hypothetical
    # core economics untouched
    assert res.strategies == base.strategies
    assert res.assumptions[: len(base.assumptions)] == base.assumptions
    assert any("HYPOTETISK" in a for a in res.assumptions)
    for s in ct.strategies.values():
        assert s.charge_with_peak_shaving_dkk <= s.charge_with_battery_dkk + 1e-6
        assert s.net_extra_savings_dkk == pytest.approx(
            s.capacity_savings_dkk - s.lost_arbitrage_dkk
        )
        assert len(s.thresholds_kw) == 12
    assert ct.extra_savings_dkk_low <= ct.extra_savings_dkk_high + 1e-9
    assert vat_factor() > 1.0


def test_unknown_design_is_rejected(request_pv):
    with pytest.raises(ValueError):
        SimulationRequest.model_validate(
            {**request_pv.model_dump(), "capacity_tariff": {"design_id": "nope"}}
        )
