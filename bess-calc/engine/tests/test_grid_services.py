"""Optional "Netydelser via aggregator" scenario (grid_services.py)."""

from __future__ import annotations

import json

import numpy as np
import pytest
from pydantic import ValidationError

from besscalc.components.battery import Battery
from besscalc.components.consumption import consumption_series
from besscalc.components.pv import pv_generation
from besscalc.data import CONFIG_DIR, STEP_HOURS, load_defaults, load_spot
from besscalc.economics import run_simulation
from besscalc.grid_services import (
    annual_revenue_dkk,
    household_battery,
    household_step_limit_kwh,
    load_grid_services_config,
    reserved_energy_kwh,
    reserved_power_kw,
    resolve,
    wear_cost_dkk_per_year,
)
from besscalc.grid_services_models import GridServicesSpec
from besscalc.prices import build_prices
from besscalc.simulate import (
    _day_start_indices,
    build_year_plan,
    make_strategies,
    run_year,
)

SYNTHETIC_CFG = {
    "meta": {"verified": False},
    "defaults": {
        "product": "fcr_d_up",
        "reserved_power_share": 0.5,
        "soc_band": [0.3, 0.7],
        "owner_share": 0.6,
        "contracted_hours_per_day": 24,
        "availability": 0.95,
    },
    "annual_price_decline": {"low": 0.2, "high": 0.05},
    "products": {
        "fcr_d_up": {
            "label_da": "FCR-D op",
            "capacity_price_dkk_per_mw_h": {"low": 40, "high": 250},
            "extra_full_cycles_per_year": 5,
        }
    },
}


@pytest.fixture
def short_request(request_pv):
    """Golden-like PV case with a 2-year horizon to keep the double run fast."""
    return request_pv.model_copy(
        update={"battery": request_pv.battery.model_copy(update={"lifetime_years": 2})}
    )


# --- opt-in / byte-identical -------------------------------------------------------


def test_absent_block_leaves_json_untouched(short_request):
    assert short_request.grid_services is None
    assert "grid_services" not in short_request.model_dump_json()
    result = run_simulation(short_request)
    assert result.grid_services is None
    dumped = json.loads(result.model_dump_json())
    assert "grid_services" not in dumped
    assert "grid_services" not in dumped["input_echo"]


def test_disabled_block_gives_identical_results(short_request):
    base = run_simulation(short_request)
    disabled = run_simulation(
        short_request.model_copy(update={"grid_services": GridServicesSpec(enabled=False)})
    )
    assert disabled.grid_services is None
    assert disabled.model_dump(exclude={"input_echo"}) == base.model_dump(exclude={"input_echo"})


def test_enabled_keeps_main_figures_and_adds_block(short_request):
    base = run_simulation(short_request)
    req = short_request.model_copy(update={"grid_services": GridServicesSpec()})
    result = run_simulation(req)
    # The scenario is reported separately: headline economics are unchanged.
    assert result.model_dump(include={"strategies", "pv_economics", "package_economics"}) == (
        base.model_dump(include={"strategies", "pv_economics", "package_economics"})
    )
    assert result.input_echo.grid_services == req.grid_services
    gs = result.grid_services
    assert gs is not None
    assert result.assumptions[: len(base.assumptions)] == base.assumptions
    assert result.assumptions[len(base.assumptions):] == gs.assumptions
    assert any("usikkerhed" in a for a in gs.assumptions)
    for eff in gs.strategies.values():
        assert eff.lost_savings_avg_dkk_low <= eff.lost_savings_avg_dkk_high
        assert eff.net_avg_dkk_low <= eff.net_avg_dkk_high
        assert eff.net_avg_dkk_high == pytest.approx(
            gs.revenue_avg_dkk_high - eff.lost_savings_avg_dkk_low - gs.wear_cost_dkk_per_year
        )
        assert eff.net_year1_dkk_low == pytest.approx(
            gs.revenue_year1_dkk_low - eff.lost_savings_year1_dkk_high - gs.wear_cost_dkk_per_year
        )
    # Reserving half the battery costs the price-optimized household something.
    assert gs.strategies["price_optimized"].lost_savings_avg_dkk_low > 0


# --- battery partition -------------------------------------------------------------


def test_partition_sums_to_physical_battery(battery_spec):
    r = resolve(GridServicesSpec(), SYNTHETIC_CFG)
    hh = household_battery(battery_spec, r)
    assert reserved_power_kw(battery_spec, r) + hh.power_kw == pytest.approx(battery_spec.power_kw)
    usable = battery_spec.capacity_kwh * battery_spec.depth_of_discharge
    hh_usable = hh.capacity_kwh * hh.depth_of_discharge
    assert reserved_energy_kwh(battery_spec, r) == pytest.approx(0.4 * battery_spec.capacity_kwh)
    assert hh_usable + reserved_energy_kwh(battery_spec, r) == pytest.approx(usable)
    # Efficiency, DoD, degradation, price unchanged.
    for field in ("roundtrip_efficiency", "depth_of_discharge", "price_dkk_installed",
                  "calendar_degradation_pct_yr", "lifetime_years"):
        assert getattr(hh, field) == getattr(battery_spec, field)


def test_band_below_usable_window_only_counts_overlap(battery_spec):
    # DoD 0.9 -> usable window [0.1, 1.0]; band [0.0, 0.3] overlaps by 0.2.
    r = resolve(GridServicesSpec(soc_band_low=0.0, soc_band_high=0.3), SYNTHETIC_CFG)
    assert reserved_energy_kwh(battery_spec, r) == pytest.approx(0.2 * battery_spec.capacity_kwh)


def test_band_wider_than_usable_window_leaves_tiny_household_battery(battery_spec):
    r = resolve(GridServicesSpec(soc_band_low=0.0, soc_band_high=1.0), SYNTHETIC_CFG)
    hh = household_battery(battery_spec, r)
    assert 0 < hh.capacity_kwh <= 1e-3


# --- energy balance + reserved power never exceeded --------------------------------


class RecordingBattery(Battery):
    """Battery that records every bus-side charge/discharge call."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.charges: list[float] = []
        self.discharges: list[float] = []
        self.soc_trace: list[float] = []

    def charge(self, energy_bus_kwh, source, power_budget_kwh=None):
        drawn = super().charge(energy_bus_kwh, source, power_budget_kwh)
        self.charges.append(drawn)
        self.soc_trace.append(self.soc)
        return drawn

    def discharge(self, energy_bus_kwh):
        delivered, frac = super().discharge(energy_bus_kwh)
        self.discharges.append(delivered)
        self.soc_trace.append(self.soc)
        return delivered, frac


@pytest.mark.parametrize("share", [0.3, 0.5, 0.8])
def test_reserved_power_never_exceeded_and_energy_balance(request_pv, share):
    spec = request_pv.battery
    r = resolve(GridServicesSpec(share=share), SYNTHETIC_CFG)
    hh_spec = household_battery(spec, r)

    defaults = load_defaults()
    tol = float(defaults["energy_balance_tolerance_kwh"])
    spot = load_spot(request_pv.site.price_area)
    n = len(spot)
    pv = pv_generation(request_pv.pv, n)
    load = consumption_series(request_pv.consumption, n)
    prices = build_prices(spot, request_pv.site, request_pv.scenario.tax_scenario,
                          int(defaults["start_year"]))
    day_starts = _day_start_indices(spot.index)

    limit = household_step_limit_kwh(spec, r)
    assert limit == pytest.approx(spec.power_kw * (1 - share) * STEP_HOURS)
    for strategy in make_strategies(defaults, spec.roundtrip_efficiency):
        plan = build_year_plan(prices.buy, pv, load, day_starts, strategy)
        battery = RecordingBattery(hh_spec, 1.0, STEP_HOURS)
        soc0 = battery.soc
        # run_year raises EnergyBalanceError on any per-step or aggregate violation.
        run = run_year(pv, load, prices, plan, battery, tol)

        # Year-level energy balance: pv + import == load + export + losses + dSoC.
        delta_soc = battery.soc - soc0
        lhs = float(pv.sum()) + run.import_kwh
        rhs = float(load.sum()) + run.export_kwh + run.losses_kwh + delta_soc
        assert lhs == pytest.approx(rhs, abs=1e-6 * n)

        # Household dispatch never uses the reserved power ...
        assert max(battery.charges) <= limit + 1e-12
        assert max(battery.discharges) <= limit + 1e-12
        assert sum(battery.charges) == pytest.approx(run.charge_kwh)
        assert sum(battery.discharges) == pytest.approx(run.discharge_kwh)
        # ... so household + reserve never exceeds the rated power,
        assert limit / STEP_HOURS + reserved_power_kw(spec, r) <= spec.power_kw + 1e-9
        # ... nor the reserved energy band (household SoC stays in its own window).
        span = max(battery.soc_trace) - min(battery.soc_trace + [soc0])
        assert span <= hh_spec.capacity_kwh * hh_spec.depth_of_discharge + 1e-9
        assert battery.charges, f"{strategy.name}: household battery never used"


# --- revenue math ----------------------------------------------------------------


def test_revenue_math(battery_spec):
    r = resolve(GridServicesSpec(), SYNTHETIC_CFG)
    y1_low, y1_high, avg_low, avg_high = annual_revenue_dkk(battery_spec, r)
    # 5 kW x 50% = 2.5 kW = 0.0025 MW, 8760 h, 95% availability, 60% to owner.
    mwh = 0.0025 * 8760 * 0.95 * 0.6
    assert y1_low == pytest.approx(mwh * 40)
    assert y1_high == pytest.approx(mwh * 250)
    years = battery_spec.lifetime_years
    assert avg_low == pytest.approx(mwh * 40 * sum(0.8**y for y in range(years)) / years)
    assert avg_high == pytest.approx(mwh * 250 * sum(0.95**y for y in range(years)) / years)
    assert avg_low < y1_low and avg_high < y1_high  # prices assumed to fall
    # Wear: 5 extra full cycles x price per rated cycle.
    assert wear_cost_dkk_per_year(battery_spec, r) == pytest.approx(
        5 * battery_spec.price_dkk_installed / battery_spec.cycle_life
    )


def test_revenue_scales_with_owner_share_hours_and_share(battery_spec):
    base = annual_revenue_dkk(battery_spec, resolve(GridServicesSpec(), SYNTHETIC_CFG))[0]
    half_hours = resolve(GridServicesSpec(contracted_hours_per_day=12), SYNTHETIC_CFG)
    assert annual_revenue_dkk(battery_spec, half_hours)[0] == pytest.approx(base / 2)
    owner = resolve(GridServicesSpec(aggregator_share=0.3), SYNTHETIC_CFG)
    assert annual_revenue_dkk(battery_spec, owner)[0] == pytest.approx(base / 2)
    more = resolve(GridServicesSpec(share=0.25), SYNTHETIC_CFG)
    assert annual_revenue_dkk(battery_spec, more)[0] == pytest.approx(base / 2)


# --- validation and config --------------------------------------------------------


@pytest.mark.parametrize(
    "kwargs",
    [
        {"share": 0.95},
        {"share": 0},
        {"aggregator_share": 1.5},
        {"soc_band_low": 0.3},
        {"soc_band_low": 0.7, "soc_band_high": 0.3},
        {"product": "afrr"},
        {"contracted_hours_per_day": 25},
    ],
)
def test_invalid_spec_rejected(kwargs):
    with pytest.raises(ValidationError):
        GridServicesSpec(**kwargs)


def test_bundled_config_is_sane_and_flagged():
    cfg = load_grid_services_config()
    assert cfg["meta"]["verified"] is False
    assert "TODO verify" in (CONFIG_DIR / "grid_services.yaml").read_text(encoding="utf-8")
    for name, product in cfg["products"].items():
        prices = product["capacity_price_dkk_per_mw_h"]
        assert 0 <= prices["low"] <= prices["high"], name
        GridServicesSpec(product=name)  # every configured product is a valid request value
    d = cfg["defaults"]
    assert 0 < d["reserved_power_share"] <= 0.9
    assert 0 <= d["soc_band"][0] < d["soc_band"][1] <= 1
    assert 0 <= cfg["annual_price_decline"]["high"] <= cfg["annual_price_decline"]["low"] < 1
    r = resolve(GridServicesSpec())
    assert r.product == d["product"]
    assert np.isfinite(r.price_low)
