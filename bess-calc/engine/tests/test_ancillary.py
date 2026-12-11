"""Ancillary services via an aggregator (ancillary.py / ancillary_sim.py).

Opt-in: without an `ancillary` block nothing changes (the goldens in
test_golden.py pin that); with it, the reservation must narrow the power and
SoC window the household dispatch may use, and the revenue must follow the
documented formula.
"""

from __future__ import annotations

import numpy as np
import pytest
from golden_cases import GOLDEN_CASES
from pydantic import ValidationError

from besscalc import reuse
from besscalc.ancillary import load_ancillary_config
from besscalc.ancillary_sim import (
    load_ancillary_meta,
    load_capacity_prices,
    price_factors,
    reserved_mask,
    year1_price_scale,
)
from besscalc.economics import run_simulation
from besscalc.models import SimulationRequest
from besscalc.simulate import LifetimeInputs, request_strategies


def _with(request: SimulationRequest, **spec) -> SimulationRequest:
    return SimulationRequest.model_validate({**request.model_dump(mode="json"), "ancillary": spec})


@pytest.fixture(scope="module")
def golden_b() -> SimulationRequest:
    return GOLDEN_CASES["b_pv_battery_dk1_n1"]()


@pytest.fixture(scope="module")
def fcr_result(golden_b):
    return run_simulation(golden_b), run_simulation(_with(golden_b, market="fcr_dk1"))


# ------------------------------------------------------------------ off by default


def test_off_by_default_serializes_without_the_block(golden_b):
    assert "ancillary" not in golden_b.model_dump(mode="json")
    result = run_simulation(golden_b).model_dump(mode="json")
    assert "ancillary" not in result
    assert "ancillary" not in result["input_echo"]


def test_headline_figures_are_the_battery_alone(fcr_result):
    base, anc = fcr_result
    assert anc.strategies == base.strategies
    assert anc.pv_economics == base.pv_economics
    assert anc.assumptions[: len(base.assumptions)] == base.assumptions
    assert any(a.startswith("Systemydelser:") for a in anc.assumptions[len(base.assumptions) :])
    assert anc.input_echo.ancillary is not None and anc.input_echo.ancillary.market == "fcr_dk1"


# ---------------------------------------------------------------- physics


def _reserved_trace(request: SimulationRequest, strategy_index: int):
    life = LifetimeInputs(request)
    strategy = request_strategies(request)[strategy_index]
    _, ctx = life.plan_and_context(strategy, 0.0, None)
    battery = life.battery(1.0)
    plan = life.ancillary
    trace = plan.dispatch(ctx, battery)
    return life, plan, plan.limits(life.battery(1.0)), trace


@pytest.mark.parametrize("strategy_index", [0, 1])  # A and B′
def test_reservation_caps_power_and_narrows_soc_window(golden_b, strategy_index):
    request = _with(golden_b, market="fcr_dk1")
    life, plan, lim, trace = _reserved_trace(request, strategy_index)
    battery = life.battery(1.0)
    res = plan.reservation
    assert res.reserved_kw == 2.5 and res.source == "default"
    # 5 kW battery, FCR: 1.25 x 2.5 kW kept free each way -> 1.875 kW = 0.46875 kWh/15 min.
    assert lim.charge_step.max() == pytest.approx(0.46875)
    assert lim.discharge_step.max() == pytest.approx(0.46875)
    floor = res.energy_up_kwh / battery.efficiency
    margin = res.energy_down_kwh * battery.efficiency
    assert lim.soc_lo.min() == pytest.approx(battery.soc_min + floor)
    assert lim.soc_hi.max() == pytest.approx(battery.soc_max - margin)

    t = trace.t
    assert len(t) > 1000
    assert (trace.c_pv + trace.c_g <= lim.charge_step[t] + 1e-12).all()
    assert (trace.d <= lim.discharge_step[t] + 1e-12).all()
    settled = t >= 8  # the year starts empty: the first slots top up to the floor
    assert (trace.soc_after[settled] >= lim.soc_lo[t][settled] - 1e-9).all()
    assert (trace.soc_after <= lim.soc_hi[t] + 1e-9).all()


def test_night_window_only_limits_reserved_hours(golden_b):
    request = _with(golden_b, market="fcr_dk1", start_hour=22, end_hour=6, days="weekdays")
    life = LifetimeInputs(request)
    plan = life.ancillary
    hours = np.asarray(life.index.hour)
    weekday = np.asarray(life.index.weekday)
    expected = ((hours >= 22) | (hours < 6)) & (weekday < 5)
    assert (plan.mask == expected).all()
    lim = plan.limits(life.battery(1.0))
    ps = life.battery(1.0).power_step_kwh
    assert (lim.charge_step[~plan.mask] == ps).all()
    assert (lim.charge_step[plan.mask] < ps).all()


def test_reservation_costs_household_value_and_adds_wear(fcr_result):
    _, anc = fcr_result
    for name, effect in anc.ancillary.strategies.items():
        assert effect.lost_value_dkk_avg > 0, name
        assert effect.savings_with_dkk_year1 < effect.savings_without_dkk_year1, name
        assert effect.equivalent_full_cycles_avg_with > effect.equivalent_full_cycles_avg_without
        assert effect.soh_end_of_life_pct_with < effect.soh_end_of_life_pct_without
    assert set(anc.ancillary.strategies) == {"self_consumption", "price_optimized", "optimal"}


def test_up_only_market_keeps_energy_but_not_headroom(golden_b):
    dk2 = golden_b.model_copy(
        update={"site": golden_b.site.model_copy(update={"price_area": "DK2", "dso": "radius"})}
    )
    life = LifetimeInputs(_with(dk2, market="fcr_d_up_dk2", reserved_kw=3.0))
    battery = life.battery(1.0)
    lim = life.ancillary.limits(battery)
    # FCR-D up: 3 kW discharge kept free, 0.2 x 3 kW charge; 20 min energy stored, no headroom.
    assert lim.discharge_step.min() == pytest.approx((5.0 - 3.0) * 0.25)
    assert lim.charge_step.min() == pytest.approx((5.0 - 0.6) * 0.25)
    assert lim.soc_lo.min() == pytest.approx(battery.soc_min + 1.0 / battery.efficiency)
    assert lim.soc_hi.max() == pytest.approx(battery.soc_max)


# ---------------------------------------------------------------- revenue


def test_revenue_formula(golden_b):
    spec = dict(
        market="fcr_dk1",
        reserved_kw=2.0,
        aggregator_share=0.3,
        fixed_fee_dkk_yr=120.0,
        start_hour=22,
        end_hour=6,
    )
    result = run_simulation(_with(golden_b, **spec)).ancillary
    life = LifetimeInputs(golden_b)
    mask = reserved_mask(life.index, 22, 6, "all")
    prices = load_capacity_prices("fcr_dk1")[mask]
    gross_ref = float(prices.sum()) * 2.0 / 1000.0 * 0.25
    cfg = load_ancillary_config()
    scale = year1_price_scale("fcr_dk1", life.reference_year, life.start_year)
    factors = price_factors(scale, 15, cfg.annual_decline, cfg.floor_share)

    assert result.reserved_hours_per_year == pytest.approx(mask.sum() * 0.25)
    assert result.price_factor_by_year == pytest.approx(factors)
    assert result.revenue_gross_dkk_year1 == pytest.approx(gross_ref * scale, rel=1e-9)
    assert result.revenue_net_dkk_year1 == pytest.approx(gross_ref * scale * 0.7 - 120.0, rel=1e-9)
    assert result.revenue_net_dkk_by_year == pytest.approx(
        [gross_ref * f * 0.7 - 120.0 for f in factors], rel=1e-9
    )
    assert result.ancillary_net_dkk_year1 == pytest.approx(
        result.revenue_net_dkk_year1 - result.activation_cost_dkk_year1
    )
    # Activated energy: load factor x reserved power x hours.
    hours = mask.sum() * 0.25
    assert result.activation_kwh_up_per_year == pytest.approx(2.0 * 0.022 * hours)
    assert result.activation_kwh_down_per_year == pytest.approx(2.0 * 0.020 * hours)
    for effect in result.strategies.values():
        assert effect.net_gain_dkk_avg == pytest.approx(
            result.ancillary_net_dkk_avg - effect.lost_value_dkk_avg
        )
        assert effect.total_with_ancillary_dkk_avg == pytest.approx(
            effect.savings_with_dkk_avg + result.ancillary_net_dkk_avg
        )


def test_price_assumption_declines_to_floor():
    factors = price_factors(1.2, 15, 0.2, 0.5)
    assert factors[0] == pytest.approx(1.2)
    assert all(b < a for a, b in zip(factors, factors[1:]))
    assert factors[-1] > 0.6 and factors[-1] < 0.65


def test_capacity_price_data_is_real_and_complete():
    meta = load_ancillary_meta()
    assert meta["reference_year"] == 2025
    for column in ("fcr_dk1", "fcr_d_up_dk2", "fcr_d_down_dk2"):
        values = load_capacity_prices(column)
        assert len(values) == 35040 and np.isfinite(values).all() and (values >= 0).all()
        assert meta["hours_filled"][column] < 24


# ---------------------------------------------------------------- validation


@pytest.mark.parametrize(
    "spec, match",
    [
        ({"market": "afrr_dk1"}, "not available to households"),
        ({"market": "mfrr_dk1"}, "not available to households"),
        ({"market": "fcr_d_up_dk2"}, "only offered in DK2"),
        ({"market": "fcr_dk1", "reserved_kw": 4.5}, "at most 4.0 kW"),
        ({"market": "fcr_dk1", "start_hour": 5, "end_hour": 5}, "empty window"),
        ({"market": "fcr_dk1", "aggregator_share": 1.0}, "less than 1"),
        ({"market": "fcr_dk1", "bid": 1}, "Extra inputs"),
        ({"market": "fcr_dk1", "days": "holidays"}, "days"),
    ],
)
def test_validation(golden_b, spec, match):
    with pytest.raises(ValidationError, match=match):
        _with(golden_b, **spec)


def test_tiny_battery_is_rejected(golden_b):
    small = golden_b.model_copy(
        update={"battery": golden_b.battery.model_copy(update={"power_kw": 0.1})}
    )
    with pytest.raises(ValidationError, match="too small"):
        _with(small, market="fcr_dk1")


# ---------------------------------------------------------------- caching


def test_cache_keys_include_the_reservation(golden_b):
    token = ("t",)
    plain = reuse.lifetime_key(golden_b, token)
    fcr = reuse.lifetime_key(_with(golden_b, market="fcr_dk1"), token)
    fcr_kw = reuse.lifetime_key(_with(golden_b, market="fcr_dk1", reserved_kw=2.0), token)
    assert len({plain, fcr, fcr_kw}) == 3


def test_cached_and_uncached_results_match(golden_b):
    request = _with(golden_b, market="fcr_dk1", start_hour=22, end_hour=6)
    reuse.set_enabled(True)
    try:
        cached = run_simulation(request).model_dump_json()
        again = run_simulation(request).model_dump_json()
        reuse.set_enabled(False)
        uncached = run_simulation(request).model_dump_json()
    finally:
        reuse.set_enabled(True)
    assert cached == again == uncached


def test_advanced_mode_area_override_and_clamping(golden_b):
    payload = golden_b.model_dump(mode="json")
    payload["scenario"]["optimal_dispatch"] = False
    payload["advanced"] = {"grid": {"price_area": "DK2"}}
    payload["ancillary"] = {"market": "fcr_d_down_dk2", "reserved_kw": 40}
    result = run_simulation(SimulationRequest.model_validate(payload))
    assert result.effective_input.site.price_area == "DK2"
    anc = result.ancillary
    assert anc.reserved_kw_source == "clamped"
    assert anc.reserved_kw == 5.0  # FCR-D down: the full charge power of the 5 kW battery
    assert any("er begrænset til 5,0 kW" in a for a in result.assumptions)
