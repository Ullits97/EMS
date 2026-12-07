"""Optional tax-deduction feature: off by default, net investment feeds
payback/NPV only when request.tax_deduction is set."""

from __future__ import annotations

import pytest

from besscalc.economics import npv, payback_years, run_simulation
from besscalc.models import (
    BatterySpec,
    ConsumptionSpec,
    PVSpec,
    SimulationRequest,
    SiteSpec,
)
from besscalc.tax_deduction import (
    apply_tax_deduction,
    load_tax_deduction_config,
    parameters_for_year,
)
from besscalc.tax_deduction_models import SubsidyLine, TaxDeductionSpec

BATTERY = BatterySpec(
    name="TD 10 kWh",
    capacity_kwh=10.0,
    power_kw=5.0,
    roundtrip_efficiency=0.92,
    depth_of_discharge=0.90,
    price_dkk_installed=52000.0,
)


def _request(pv: bool = True, td: TaxDeductionSpec | None = None) -> SimulationRequest:
    return SimulationRequest(
        battery=BATTERY,
        pv=PVSpec(kwp=6.0, orientation="S", price_dkk_installed=54000.0) if pv else None,
        consumption=ConsumptionSpec(annual_kwh=5500.0, profile="base_ev"),
        site=SiteSpec(price_area="DK1", dso="n1"),
        tax_deduction=td,
    )


@pytest.fixture(scope="module")
def gross_pv():
    return run_simulation(_request(pv=True))


@pytest.fixture(scope="module")
def gross_no_pv():
    return run_simulation(_request(pv=False))


def test_off_by_default_output_unchanged(gross_pv):
    assert gross_pv.tax_deduction is None
    dumped = gross_pv.model_dump_json()
    assert "tax_deduction" not in dumped  # neither in result nor input_echo


def test_all_parameters_flagged_unverified_with_source():
    cfg = load_tax_deduction_config()["haandvaerkerfradrag"]
    for period in cfg["periods"]:
        assert period["verified"] is False
        assert period["source"]
    assert cfg["eligibility"]["verified"] is False


def test_dated_parameter_selection():
    assert parameters_for_year(2025).cap_per_person_dkk == 8600
    assert parameters_for_year(2026).cap_per_person_dkk == 9000
    assert parameters_for_year(2030).valid_from == "2026-01-01"  # latest known
    assert parameters_for_year(2010).valid_from == "2025-01-01"  # earliest fallback


def test_battery_with_pv_deduction_and_subsidy(gross_pv):
    spec = TaxDeductionSpec(
        haandvaerkerfradrag=True,
        adults=2,
        labour_share_battery=0.15,
        labour_share_pv=0.25,
        subsidies=[SubsidyLine(label_da="Rabat", amount_dkk=2000)],
    )
    request = _request(pv=True, td=spec)
    result = apply_tax_deduction(request, gross_pv)
    td = result.tax_deduction
    params = parameters_for_year(2026)

    # battery: labour 7,800 < cap 18,000 -> value 7,800 * rate
    assert td.battery_eligible
    assert td.battery.labour_dkk == pytest.approx(7800)
    assert td.battery.deduction_value_dkk == pytest.approx(7800 * params.tax_value_rate)
    assert td.battery.net_dkk == pytest.approx(52000 - 7800 * params.tax_value_rate - 2000)

    # package: labour 7,800 + 13,500 = 21,300 capped at 2 x 9,000
    assert td.package.deductible_dkk == pytest.approx(18000)
    assert td.package.net_dkk == pytest.approx(106000 - 18000 * params.tax_value_rate - 2000)

    # payback/NPV recomputed on the net investment
    horizon = BATTERY.lifetime_years
    for name, s in result.strategies.items():
        g = gross_pv.strategies[name]
        assert s.annual_savings_dkk_low == g.annual_savings_dkk_low  # savings untouched
        assert s.payback_years_high == payback_years(
            td.battery.net_dkk, g.annual_savings_dkk_low, horizon
        )
        assert s.npv_dkk == pytest.approx(g.npv_dkk + (52000 - td.battery.net_dkk))
        assert td.gross_strategies[name].npv_dkk == g.npv_dkk
    # NPV shift equals exact recomputation
    b = gross_pv.strategies["price_optimized"]
    assert result.package_economics.npv_dkk > gross_pv.package_economics.npv_dkk
    assert result.pv_economics.npv_dkk > gross_pv.pv_economics.npv_dkk
    assert npv(52000, [0.0], 0.04) + (52000 - td.battery.net_dkk) == pytest.approx(
        npv(td.battery.net_dkk, [0.0], 0.04)
    )
    assert result.strategies["price_optimized"].npv_dkk > b.npv_dkk
    assert any("ikke verificeret" in a for a in result.assumptions)
    assert td.disclaimer_da.startswith("Håndværkerfradrag")


def test_battery_without_pv_not_eligible(gross_no_pv):
    spec = TaxDeductionSpec(haandvaerkerfradrag=True, adults=2)
    result = apply_tax_deduction(_request(pv=False, td=spec), gross_no_pv)
    td = result.tax_deduction
    assert not td.battery_eligible
    assert td.battery.net_dkk == 52000
    assert td.package is None and td.pv is None
    assert result.strategies == gross_no_pv.strategies
    assert any("uden solcelleanlæg" in n for n in td.notes_da)


def test_cap_per_adult_binds():
    spec_1 = TaxDeductionSpec(haandvaerkerfradrag=True, adults=1, labour_share_battery=1.0)
    spec_2 = TaxDeductionSpec(haandvaerkerfradrag=True, adults=2, labour_share_battery=1.0)
    from besscalc.tax_deduction import _adjust

    rate = parameters_for_year(2026).tax_value_rate
    one = _adjust(52000, 52000 * spec_1.labour_share_battery, 9000 * spec_1.adults, rate, 0)
    two = _adjust(52000, 52000 * spec_2.labour_share_battery, 9000 * spec_2.adults, rate, 0)
    assert one.deductible_dkk == 9000
    assert two.deductible_dkk == 18000


def test_checkbox_off_only_subsidy(gross_pv):
    spec = TaxDeductionSpec(
        haandvaerkerfradrag=False,
        subsidies=[SubsidyLine(label_da="Tilskud", pct_of_battery_price=10)],
    )
    td = apply_tax_deduction(_request(td=spec), gross_pv).tax_deduction
    assert td.battery.deduction_value_dkk == 0
    assert td.battery.subsidy_dkk == pytest.approx(5200)
    assert td.battery.net_dkk == pytest.approx(46800)
    assert td.pv.net_dkk == 54000  # subsidy only applies to the battery


def test_net_never_negative(gross_pv):
    spec = TaxDeductionSpec(subsidies=[SubsidyLine(label_da="Gratis", amount_dkk=999999)])
    td = apply_tax_deduction(_request(td=spec), gross_pv).tax_deduction
    assert td.battery.net_dkk == 0
    assert td.battery.subsidy_dkk == 52000


def test_run_simulation_hook_applies():
    spec = TaxDeductionSpec(haandvaerkerfradrag=True, adults=2)
    result = run_simulation(_request(pv=True, td=spec))
    assert result.tax_deduction is not None
    assert result.input_echo.tax_deduction == spec
