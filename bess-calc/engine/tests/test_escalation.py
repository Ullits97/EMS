"""Optional annual spot/tariff escalation over the lifetime (ScenarioConfig)."""

import numpy as np
import pandas as pd
import pytest

from besscalc.economics import run_simulation
from besscalc.models import ScenarioConfig, SiteSpec
from besscalc.prices import (
    build_prices,
    dso_tariff_series,
    energinet_flat,
    feed_in_fees,
    vat_factor,
)
from besscalc.simulate import LifetimeContext, PriceAdjustment, simulate_lifetime


def _with(request, lifetime_years=None, **scenario):
    update = {"scenario": request.scenario.model_copy(update=scenario)}
    if lifetime_years is not None:
        update["battery"] = request.battery.model_copy(update={"lifetime_years": lifetime_years})
    return request.model_copy(update=update)


def test_scenario_defaults_have_no_escalation():
    sc = ScenarioConfig()
    assert sc.spot_escalation_rate == 0.0
    assert sc.tariff_escalation_rate == 0.0


def test_price_factors_pinned():
    idx = pd.DatetimeIndex([pd.Timestamp("2026-01-15 18:00", tz="Europe/Copenhagen")])
    spot = pd.Series([0.50], index=idx)
    site = SiteSpec(price_area="DK1", dso="radius", supplier_markup_dkk_kwh=0.04)
    base = build_prices(spot, site, "low_2026_27", 2026)
    scaled = build_prices(spot, site, "low_2026_27", 2026, spot_factor=1.3, tariff_factor=0.8)

    vat = vat_factor()
    dso = dso_tariff_series(idx, "radius")[0]
    assert scaled.spot_component[0] == pytest.approx((0.50 * 1.3 + 0.04) * vat)
    assert scaled.sell[0] - base.sell[0] == pytest.approx(0.50 * 0.3)
    tariff_delta = (dso + energinet_flat()) * (0.8 - 1.0) * vat
    assert scaled.tariff_tax_component[0] - base.tariff_tax_component[0] == pytest.approx(
        tariff_delta
    )


def test_unit_factors_are_bit_identical(request_pv):
    ctx = LifetimeContext(request_pv)
    default = build_prices(ctx.spot, request_pv.site, "low_2026_27", 2026)
    explicit = build_prices(
        ctx.spot, request_pv.site, "low_2026_27", 2026, spot_factor=1.0, tariff_factor=1.0
    )
    for field in ("buy", "sell", "spot_component", "tariff_tax_component"):
        assert np.array_equal(getattr(default, field), getattr(explicit, field))


def test_zero_escalation_reproduces_default_exactly(request_pv):
    short = _with(request_pv, lifetime_years=4)
    explicit = _with(short, spot_escalation_rate=0.0, tariff_escalation_rate=0.0)
    a = run_simulation(short).model_dump(exclude={"input_echo"})
    b = run_simulation(explicit).model_dump(exclude={"input_echo"})
    assert a == b


def test_multipliers_compound_from_year_two(request_pv):
    req = _with(request_pv, spot_escalation_rate=0.03, tariff_escalation_rate=-0.01)
    ctx = LifetimeContext(req, PriceAdjustment(spot_factor=0.7))
    assert ctx.multipliers(0) == (pytest.approx(0.7), pytest.approx(1.0))
    spot_m, tariff_m = ctx.multipliers(5)
    assert spot_m == pytest.approx(0.7 * 1.03**5)
    assert tariff_m == pytest.approx(0.99**5)
    year6 = ctx.prices(5)
    assert year6.sell == pytest.approx(ctx.spot.to_numpy() * spot_m - feed_in_fees())


def test_plans_shared_only_where_prices_allow(request_pv):
    # Strategy B's profitability gate compares absolute prices, so its plan
    # follows every price change (escalation, elafgift step); strategy A's
    # plan ignores prices and is shared by all years.
    a, b = LifetimeContext(request_pv).strategies

    flat = LifetimeContext(request_pv)
    ids = [flat.price_id(y) for y in range(4)]
    # low_2026_27: Energinet 2026 vs 2027+, reduced elafgift 2026-27, full from 2028
    assert len(set(ids)) == 3
    plans_b = [flat.plan_and_context(b, pid)[0] for pid in ids]
    assert plans_b[2] is plans_b[3]
    assert plans_b[0] is not plans_b[1] and plans_b[1] is not plans_b[2]

    escalating = LifetimeContext(_with(request_pv, spot_escalation_rate=0.02, tariff_escalation_rate=0.02))
    ids = [escalating.price_id(y) for y in range(3)]
    assert len(set(ids)) == 3
    plans_a = {id(escalating.plan_and_context(a, pid)[0]) for pid in ids}
    plans_b = {id(escalating.plan_and_context(b, pid)[0]) for pid in ids}
    assert len(plans_a) == 1
    assert len(plans_b) == 3


def test_spot_escalation_raises_arbitrage_savings(request_no_pv):
    base = simulate_lifetime(_with(request_no_pv, lifetime_years=3))
    up = simulate_lifetime(_with(request_no_pv, lifetime_years=3, spot_escalation_rate=0.10))
    b0 = [y.savings_total_dkk for y in base.years["price_optimized"]]
    b1 = [y.savings_total_dkk for y in up.years["price_optimized"]]
    assert b1[0] == pytest.approx(b0[0])
    assert b1[1] > b0[1] and b1[2] > b0[2]


def test_tariff_escalation_raises_self_consumption_savings(request_pv):
    base = simulate_lifetime(_with(request_pv, lifetime_years=2))
    up = simulate_lifetime(_with(request_pv, lifetime_years=2, tariff_escalation_rate=0.10))
    a0 = base.years["self_consumption"][1].savings_total_dkk
    a1 = up.years["self_consumption"][1].savings_total_dkk
    assert a1 > a0


def test_escalation_assumption_only_when_set(request_pv):
    short = _with(request_pv, lifetime_years=2)
    plain = " ".join(run_simulation(short).assumptions)
    escalated = " ".join(run_simulation(_with(short, spot_escalation_rate=0.02)).assumptions)
    assert "Prisfremskrivning" not in plain
    assert "Prisfremskrivning" in escalated and "+2.0%/år" in escalated


@pytest.mark.parametrize("field", ["spot_escalation_rate", "tariff_escalation_rate"])
@pytest.mark.parametrize("value", [-0.5, 0.5])
def test_escalation_bounds(field, value):
    with pytest.raises(ValueError):
        ScenarioConfig(**{field: value})
