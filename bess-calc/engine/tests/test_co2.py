"""Optional CO2 estimate (besscalc.co2): replay parity with the simulation
loop, accounting identities, sign honesty and embodied CO2."""

from __future__ import annotations

import besscalc.co2 as co2mod
import numpy as np
import pytest
from besscalc.co2 import estimate_co2, replay_flows
from besscalc.components.battery import Battery
from besscalc.components.consumption import consumption_series
from besscalc.components.pv import pv_generation
from besscalc.data import STEP_HOURS, load_defaults, load_spot
from besscalc.economics import run_simulation
from besscalc.prices import build_prices
from besscalc.simulate import _day_start_indices, build_year_plan, make_strategies, run_year


def _year1_inputs(request):
    defaults = load_defaults()
    spot = load_spot(request.site.price_area)
    n = len(spot)
    pv = pv_generation(request.pv, n)
    load = consumption_series(request.consumption, n)
    prices = build_prices(
        spot, request.site, request.scenario.tax_scenario, int(defaults["start_year"])
    )
    return defaults, spot, pv, load, prices


@pytest.mark.parametrize("fixture", ["request_pv", "request_no_pv"])
def test_replay_matches_run_year(fixture, request):
    req = request.getfixturevalue(fixture)
    defaults, spot, pv, load, prices = _year1_inputs(req)
    day_starts = _day_start_indices(spot.index)
    tol = float(defaults["energy_balance_tolerance_kwh"])
    for strategy in make_strategies(defaults, req.battery.roundtrip_efficiency):
        plan = build_year_plan(prices.buy, pv, load, day_starts, strategy)
        run = run_year(pv, load, prices, plan, Battery(req.battery, 1.0, STEP_HOURS), tol)
        c_pv, c_g, d = replay_flows(pv, load, plan, Battery(req.battery, 1.0, STEP_HOURS))
        assert (c_pv + c_g).sum() == pytest.approx(run.charge_kwh, abs=1e-6)
        assert d.sum() == pytest.approx(run.discharge_kwh, abs=1e-6)
        # import change is exactly c_grid - d
        baseline_import = np.maximum(load - pv, 0.0).sum()
        assert run.import_kwh - baseline_import == pytest.approx((c_g - d).sum(), abs=1e-6)


def test_flat_intensity_means_losses_increase_emissions(request_pv, monkeypatch):
    """With a flat intensity, shifting in time gains nothing: the effect is
    intensity x (losses + energy left in the battery) > 0."""
    flat = 100.0
    n = len(load_spot("DK1"))
    monkeypatch.setattr(co2mod, "load_co2_intensity", lambda area: np.full(n, flat))
    est = estimate_co2(request_pv)
    for s in est.strategies.values():
        assert s.operational_kg_per_year_upper > 0
        stored_bus = s.charge_kwh - s.discharge_kwh - s.losses_kwh  # residual SoC, bus side
        assert stored_bus >= -1e-6
        assert s.operational_kg_per_year_upper == pytest.approx(
            flat * (s.losses_kwh + stored_bus) / 1000.0, rel=1e-9
        )
        assert s.avg_intensity_charge_g_per_kwh == pytest.approx(flat)


def test_price_arbitrage_can_increase_emissions(request_no_pv, monkeypatch):
    """If cheap hours are the dirty ones, price-optimized dispatch adds CO2.
    The estimate must report that honestly (positive number)."""
    _, spot, *_ = _year1_inputs(request_no_pv)
    anti = 300.0 - 200.0 * (spot.to_numpy() - spot.min()) / (spot.max() - spot.min())
    monkeypatch.setattr(co2mod, "load_co2_intensity", lambda area: anti)
    est = estimate_co2(request_no_pv)
    b = est.strategies["price_optimized"]
    assert b.operational_kg_per_year > 0
    assert b.avg_intensity_charge_g_per_kwh > b.avg_intensity_discharge_g_per_kwh
    # Without PV, rule-based self-consumption never moves energy.
    assert est.strategies["self_consumption"].operational_kg_per_year == 0.0


def test_estimate_on_reference_data(request_pv):
    est = estimate_co2(request_pv)
    assert est.price_area == "DK1"
    assert set(est.strategies) == {"self_consumption", "price_optimized"}
    assert 20 < est.annual_mean_intensity_g_per_kwh < 400
    assert est.baseline_import_kg_per_year > 0
    a = est.strategies["self_consumption"]
    b = est.strategies["price_optimized"]
    # Headline price_optimized is realism-blended between A and the upper bound.
    r = request_pv.scenario.realism_factor
    assert b.operational_kg_per_year == pytest.approx(
        a.operational_kg_per_year
        + r * (b.operational_kg_per_year_upper - a.operational_kg_per_year)
    )
    if est.synthetic:
        assert est.notes_da[0].startswith("ADVARSEL")


def test_embodied_default_and_override(request_pv):
    est = estimate_co2(request_pv)
    cap = request_pv.battery.capacity_kwh
    life = request_pv.battery.lifetime_years
    assert est.embodied_kg_per_kwh == 100.0
    assert est.embodied_kg_total == pytest.approx(100.0 * cap)
    assert est.embodied_kg_per_year == pytest.approx(100.0 * cap / life)
    assert "IVL" in est.embodied_source_da

    est2 = estimate_co2(request_pv, embodied_kg_per_kwh=60.0)
    s = est2.strategies["price_optimized"]
    assert est2.embodied_kg_total == pytest.approx(60.0 * cap)
    assert s.net_kg_per_year_incl_embodied == pytest.approx(
        s.operational_kg_per_year + 60.0 * cap / life
    )


def test_core_result_untouched(request_pv):
    """The CO2 module is opt-in: the core result model has no CO2 field."""
    dumped = run_simulation(request_pv).model_dump()
    assert "co2" not in dumped
