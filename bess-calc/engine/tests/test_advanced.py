"""Advanced (installer) overrides: validation, application and echo.

Runs on short lifetimes (2 years) to keep the suite fast; the physics are the
same as the full horizon.
"""

from __future__ import annotations

import json

import numpy as np
import pytest
from pydantic import ValidationError

from besscalc.advanced import (
    AdvancedOverrides,
    engine_options,
    map_orientation,
    pv_tilt_factor,
    resolve,
)
from besscalc.engine_options import ev_series
from besscalc.data import load_spot
from besscalc.economics import run_simulation
from besscalc.models import (
    BatterySpec,
    ConsumptionSpec,
    PVSpec,
    ScenarioConfig,
    SimulationRequest,
    SiteSpec,
)

_CACHE: dict[str, object] = {}


def base_request(pv: bool = True) -> SimulationRequest:
    return SimulationRequest(
        battery=BatterySpec(
            name="Adv 10 kWh",
            capacity_kwh=10.0,
            power_kw=5.0,
            roundtrip_efficiency=0.92,
            depth_of_discharge=0.90,
            calendar_degradation_pct_yr=1.5,
            lifetime_years=2,
            price_dkk_installed=45000.0,
        ),
        pv=PVSpec(kwp=6.0, orientation="S", price_dkk_installed=50000.0) if pv else None,
        consumption=ConsumptionSpec(annual_kwh=5500.0, profile="base"),
        site=SiteSpec(price_area="DK1", dso="n1"),
        scenario=ScenarioConfig(),
    )


def run(advanced: dict | None, pv: bool = True):
    key = json.dumps([advanced, pv], sort_keys=True)
    if key not in _CACHE:
        req = base_request(pv).model_copy(
            update={
                "advanced": AdvancedOverrides.model_validate(advanced)
                if advanced is not None
                else None
            }
        )
        _CACHE[key] = run_simulation(req)
    return _CACHE[key]


def b_y1(result) -> float:
    return result.strategies["price_optimized"].year1_upper.savings_total_dkk


def a_y1(result) -> float:
    return result.strategies["self_consumption"].year1.savings_total_dkk


# --- opt-in / identity -------------------------------------------------------


def test_no_advanced_block_serializes_without_new_keys():
    result = run(None)
    dumped = json.loads(result.model_dump_json())
    assert "advanced" not in dumped["input_echo"]
    assert "advanced_used" not in dumped
    assert "effective_input" not in dumped
    assert not any(a.startswith("Avanceret") for a in result.assumptions)


def test_empty_advanced_block_gives_identical_numbers():
    plain = run(None)
    empty = run({})
    assert plain.strategies == empty.strategies
    assert plain.cost_without_pv_dkk_year1 == empty.cost_without_pv_dkk_year1
    assert plain.pv_economics == empty.pv_economics
    assert plain.package_economics == empty.package_economics
    assert empty.advanced_used == []
    dumped = json.loads(empty.model_dump_json())
    assert dumped["input_echo"]["advanced"] is not None


def _without_advanced(result) -> dict:
    dumped = json.loads(result.model_dump_json())
    for key in ("advanced_used", "effective_input"):
        dumped.pop(key, None)
    dumped["input_echo"].pop("advanced", None)
    dumped["assumptions"] = [a for a in dumped["assumptions"] if not a.startswith("Avanceret")]
    return dumped


@pytest.mark.parametrize(
    "advanced",
    [
        {},
        {"economics": {"strategy": "price_optimized"}},
        {"pv": {"export_allowed": True}, "economics": {"spot_escalation_pct_yr": 0}},
    ],
)
def test_neutral_overrides_equal_normal_calculation_full_lifetime(advanced):
    """No effective overrides: the advanced path IS the regular engine path,
    so the whole result (15-year lifetime, per-year Energinet tariff and
    elafgift steps included) equals the plain calculation exactly."""
    req = base_request().model_copy(
        update={"battery": base_request().battery.model_copy(update={"lifetime_years": 15})}
    )
    plain = run_simulation(req)
    adv_req = req.model_copy(update={"advanced": AdvancedOverrides.model_validate(advanced)})
    effective, ctx = resolve(adv_req)
    assert engine_options(effective, ctx).is_neutral()
    assert effective == req
    assert _without_advanced(run_simulation(adv_req)) == _without_advanced(plain)


@pytest.mark.parametrize("ownership", ["existing", "considering"])
def test_neutral_overrides_keep_pv_ownership(ownership):
    """pv.ownership survives the advanced resolve: an owner's sunk PV cost
    stays out of the investment (no PV / package case) in advanced mode too."""
    req = base_request().model_copy(
        update={"pv": base_request().pv.model_copy(update={"ownership": ownership})}
    )
    adv_req = req.model_copy(update={"advanced": AdvancedOverrides.model_validate({})})
    effective, _ = resolve(adv_req)
    assert effective == req
    plain, adv = run_simulation(req), run_simulation(adv_req)
    assert _without_advanced(adv) == _without_advanced(plain)
    assert (adv.package_economics is None) == (ownership == "existing")


def test_neutral_overrides_equal_normal_for_dk2_site_with_existing_pv():
    """The widget's Avanceret tab sends the Overblik site (here a Zealand
    postcode: DK2 + Radius) and pv.ownership in the base request with no
    overrides; that must equal the normal calculation for the same inputs."""
    req = base_request().model_copy(
        update={
            "site": SiteSpec(price_area="DK2", dso="radius"),
            "pv": PVSpec(kwp=6.0, orientation="S", ownership="existing"),
        }
    )
    plain = run_simulation(req)
    adv_req = req.model_copy(update={"advanced": AdvancedOverrides.model_validate({})})
    effective, ctx = resolve(adv_req)
    assert engine_options(effective, ctx).is_neutral()
    assert effective == req
    assert effective.site.price_area == "DK2" and effective.site.dso == "radius"
    adv = run_simulation(adv_req)
    assert _without_advanced(adv) == _without_advanced(plain)
    assert adv.package_economics is None  # existing solar: only the battery is invested
    # The site matters: the DK1/N1 default the old Avanceret form silently sent differs.
    dk1 = run_simulation(req.model_copy(update={"site": SiteSpec(price_area="DK1", dso="n1")}))
    assert dk1.strategies["price_optimized"].year1 != plain.strategies["price_optimized"].year1


def test_advanced_runs_through_regular_simulate_lifetime(monkeypatch):
    """Overrides become a regular request + EngineOptions for the one engine."""
    import besscalc.economics as economics

    seen = []
    real = economics.simulate_with_wear

    def spy(request, options=None):
        seen.append((request, options))
        return real(request, options)

    monkeypatch.setattr(economics, "simulate_with_wear", spy)
    adv = {"battery": {"discharge_power_kw": 3}, "economics": {"tariff_escalation_pct_yr": 2}}
    req = base_request().model_copy(update={"advanced": AdvancedOverrides.model_validate(adv)})
    run_simulation(req)
    (request, options), = seen
    assert request.advanced is None
    assert options.discharge_power_kw == 3
    assert options.tariff_escalation == pytest.approx(0.02)


# --- validation --------------------------------------------------------------


@pytest.mark.parametrize(
    "bad",
    [
        {"battery": {"roundtrip_efficiency_pct": 40}},
        {"battery": {"roundtrip_efficiency_pct": 101}},
        {"battery": {"usable_capacity_kwh": 0}},
        {"battery": {"min_soc_pct": 60}},
        {"battery": {"min_soc_pct": 45, "max_soc_pct": 50}},
        {"battery": {"cycle_life": 100}},
        {"battery": {"end_of_life_pct": 99}},
        {"battery": {"price_dkk": -1}},
        {"pv": {"kwp": 80}},
        {"pv": {"azimuth_deg": 400}},
        {"pv": {"tilt_deg": 95}},
        {"ev": {"kwh_per_km": 1.0}},
        {"ev": {"charger_kw": 50}},
        {"ev": {"charge_start_hour": 22, "charge_end_hour": 22}},
        {"heat_pump": {"annual_kwh": -5}},
        {"household": {"annual_kwh": 100}},
        {"household": {"profile": "base_ev"}, "ev": {"has_ev": True}},
        {"grid": {"price_area": "DK3"}},
        {"grid": {"tariff_rates_dkk_kwh": {"winter_peak": 9}}},
        {"economics": {"discount_rate_pct": 25}},
        {"economics": {"lifetime_years": 40}},
        {"economics": {"realism_factor": 1.5}},
        {"economics": {"strategy": "magic"}},
        {"battery": {"unknown_field": 1}},
        {"rocket": {}},
    ],
)
def test_out_of_range_overrides_rejected(bad):
    with pytest.raises(ValidationError):
        AdvancedOverrides.model_validate(bad)


# --- battery -----------------------------------------------------------------


def test_lower_efficiency_lowers_savings():
    assert b_y1(run({"battery": {"roundtrip_efficiency_pct": 80}})) < b_y1(run(None))
    assert a_y1(run({"battery": {"roundtrip_efficiency_pct": 80}})) < a_y1(run(None))


def test_usable_capacity_monotonic():
    savings = [b_y1(run({"battery": {"usable_capacity_kwh": c}})) for c in (3, 6, 12)]
    assert savings[0] < savings[1] < savings[2]


def test_usable_capacity_maps_to_nominal_with_soc_window():
    req = base_request().model_copy(
        update={
            "advanced": AdvancedOverrides.model_validate(
                {"battery": {"usable_capacity_kwh": 8, "min_soc_pct": 10, "max_soc_pct": 90}}
            )
        }
    )
    effective, ctx = resolve(req)
    assert effective.battery.capacity_kwh == pytest.approx(10.0)
    assert (ctx.min_soc, ctx.max_soc) == (pytest.approx(0.1), pytest.approx(0.9))


def test_narrower_soc_window_and_lower_power_lower_savings():
    base = b_y1(run(None))
    assert b_y1(run({"battery": {"min_soc_pct": 30, "max_soc_pct": 80}})) < base
    assert b_y1(run({"battery": {"charge_power_kw": 0.5, "discharge_power_kw": 0.5}})) < base


def test_degradation_cycle_life_and_end_of_life():
    base = run(None).strategies["price_optimized"]
    fast = run({"battery": {"calendar_degradation_pct_yr": 8}}).strategies["price_optimized"]
    assert fast.year1.savings_total_dkk == pytest.approx(base.year1.savings_total_dkk)
    assert fast.lifetime.savings_total_dkk < base.lifetime.savings_total_dkk

    # Tiny cycle life + high EoL: year 1 unchanged, battery dead in year 2.
    dead = run({"battery": {"cycle_life": 500, "end_of_life_pct": 95}})
    s = dead.strategies["price_optimized"]
    assert s.year1.savings_total_dkk == pytest.approx(base.year1.savings_total_dkk)
    assert s.lifetime.savings_total_dkk == pytest.approx(s.year1.savings_total_dkk)
    assert any("udtjent" in a for a in dead.assumptions)


def test_price_and_installation_cost_feed_economics():
    base = run(None).strategies["price_optimized"]
    priced = run({"battery": {"price_dkk": 40000, "installation_cost_dkk": 8000}})
    assert priced.effective_input.battery.price_dkk_installed == 48000
    s = priced.strategies["price_optimized"]
    assert s.npv_dkk == pytest.approx(base.npv_dkk - 3000)
    assert priced.package_economics.price_dkk_installed == 48000 + 50000


def test_warranty_shorter_than_lifetime_is_noted():
    result = run({"battery": {"warranty_years": 1}})
    assert any("garantien" in a for a in result.assumptions)


# --- PV ----------------------------------------------------------------------


def test_orientation_mapping_and_tilt_factor():
    assert map_orientation(180) == "S"
    assert map_orientation(200) == "S"
    assert map_orientation(135) == "SE_SW"
    assert map_orientation(225) == "SE_SW"
    assert map_orientation(90) == "E_W"
    assert map_orientation(0) == "E_W"
    assert pv_tilt_factor(None) == 1.0
    assert pv_tilt_factor(35) == pytest.approx(1.0)
    assert pv_tilt_factor(0) < pv_tilt_factor(20) < pv_tilt_factor(38)
    assert pv_tilt_factor(90) < pv_tilt_factor(60)


def test_pv_overrides_change_baseline():
    base = run(None).strategies["self_consumption"].year1.baseline_cost_dkk

    def baseline(adv):
        return run(adv).strategies["self_consumption"].year1.baseline_cost_dkk

    assert baseline({"pv": {"kwp": 10}}) < base
    assert baseline({"pv": {"tilt_deg": 85}}) > base
    assert baseline({"pv": {"inverter_limit_kw": 2}}) > base
    assert baseline({"pv": {"export_allowed": False}}) > base
    assert baseline({"pv": {"enabled": False}}) == pytest.approx(
        run(None, pv=False).strategies["self_consumption"].year1.baseline_cost_dkk
    )


def test_no_export_makes_battery_more_valuable():
    assert a_y1(run({"pv": {"export_allowed": False}})) > a_y1(run(None))


def test_pv_added_when_absent():
    result = run({"pv": {"kwp": 5, "azimuth_deg": 90, "price_dkk": 45000}}, pv=False)
    assert result.effective_input.pv.kwp == 5
    assert result.effective_input.pv.orientation == "E_W"
    assert result.pv_economics is not None


# --- consumption: EV / heat pump / household ---------------------------------


def test_ev_series_respects_window_and_energy():
    req = base_request().model_copy(
        update={
            "advanced": AdvancedOverrides.model_validate(
                {
                    "ev": {
                        "km_per_year": 10000,
                        "kwh_per_km": 0.2,
                        "charger_kw": 3.7,
                        "charge_start_hour": 1,
                        "charge_end_hour": 6,
                    }
                }
            )
        }
    )
    effective, ctx = resolve(req)
    index = load_spot("DK1").index
    series, too_short = ev_series(engine_options(effective, ctx).composed_load.ev, index)
    assert not too_short
    assert series.sum() == pytest.approx(2000.0)
    hours = index.hour.to_numpy()[series > 0]
    assert set(np.unique(hours)) <= {1, 2, 3, 4, 5}
    assert series.max() <= 3.7 * 0.25 * 1.01


def test_ev_and_heat_pump_add_consumption():
    plain = run({"household": {"annual_kwh": 4000}})
    with_ev = run({"household": {"annual_kwh": 4000}, "ev": {"km_per_year": 15000}})
    with_both = run(
        {"household": {"annual_kwh": 4000}, "ev": {"km_per_year": 15000}, "heat_pump": {"annual_kwh": 3000}}
    )
    assert with_ev.effective_input.consumption.annual_kwh == pytest.approx(4000 + 15000 * 0.18)
    assert with_both.effective_input.consumption.annual_kwh == pytest.approx(4000 + 2700 + 3000)

    def baseline(r):
        return r.strategies["self_consumption"].year1.baseline_cost_dkk

    assert baseline(plain) < baseline(with_ev) < baseline(with_both)
    assert any("sammensat" in a for a in with_both.assumptions)


def test_ev_off_means_household_only():
    off = run({"household": {"annual_kwh": 4000}, "ev": {"has_ev": False}})
    assert off.effective_input.consumption.annual_kwh == 4000


def test_household_profile_override():
    result = run({"household": {"annual_kwh": 9000, "profile": "base_hp"}})
    assert result.effective_input.consumption.profile == "base_hp"
    assert result.effective_input.consumption.annual_kwh == 9000


# --- grid & economics ---------------------------------------------------------


def test_grid_overrides():
    result = run({"grid": {"price_area": "DK2", "dso": "radius", "tax_scenario": "normalized_post_2027"}})
    eff = result.effective_input
    assert (eff.site.price_area, eff.site.dso, eff.scenario.tax_scenario) == (
        "DK2",
        "radius",
        "normalized_post_2027",
    )


def test_higher_peak_tariff_raises_battery_value():
    high = run({"grid": {"tariff_rates_dkk_kwh": {"winter_peak": 3.0, "summer_peak": 3.0}}})
    assert b_y1(high) > b_y1(run(None))


def test_economics_overrides():
    base = run(None).strategies["price_optimized"]
    disc = run({"economics": {"discount_rate_pct": 15}}).strategies["price_optimized"]
    assert disc.npv_dkk < base.npv_dkk

    longer = run({"economics": {"lifetime_years": 3}})
    assert longer.effective_input.battery.lifetime_years == 3

    esc = run({"economics": {"spot_escalation_pct_yr": 15, "tariff_escalation_pct_yr": 15}})
    s = esc.strategies["price_optimized"]
    assert s.year1.savings_total_dkk == pytest.approx(base.year1.savings_total_dkk)
    assert s.lifetime_upper.savings_total_dkk > base.lifetime_upper.savings_total_dkk

    low_realism = run({"economics": {"realism_factor": 0.5}}).strategies["price_optimized"]
    assert low_realism.year1_upper.savings_total_dkk == pytest.approx(
        base.year1_upper.savings_total_dkk
    )
    assert low_realism.year1.savings_total_dkk < base.year1.savings_total_dkk


# --- echo ------------------------------------------------------------------------


FULL = {
    "battery": {
        "usable_capacity_kwh": 9,
        "charge_power_kw": 4,
        "discharge_power_kw": 5,
        "roundtrip_efficiency_pct": 88,
        "min_soc_pct": 5,
        "max_soc_pct": 95,
        "cycle_life": 7000,
        "calendar_degradation_pct_yr": 2,
        "end_of_life_pct": 60,
        "price_dkk": 50000,
        "installation_cost_dkk": 5000,
        "warranty_years": 10,
    },
    "pv": {"kwp": 7, "azimuth_deg": 170, "tilt_deg": 30, "inverter_limit_kw": 6,
           "export_allowed": True, "price_dkk": 60000},
    "ev": {"has_ev": True, "km_per_year": 12000, "kwh_per_km": 0.17, "charger_kw": 11,
           "charge_start_hour": 22, "charge_end_hour": 6},
    "heat_pump": {"annual_kwh": 3500},
    "household": {"annual_kwh": 4200},
    "grid": {"price_area": "DK1", "dso": "n1", "tax_scenario": "low_2026_27",
             "supplier_markup_dkk_kwh": 0.05,
             "tariff_rates_dkk_kwh": {"winter_peak": 0.8}},
    "economics": {"discount_rate_pct": 5, "lifetime_years": 2, "spot_escalation_pct_yr": 2,
                  "tariff_escalation_pct_yr": 1, "realism_factor": 0.85,
                  "strategy": "self_consumption"},
}


def test_every_override_is_echoed_and_explained():
    result = run(FULL)
    keys = {p.key for p in result.advanced_used}
    expected = {
        f"{group}.{name}"
        for group, block in FULL.items()
        for name in block
        if name != "tariff_rates_dkk_kwh"
    } | {"grid.tariff_rates_dkk_kwh.winter_peak"}
    assert keys == expected
    adv_lines = [a for a in result.assumptions if a.startswith("Avanceret: ")]
    assert len(adv_lines) >= len(expected)
    assert "Avanceret: batteriets virkningsgrad sat til 88 %." in result.assumptions
    assert "Avanceret: den valgte styring sat til standardstyring (egetforbrug)." in result.assumptions
    dumped = json.loads(result.model_dump_json())
    assert dumped["input_echo"]["advanced"]["battery"]["roundtrip_efficiency_pct"] == 88
    # Echoed request is reproducible: feeding it back gives the same numbers.
    again = run_simulation(SimulationRequest.model_validate(dumped["input_echo"]))
    assert again.strategies == result.strategies
