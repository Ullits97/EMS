"""Cross-feature checks after integrating the DSO years, electricity contract,
CO2, Eloverblik series, price scenarios, wear cost, ancillary and operation
chart branches: the features must agree on one dispatch.

* price scenarios: a scenario at volatility factor 1.0 re-runs exactly the
  main lifetime of A and B′ (same wear cost, contract, series and DSO sheets);
* wear: the fixed point converges with every feature switched on;
* CO2: the block is booked from the same year-1 dispatch as the economics;
* energy: per-step balance (account_year raises otherwise) and the
  reservation's activation energy counted in the cycles.
"""

from __future__ import annotations

import dataclasses

import pytest
from golden_cases import GOLDEN_CASES
from parity_cases import synthetic_series

from besscalc.economics import run_simulation
from besscalc.models import ConsumptionSpec, ScenarioConfig, SimulationRequest, SiteSpec
from besscalc.price_scenarios import (
    load_price_scenario_config,
    scenario_exact_years,
    simulate_scenarios,
)
from besscalc.reuse import clear_lifetime_cache
from besscalc.simulate import LifetimeInputs
from besscalc.wear import load_wear_config, simulate_with_wear


@pytest.fixture(autouse=True)
def _fresh():
    clear_lifetime_cache()
    yield
    clear_lifetime_cache()


def _short(request: SimulationRequest, years: int = 6) -> SimulationRequest:
    return request.model_copy(
        update={"battery": request.battery.model_copy(update={"lifetime_years": years})}
    )


def _cases() -> dict[str, SimulationRequest]:
    b = _short(GOLDEN_CASES["b_pv_battery_dk1_n1"]())
    a = _short(GOLDEN_CASES["a_no_pv_dk2_radius"]())
    return {
        "dso_published_then_flat_b": b,  # 2027 sheet from year 2
        "dso_published_then_flat_a": a,
        "contract_fixed_b": b.model_copy(
            update={"site": SiteSpec(price_area="DK1", dso=b.site.dso, contract="fixed",
                                     fixed_price_dkk_kwh=0.95)}
        ),
        "contract_sell_fee_a": a.model_copy(
            update={"site": SiteSpec(price_area="DK2", dso=a.site.dso, sell_fee_dkk_kwh=0.03,
                                     supplier_markup_dkk_kwh=0.06)}
        ),
        "custom_series_b": b.model_copy(
            update={"consumption": ConsumptionSpec(series_kwh=synthetic_series())}
        ),
        "custom_series_first_year_flat_a": a.model_copy(
            update={
                "consumption": ConsumptionSpec(series_kwh=synthetic_series()),
                "scenario": ScenarioConfig(dso_tariff_rule="first_year_flat"),
            }
        ),
    }


def _unit_factor_cfg():
    cfg = load_price_scenario_config()
    unit = tuple(dataclasses.replace(s, volatility_factor=1.0) for s in cfg.scenarios)
    # Every year exact: sampled years would interpolate the aging path.
    return dataclasses.replace(cfg, scenarios=unit, lifetime_sampling=False)


@pytest.mark.parametrize("case", sorted(_cases()))
def test_unit_price_scenario_reproduces_main_lifetime(case):
    """Factor 1.0 must give the main run's A and wear-aware B′ in every
    exactly simulated year (contract, custom series and DSO sheets included)."""
    request = _cases()[case]
    raw = simulate_with_wear(request)
    wear = raw.wear.wear_dkk_kwh
    cfg = _unit_factor_cfg()
    runs = simulate_scenarios(request, cfg, wear)
    exact = scenario_exact_years(
        LifetimeInputs(request), request.battery.lifetime_years, cfg.lifetime_sampling
    )
    for name in ("self_consumption", "price_optimized"):
        for k in exact:
            main, sc = raw.years[name][k], runs["low"].years[name][k]
            for field in ("cost_dkk", "import_kwh", "export_kwh", "discharge_kwh"):
                assert getattr(sc, field) == pytest.approx(
                    getattr(main, field), rel=1e-9, abs=1e-6
                ), (case, name, k, field)


def test_wear_converges_with_every_feature():
    b = _short(GOLDEN_CASES["b_pv_battery_dk1_n1"]())
    data = b.model_copy(
        update={
            "site": SiteSpec(price_area="DK1", dso=b.site.dso, contract="fixed",
                             fixed_price_dkk_kwh=0.95),
            "consumption": ConsumptionSpec(series_kwh=synthetic_series()),
            "scenario": ScenarioConfig(price_scenarios=True),
        }
    ).model_dump(mode="json")
    data["ancillary"] = {"market": "fcr_dk1", "start_hour": 17, "end_hour": 21}
    request = SimulationRequest.model_validate(data)
    result = run_simulation(request)  # account_year checks the energy balance per step
    cfg = load_wear_config()
    assert result.wear_cost is not None and result.wear_cost.wear_cost_dkk_kwh >= 0
    assert 1 <= result.wear_cost.passes <= cfg.max_passes
    assert result.ancillary is not None and result.price_scenarios is not None
    assert result.co2 is not None
    # The reserved run counts activated energy in the cycles.
    core = run_simulation(request, ancillary_core=True)
    for name, strat in core.strategies.items():
        assert strat.degradation.equivalent_full_cycles_year1 > 0, name


@pytest.mark.parametrize("case", ["contract_fixed_b", "custom_series_b"])
def test_co2_uses_the_economics_dispatch(case):
    """The CO2 import with battery is the import of the booked year-1 run."""
    request = _cases()[case]
    result = run_simulation(request)
    if result.co2 is None:
        pytest.skip("no CO2 data")
    raw = simulate_with_wear(request)
    life = LifetimeInputs(request)
    b1 = raw.years["price_optimized"][0]
    assert b1.co2_import_kg is not None
    assert result.co2.strategies["price_optimized"].with_battery_kg == pytest.approx(b1.co2_import_kg, abs=0.5)
    assert life.co2 is not None
