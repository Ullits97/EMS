"""The customer's electricity contract (contract.py, SiteSpec contract fields).

Simulations run on a short lifetime (2 years) to keep the suite fast.
"""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest
from pydantic import ValidationError

from besscalc.advanced import resolve
from besscalc.contract import FIXED_PRICE_NO_CHARGE_QUANTILE, price_key, site_from_key
from besscalc.economics import run_simulation
from besscalc.models import (
    BatterySpec,
    ConsumptionSpec,
    PVSpec,
    ScenarioConfig,
    SimulationRequest,
    SiteSpec,
)
from besscalc.prices import build_prices, feed_in_fees, vat_factor
from besscalc.reuse import lifetime_key
from besscalc.simulate import request_strategies

_RUNS: dict[str, object] = {}


def _request(**site) -> SimulationRequest:
    return SimulationRequest(
        battery=BatterySpec(
            name="Kontrakt 10 kWh",
            capacity_kwh=10.0,
            power_kw=5.0,
            roundtrip_efficiency=0.92,
            depth_of_discharge=0.90,
            lifetime_years=2,
            price_dkk_installed=45000.0,
        ),
        pv=PVSpec(kwp=6.0, orientation="S"),
        consumption=ConsumptionSpec(annual_kwh=5500.0, profile="base_ev"),
        site=SiteSpec(price_area="DK1", dso="n1", **site),
        scenario=ScenarioConfig(optimal_dispatch=False),
    )


def _run(**site):
    key = json.dumps(site, sort_keys=True)
    if key not in _RUNS:
        _RUNS[key] = run_simulation(_request(**site))
    return _RUNS[key]


def _prices(**site):
    idx = pd.DatetimeIndex(
        [pd.Timestamp(s, tz="Europe/Copenhagen") for s in ("2026-01-15 03:00", "2026-01-15 18:00")]
    )
    spot = pd.Series([0.20, 1.10], index=idx)
    return build_prices(spot, SiteSpec(price_area="DK1", dso="radius", **site), "low_2026_27", 2026)


# --- model -------------------------------------------------------------------


def test_default_site_serializes_as_before():
    dumped = SiteSpec(price_area="DK1", dso="n1").model_dump(mode="json")
    assert dumped == {
        "price_area": "DK1",
        "dso": "n1",
        "supplier_markup_dkk_kwh": 0.04,
        "contract": "spot",
    }


def test_contract_fields_echoed_when_set():
    site = SiteSpec(
        price_area="DK1", dso="n1", contract="fixed", fixed_price_dkk_kwh=0.8,
        sell_fee_dkk_kwh=0.02, subscription_dkk_month=29,
    )
    dumped = site.model_dump(mode="json")
    assert dumped["fixed_price_dkk_kwh"] == 0.8
    assert dumped["sell_fee_dkk_kwh"] == 0.02
    assert dumped["subscription_dkk_month"] == 29
    assert "sell_price_fixed_dkk_kwh" not in dumped
    assert SiteSpec.model_validate(dumped) == site


@pytest.mark.parametrize(
    "terms",
    [
        {"contract": "fixed"},  # fixed price missing
        {"fixed_price_dkk_kwh": 0.8},  # fixed price on a spot contract
        {"sell_fee_dkk_kwh": 0.02, "sell_price_fixed_dkk_kwh": 0.3},
        {"contract": "variable"},
        {"sell_fee_dkk_kwh": -0.01},
        {"contract": "fixed", "fixed_price_dkk_kwh": 6.0},
        {"subscription_dkk_month": -1},
    ],
)
def test_invalid_contracts_rejected(terms):
    with pytest.raises(ValidationError):
        SiteSpec(price_area="DK1", dso="n1", **terms)


def test_price_key_is_plain_markup_without_price_terms():
    assert price_key(SiteSpec(price_area="DK1", dso="n1")) == 0.04
    # The subscription cannot change prices, so it shares the cache entry.
    assert price_key(SiteSpec(price_area="DK1", dso="n1", subscription_dkk_month=30)) == 0.04
    fixed = SiteSpec(price_area="DK1", dso="n1", contract="fixed", fixed_price_dkk_kwh=0.9)
    key = price_key(fixed)
    assert isinstance(key, tuple)
    rebuilt = site_from_key("DK1", "n1", key)
    assert (rebuilt.contract, rebuilt.fixed_price_dkk_kwh) == ("fixed", 0.9)


# --- prices (SPEC §6.6) ---------------------------------------------------------


def test_markup_gets_vat_like_the_rest_of_the_buy_price():
    base = _prices()
    more = _prices(supplier_markup_dkk_kwh=0.14)
    np.testing.assert_allclose(more.buy - base.buy, 0.10 * vat_factor())
    np.testing.assert_allclose(more.spot_component, (np.array([0.20, 1.10]) + 0.14) * 1.25)


def test_fixed_price_flattens_the_energy_share_only():
    spot = _prices()
    fixed = _prices(contract="fixed", fixed_price_dkk_kwh=0.9)
    np.testing.assert_allclose(fixed.spot_component, [0.9 * 1.25, 0.9 * 1.25])
    # Grid tariffs and taxes are unchanged (night vs evening peak still differ).
    np.testing.assert_array_equal(fixed.tariff_tax_component, spot.tariff_tax_component)
    assert fixed.buy[1] > fixed.buy[0]
    # Selling still follows the spot price under a fixed buy price.
    np.testing.assert_array_equal(fixed.sell, spot.sell)


def test_sell_fee_and_fixed_sell_price_build_on_grid_feed_in_fees():
    grid = feed_in_fees("radius")
    np.testing.assert_allclose(_prices().sell, np.array([0.20, 1.10]) - grid)
    np.testing.assert_allclose(
        _prices(sell_fee_dkk_kwh=0.02).sell, np.array([0.20, 1.10]) - grid - 0.02
    )
    np.testing.assert_allclose(_prices(sell_price_fixed_dkk_kwh=0.3).sell, [0.3 - grid] * 2)


# --- simulation ------------------------------------------------------------------


def test_fixed_price_relaxes_the_b_prime_quantile_only():
    plain = request_strategies(_request())
    fixed = request_strategies(_request(contract="fixed", fixed_price_dkk_kwh=0.9))
    assert plain[1].no_charge_quantile == 0.75
    assert fixed[1].no_charge_quantile == FIXED_PRICE_NO_CHARGE_QUANTILE


def test_fixed_price_removes_arbitrage_value():
    spot = _run()
    fixed = _run(contract="fixed", fixed_price_dkk_kwh=0.9)
    a, b = fixed.strategies["self_consumption"], fixed.strategies["price_optimized"]
    # Spot contract: B′ earns real arbitrage. Fixed: arbitrage is at most the
    # (negative) cost of round-trip losses on tariff-driven grid charging.
    assert spot.strategies["price_optimized"].year1_upper.savings_arbitrage_dkk > 100
    assert b.year1_upper.savings_arbitrage_dkk <= 0.0
    # B′ must not fall below plain self-consumption under a fixed price.
    assert b.annual_savings_dkk_low >= a.annual_savings_dkk_low
    # A has no arbitrage by construction, under both contracts.
    assert a.year1.savings_arbitrage_dkk == pytest.approx(0.0, abs=1e-6)
    assert any(line.startswith("Fastpris:") for line in fixed.assumptions)


def test_subscription_changes_text_not_numbers():
    plain = _run()
    sub = _run(subscription_dkk_month=29)
    for name, s in plain.strategies.items():
        assert sub.strategies[name].model_dump() == s.model_dump()
    assert sub.cost_without_pv_dkk_year1 == plain.cost_without_pv_dkk_year1
    assert any("Abonnement hos elselskabet (29 kr./md.)" in a for a in sub.assumptions)
    assert not any(a.startswith("Abonnement") for a in plain.assumptions)


def test_higher_markup_and_sell_fee_raise_pv_battery_savings():
    base = _run().strategies
    markup = _run(supplier_markup_dkk_kwh=0.12).strategies
    fee = _run(sell_fee_dkk_kwh=0.05).strategies
    # Each stored kWh of PV avoids a dearer purchase / a cheaper sale.
    for s in ("self_consumption", "price_optimized"):
        assert markup[s].annual_savings_dkk_low > base[s].annual_savings_dkk_low
        assert fee[s].annual_savings_dkk_low > base[s].annual_savings_dkk_low


def test_default_assumption_lines_unchanged_and_contract_lines_replace_them():
    plain = _run().assumptions
    assert "Elaftale: spotpris + 4,0 øre/kWh leverandørtillæg." in plain
    fee = _run(sell_fee_dkk_kwh=0.05).assumptions
    assert len(fee) == len(plain)
    assert any(
        a.startswith("Elaftale: timepris (spotpris + 4,0 øre/kWh leverandørtillæg ekskl. moms, "
                     "5,0 øre inkl. 25 % moms)")
        for a in fee
    )
    assert any(a.startswith("Salg afregnes som spot minus 5,0 øre/kWh") for a in fee)
    assert not any("elhandlerens eventuelle gebyr" in a for a in fee)


def test_contract_terms_are_part_of_the_lifetime_cache_key():
    token = ("t",)
    keys = {
        lifetime_key(_request(**terms), token)
        for terms in (
            {},
            {"contract": "fixed", "fixed_price_dkk_kwh": 0.9},
            {"sell_fee_dkk_kwh": 0.02},
            {"sell_price_fixed_dkk_kwh": 0.3},
        )
    }
    assert len(keys) == 4


def test_advanced_mode_keeps_the_customer_contract():
    req = _request(contract="fixed", fixed_price_dkk_kwh=0.9, sell_fee_dkk_kwh=0.02)
    req = SimulationRequest.model_validate(
        {**req.model_dump(mode="json"), "advanced": {"grid": {"dso": "radius"}}}
    )
    effective, _ = resolve(req)
    assert effective.site.dso == "radius"
    assert effective.site.contract == "fixed"
    assert effective.site.fixed_price_dkk_kwh == 0.9
    assert effective.site.sell_fee_dkk_kwh == 0.02
