"""Optional financing view (besscalc.financing): annuity math, ÅOP,
validation, cashflow consistency, and the opt-in/byte-identical contract."""

from __future__ import annotations

import json

import pytest
from pydantic import ValidationError

from besscalc.economics import _blend, run_simulation
from besscalc.financing import (
    FinancingSpec,
    aaop,
    annuity_payment,
    compute_financing,
)
from besscalc.models import PVSpec, SimulationRequest
from besscalc.simulate import simulate_lifetime

# --- annuity formula ---------------------------------------------------------


@pytest.mark.parametrize(
    ("principal", "rate", "months", "expected"),
    [
        (100_000, 0.05, 120, 1060.66),  # textbook: 100k, 5 %, 10 years
        (200_000, 0.06, 180, 1687.71),  # 200k, 6 %, 15 years
        (10_000, 0.12, 12, 888.49),  # term 1 year, 1 %/month
        (300_000, 0.04, 360, 1432.25),  # 300k, 4 %, 30 years (mortgage tables)
    ],
)
def test_annuity_known_values(principal, rate, months, expected):
    assert annuity_payment(principal, rate, months) == pytest.approx(expected, abs=0.01)


def test_annuity_zero_interest_is_straight_line():
    assert annuity_payment(60_000, 0.0, 120) == pytest.approx(500.0)
    assert annuity_payment(12_000, 0.0, 12) == pytest.approx(1000.0)


def test_annuity_zero_principal():
    assert annuity_payment(0, 0.05, 12) == 0.0


def test_aaop_without_fees_equals_effective_rate():
    pay = annuity_payment(50_000, 0.06, 120)
    assert aaop(50_000, pay, 120) == pytest.approx((1 + 0.06 / 12) ** 12 - 1, abs=1e-9)


def test_aaop_fee_raises_cost_and_zero_rate_is_zero():
    pay_fee = annuity_payment(51_500, 0.06, 120)  # 1500 fee financed
    assert aaop(50_000, pay_fee, 120) > (1 + 0.06 / 12) ** 12 - 1
    assert aaop(12_000, 1000.0, 12) == pytest.approx(0.0, abs=1e-12)


# --- validation --------------------------------------------------------------


@pytest.mark.parametrize(
    "kwargs",
    [
        {"term_years": 10, "annual_interest_rate": -0.01},
        {"term_years": 10, "annual_interest_rate": 0.5},  # above 25 % cap
        {"term_years": 0, "annual_interest_rate": 0.05},
        {"term_years": 40, "annual_interest_rate": 0.05},
        {"term_years": 10, "annual_interest_rate": 0.05, "down_payment_dkk": -1},
        {"term_years": 10, "annual_interest_rate": 0.05, "establishment_fee_dkk": -5},
        {"term_years": 10, "annual_interest_rate": 0.05, "establishment_fee_dkk": 1e9},
    ],
)
def test_spec_field_validation(kwargs):
    with pytest.raises(ValidationError):
        FinancingSpec(**kwargs)


def _with(request: SimulationRequest, **financing) -> SimulationRequest:
    data = request.model_dump()
    data["financing"] = financing
    return SimulationRequest(**data)


def test_down_payment_must_be_below_price(request_no_pv):
    price = request_no_pv.battery.price_dkk_installed
    with pytest.raises(ValidationError, match="Udbetalingen"):
        _with(request_no_pv, down_payment_dkk=price, term_years=5, annual_interest_rate=0.05)


def test_aaop_above_legal_cap_rejected(request_no_pv):
    # Small loan, large fee, short term -> ÅOP far above 35 %.
    price = request_no_pv.battery.price_dkk_installed
    with pytest.raises(ValidationError, match="ÅOP"):
        _with(
            request_no_pv,
            down_payment_dkk=price - 5000,
            term_years=1,
            annual_interest_rate=0.2,
            establishment_fee_dkk=3000,
        )


# --- engine integration ------------------------------------------------------


@pytest.fixture(scope="module")
def lifetime(request_no_pv_module):
    req = request_no_pv_module
    raw = simulate_lifetime(req)
    a = raw.years["self_consumption"]
    b = raw.years["price_optimized"]
    headline = [_blend(by, ay, req.scenario.realism_factor) for by, ay in zip(b, a)]
    return req, raw, headline, b


@pytest.fixture(scope="module")
def request_no_pv_module():
    from besscalc.models import (
        BatterySpec,
        ConsumptionSpec,
        ScenarioConfig,
        SiteSpec,
    )

    return SimulationRequest(
        battery=BatterySpec(
            name="Test 10 kWh",
            capacity_kwh=10.0,
            power_kw=5.0,
            roundtrip_efficiency=0.92,
            depth_of_discharge=0.90,
            lifetime_years=15,
            price_dkk_installed=45000.0,
        ),
        consumption=ConsumptionSpec(annual_kwh=4500.0, profile="base"),
        site=SiteSpec(price_area="DK2", dso="radius"),
        scenario=ScenarioConfig(),
    )


def test_absent_financing_returns_none(lifetime):
    req, raw, headline, b = lifetime
    assert compute_financing(req, raw, headline, b) is None


def test_cashflow_consistency(lifetime):
    req, raw, headline, b = lifetime
    fin_req = _with(req, down_payment_dkk=5000, term_years=10, annual_interest_rate=0.07,
                    establishment_fee_dkk=1500)
    f = compute_financing(fin_req, raw, headline, b)
    assert f is not None
    assert f.loan_amount_dkk == pytest.approx(40_000)
    assert f.monthly_payment_dkk == pytest.approx(annuity_payment(41_500, 0.07, 120))
    assert f.total_repayable_dkk == pytest.approx(f.monthly_payment_dkk * 120, abs=0.01)
    assert f.total_interest_dkk == pytest.approx(f.total_repayable_dkk - 41_500, abs=0.01)
    assert f.total_credit_cost_dkk == pytest.approx(f.total_interest_dkk + 1500, abs=0.01)
    assert f.total_cost_incl_down_payment_dkk == pytest.approx(f.total_repayable_dkk + 5000)
    assert len(f.years) == 15
    assert f.years[9].balance_end_dkk == pytest.approx(0.0, abs=0.01)
    assert f.years[10].loan_payments_dkk == 0.0
    # Savings use the headline/upper blend of the price-optimized strategy.
    assert f.years[0].savings_dkk_low == pytest.approx(headline[0].savings_total_dkk)
    assert f.years[0].savings_dkk_high == pytest.approx(b[0].savings_total_dkk)
    avg_low = sum(y.savings_total_dkk for y in headline) / 15 / 12
    assert f.monthly_savings_avg_dkk_low == pytest.approx(avg_low)
    assert f.net_monthly_year1_dkk_low == pytest.approx(
        headline[0].savings_total_dkk / 12 - f.monthly_payment_dkk
    )
    # Cumulative includes the down payment and matches the yearly nets.
    assert f.years[-1].cumulative_dkk_low == pytest.approx(
        -5000 + sum(y.net_dkk_low for y in f.years)
    )
    # NPV by hand.
    rate = req.scenario.discount_rate
    manual = -5000 + sum(y.net_dkk_low / (1 + rate) ** y.year for y in f.years)
    assert f.npv_dkk == pytest.approx(manual)
    assert f.notes_da and "ikke et kredittilbud" in f.notes_da[0]


def test_zero_interest_and_break_even(lifetime):
    req, raw, headline, b = lifetime
    fin_req = _with(req, down_payment_dkk=0, term_years=5, annual_interest_rate=0.0)
    f = compute_financing(fin_req, raw, headline, b)
    assert f.total_interest_dkk == pytest.approx(0.0, abs=1e-6)
    assert f.total_credit_cost_dkk == pytest.approx(0.0, abs=1e-6)
    assert f.aaop == pytest.approx(0.0, abs=1e-9)
    assert f.monthly_payment_dkk == pytest.approx(45_000 / 60)
    for be, cum in ((f.break_even_year_low, "cumulative_dkk_high"),
                    (f.break_even_year_high, "cumulative_dkk_low")):
        values = [getattr(y, cum) for y in f.years]
        if be is None:
            assert all(v < 0 for v in values)
        else:
            assert values[be - 1] >= 0 and all(v < 0 for v in values[: be - 1])


def test_term_one_year(lifetime):
    req, raw, headline, b = lifetime
    f = compute_financing(
        _with(req, term_years=1, annual_interest_rate=0.12), raw, headline, b
    )
    assert f.term_months == 12
    assert f.years[0].loan_payments_dkk == pytest.approx(f.monthly_payment_dkk * 12)
    assert f.years[0].balance_end_dkk == pytest.approx(0.0, abs=0.01)
    assert f.years[1].loan_payments_dkk == 0.0


def test_term_longer_than_lifetime_extends_cashflow(lifetime):
    req, raw, headline, b = lifetime
    f = compute_financing(
        _with(req, term_years=20, annual_interest_rate=0.05), raw, headline, b
    )
    assert len(f.years) == 20
    assert f.years[-1].savings_dkk_low == 0.0
    assert f.years[-1].loan_payments_dkk > 0


def test_priced_pv_is_financed_as_package(lifetime):
    req, raw, headline, b = lifetime
    data = req.model_dump()
    data["pv"] = PVSpec(kwp=6, orientation="S", price_dkk_installed=50_000).model_dump()
    data["financing"] = {"term_years": 10, "annual_interest_rate": 0.05}
    pv_req = SimulationRequest(**data)
    f = compute_financing(pv_req, raw, headline, b)
    assert f.includes_pv and f.financed_price_dkk == pytest.approx(95_000)
    assert f.years[0].savings_dkk_low == pytest.approx(
        raw.no_pv_years[0] - headline[0].cost_dkk
    )


# --- opt-in contract -----------------------------------------------------------


def test_default_output_unchanged_and_financing_only_adds(request_no_pv):
    base = run_simulation(request_no_pv)
    dumped = json.loads(base.model_dump_json())
    assert "financing" not in dumped
    assert "financing" not in dumped["input_echo"]

    fin_req = _with(request_no_pv, term_years=10, annual_interest_rate=0.06)
    with_fin = json.loads(run_simulation(fin_req).model_dump_json())
    assert with_fin["financing"]["term_years"] == 10
    assert with_fin["input_echo"]["financing"]["term_years"] == 10
    # Everything else is identical.
    with_fin.pop("financing")
    with_fin["input_echo"].pop("financing")
    assert with_fin == dumped


def test_notes_follow_language(lifetime):
    req, raw, headline, b = lifetime
    fin_req = _with(req, term_years=10, annual_interest_rate=0.0695)
    da = compute_financing(fin_req, raw, headline, b)
    en = compute_financing(fin_req, raw, headline, b, "en")
    assert da.notes == da.notes_da and "6,95" in da.notes_da[1]
    assert en.notes_da == da.notes_da  # notes_da always Danish
    assert "not a credit offer" in en.notes[0] and "6.95" in en.notes[1]
