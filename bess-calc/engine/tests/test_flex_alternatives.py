"""Optional "Alternativer til et batteri" analysis (flex_alternatives.py):
energy conservation of shifted loads, EV window respect, not-applicable
reporting, and identical output when the analysis is disabled."""

from __future__ import annotations

import numpy as np
import pytest

from besscalc.components.consumption import consumption_series
from besscalc.data import load_spot
from besscalc.economics import run_simulation
from besscalc.flex_alternatives import (
    _avg_savings,
    ev_window_mask,
    load_flex_config,
    noon_period_starts,
    shift_ev_charging,
    shift_heat_pump,
    split_load_components,
)
from besscalc.models import ConsumptionSpec, ScenarioConfig
from besscalc.prices import build_prices
from besscalc.simulate import (
    LifetimeContext,
    _cons_key,
    _day_start_indices,
    baseline_cost,
    simulate_lifetime,
)


@pytest.fixture(scope="module")
def spot():
    return load_spot("DK1")


@pytest.fixture(scope="module")
def cfg():
    return load_flex_config()


def _buy(spot, request):
    return build_prices(spot, request.site, request.scenario.tax_scenario, 2026).buy


def _period_sums(arr: np.ndarray, starts: np.ndarray) -> np.ndarray:
    return np.add.reduceat(arr, starts)


@pytest.mark.parametrize("ev_charging", ["evening", "night"])
@pytest.mark.parametrize("profile", ["base", "base_ev", "base_hp", "base_ev_hp"])
def test_split_components_sum_to_load(spot, profile, ev_charging):
    spec = ConsumptionSpec(annual_kwh=9000.0, profile=profile, ev_charging=ev_charging)
    n = len(spot)
    parts = split_load_components(spec, n)
    assert parts is not None
    np.testing.assert_allclose(parts.total, consumption_series(spec, n), atol=1e-9)
    assert (parts.base >= 0).all()
    assert (parts.ev is not None) == ("ev" in profile)
    assert (parts.hp is not None) == ("hp" in profile)
    for comp in (parts.ev, parts.hp):
        if comp is not None:
            assert (comp >= 0).all()


def test_ev_shift_conserves_energy_and_stays_in_window(spot, request_pv, cfg):
    index = spot.index
    spec = ConsumptionSpec(annual_kwh=7500.0, profile="base_ev")
    ev = split_load_components(spec, len(index)).ev
    buy = _buy(spot, request_pv)
    ev_cfg = cfg["ev"]
    start, end = ev_cfg["plug_in_start_hour"], ev_cfg["plug_in_end_hour"]
    kw = ev_cfg["charger_power_kw"]
    shifted = shift_ev_charging(ev, buy, index, start, end, kw)

    # Same energy in every noon-to-noon period (the "day" that holds one window).
    starts = noon_period_starts(index)
    np.testing.assert_allclose(_period_sums(shifted, starts), _period_sums(ev, starts), atol=1e-9)
    # No EV energy is moved out of the plug-in window: charging that the
    # profile already places outside it (afternoon arrivals in combined's
    # evening profile) stays where it is; never above the charger cap.
    window = ev_window_mask(index, start, end)
    np.testing.assert_array_equal(shifted[~window], ev[~window])
    assert ev[~window].sum() > 0  # the evening profile has afternoon arrivals
    assert (shifted[window] > 0).sum() <= (ev[window] > 0).sum()
    assert shifted.max() <= kw * 0.25 + 1e-12
    assert shifted.min() >= 0.0
    # And it actually moved energy to cheaper slots.
    assert shifted @ buy < ev @ buy


def test_ev_window_mask_crosses_midnight(spot):
    index = spot.index
    mask = ev_window_mask(index, 17, 7)
    hours = index.hour.to_numpy()
    assert mask[hours == 23].all() and mask[hours == 3].all() and mask[hours == 17].all()
    assert not mask[hours == 7].any() and not mask[hours == 12].any()


def test_heat_pump_shift_conserves_daily_energy(spot, request_pv, cfg):
    index = spot.index
    spec = ConsumptionSpec(annual_kwh=8500.0, profile="base_hp")
    hp = split_load_components(spec, len(index)).hp
    buy = _buy(spot, request_pv)
    hp_cfg = cfg["heat_pump"]
    share, hours = hp_cfg["flexible_share"], hp_cfg["max_shift_hours"]
    boost = hp_cfg["max_boost_factor"]
    day_starts = _day_start_indices(index)
    shifted = shift_heat_pump(hp, buy, day_starts, share, hours * 4, boost, 0.0)

    np.testing.assert_allclose(
        _period_sums(shifted, day_starts), _period_sums(hp, day_starts), atol=1e-9
    )
    # Limited share leaves each slot, limited boost arrives in each slot.
    assert (shifted >= hp * (1 - share) - 1e-12).all()
    assert (shifted <= hp * (1 + boost) + 1e-12).all()
    assert shifted @ buy < hp @ buy


def test_heat_pump_shift_respects_max_distance():
    # One day, 16 slots; only slot 15 is cheap. With max 2 slots of shift only
    # slots 13-14 may give energy to it.
    buy = np.full(16, 2.0)
    buy[15] = 0.5
    hp = np.ones(16)
    out = shift_heat_pump(hp, buy, np.array([0]), 0.25, 2, 1.0, 0.0)
    assert out.sum() == pytest.approx(16.0)
    assert out[15] == pytest.approx(1.5)
    assert out[13] == pytest.approx(0.75) and out[14] == pytest.approx(0.75)
    np.testing.assert_allclose(out[:13], 1.0)


@pytest.mark.parametrize("escalate", [False, True])
def test_avg_savings_matches_per_year_bruteforce(request_pv, escalate):
    """Each lifetime year priced exactly as the main simulation (tax timeline
    and, when set, spot/tariff escalation)."""
    request = request_pv
    if escalate:
        request = request_pv.model_copy(
            update={
                "scenario": ScenarioConfig(spot_escalation_rate=0.02, tariff_escalation_rate=0.01)
            }
        )
    life = LifetimeContext(request)
    before = life.load
    after = np.roll(before, 8)
    years = request.battery.lifetime_years
    brute = sum(
        baseline_cost(life.pv, before, life.prices(y))
        - baseline_cost(life.pv, after, life.prices(y))
        for y in range(years)
    )
    assert _avg_savings(life, life.pv, before, after) == pytest.approx(brute / years)


def test_load_override_is_part_of_the_cache_key(request_pv):
    """The battery-after-flex rerun must not reuse caches keyed on the profile."""
    life = LifetimeContext(request_pv)
    shifted = np.roll(life.load, 8)
    assert _cons_key(request_pv.consumption) != _cons_key(request_pv.consumption, shifted)
    over = LifetimeContext(request_pv, load_override=shifted)
    np.testing.assert_array_equal(over.load, shifted)
    np.testing.assert_array_equal(LifetimeContext(request_pv).load, life.load)
    plain = simulate_lifetime(request_pv)
    moved = simulate_lifetime(request_pv, load_override=shifted)
    assert plain.years["price_optimized"][0] != moved.years["price_optimized"][0]
    # same override content -> same cache entry -> identical result
    again = simulate_lifetime(request_pv, load_override=shifted.copy())
    assert again.years == moved.years
    # an override equal to the profile reproduces the plain run exactly
    same = simulate_lifetime(request_pv, load_override=life.load.copy())
    assert same.years == plain.years


def test_not_applicable_without_ev_or_heat_pump(request_no_pv):
    request = request_no_pv.model_copy(update={"include_flex_alternatives": True})
    assert request.consumption.profile == "base"
    flex = run_simulation(request).flex_alternatives
    assert flex is not None
    assert flex.applicable is False
    assert flex.ev_smart_charging.applicable is False
    assert flex.heat_pump_smart_control.applicable is False
    assert flex.battery_after_flex is None
    assert "hverken elbil eller varmepumpe" in flex.summary_da
    assert flex.summary == flex.summary_da


def test_ev_only_profile_reports_heat_pump_not_applicable(request_pv):
    request = request_pv.model_copy(update={"include_flex_alternatives": True})
    flex = run_simulation(request).flex_alternatives
    assert flex.applicable is True
    ev = flex.ev_smart_charging
    assert ev.applicable and ev.annual_savings_dkk_high > 0
    assert ev.annual_savings_dkk_low <= ev.annual_savings_dkk_high
    assert ev.cost_dkk == 0.0 and ev.payback_years_low == 0.0
    assert flex.heat_pump_smart_control.applicable is False
    assert flex.flex_total is None
    assert flex.battery_after_flex is not None and flex.battery_after_flex.applicable
    assert flex.assumptions and all(isinstance(a, str) for a in flex.assumptions)


def test_combined_profile_has_all_rows(request_pv):
    request = request_pv.model_copy(
        update={
            "include_flex_alternatives": True,
            "consumption": ConsumptionSpec(annual_kwh=12000.0, profile="base_ev_hp"),
        }
    )
    flex = run_simulation(request).flex_alternatives
    assert flex.ev_smart_charging.applicable and flex.heat_pump_smart_control.applicable
    total = flex.flex_total
    assert total is not None
    assert total.annual_savings_dkk_high == pytest.approx(
        flex.ev_smart_charging.annual_savings_dkk_high
        + flex.heat_pump_smart_control.annual_savings_dkk_high
    )
    assert flex.flex_share_of_value_pct is not None
    assert 0.0 <= flex.flex_share_of_value_pct <= 100.0


def test_disabled_is_identical(request_pv):
    plain = run_simulation(request_pv)
    assert plain.flex_alternatives is None
    dumped = plain.model_dump_json()
    assert "flex_alternatives" not in dumped
    assert "include_flex_alternatives" not in dumped
    explicit_off = request_pv.model_copy(update={"include_flex_alternatives": False})
    assert run_simulation(explicit_off).model_dump_json() == dumped


def test_enabled_does_not_change_existing_fields(request_pv):
    plain = run_simulation(request_pv).model_dump(mode="json")
    request = request_pv.model_copy(update={"include_flex_alternatives": True})
    flexed = run_simulation(request).model_dump(mode="json")
    flexed.pop("flex_alternatives")
    flexed["input_echo"].pop("include_flex_alternatives")
    assert flexed == plain


def test_english_texts_keep_danish_fields(request_pv):
    request = request_pv.model_copy(update={"include_flex_alternatives": True})
    da = run_simulation(request).flex_alternatives
    en = run_simulation(request, "en").flex_alternatives
    assert en.summary.startswith("Price-smart control of the EV charging saves")
    assert en.summary_da == da.summary_da
    assert en.ev_smart_charging.label == "Price-smart EV charging"
    assert en.ev_smart_charging.label_da == da.ev_smart_charging.label_da
    assert en.heat_pump_smart_control.note_da == da.heat_pump_smart_control.note_da
    assert not any(c in "".join(en.assumptions) + en.summary for c in "æøåÆØÅ")
    assert (
        en.battery_after_flex.annual_savings_dkk_low == da.battery_after_flex.annual_savings_dkk_low
    )


def test_meter_data_is_not_applicable(request_pv):
    series = [0.6] * 8760
    request = request_pv.model_copy(
        update={
            "include_flex_alternatives": True,
            "consumption": ConsumptionSpec(annual_kwh=1.0, consumption_series=series),
        }
    )
    flex = run_simulation(request).flex_alternatives
    assert flex.applicable is False
    assert "egne måledata" in flex.summary_da
