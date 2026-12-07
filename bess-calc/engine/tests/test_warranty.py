"""Optional warranty check (besscalc.warranty): throughput/cycle math on
synthetic lifetime runs, plus one end-to-end run on the reference data."""

from __future__ import annotations

import math

import pytest
from pydantic import ValidationError

from besscalc.economics import run_simulation
from besscalc.simulate import LifetimeRaw, YearRun
from besscalc.warranty import WarrantyTerms, check_warranty, run_simulation_with_warranty


def _year(discharge_kwh: float) -> YearRun:
    return YearRun(
        cost_dkk=0.0,
        baseline_cost_dkk=0.0,
        savings_self_consumption_dkk=0.0,
        savings_arbitrage_dkk=0.0,
        savings_tariff_avoidance_dkk=0.0,
        import_kwh=0.0,
        export_kwh=0.0,
        charge_kwh=0.0,
        discharge_kwh=discharge_kwh,
        losses_kwh=0.0,
    )


def _raw(a_kwh: float, b_kwh: float, years: int = 15) -> LifetimeRaw:
    """Constant bus-side discharge per year for both strategies."""
    return LifetimeRaw(
        years={
            "self_consumption": [_year(a_kwh) for _ in range(years)],
            "price_optimized": [_year(b_kwh) for _ in range(years)],
        },
        reference_year=2024,
        start_year=2026,
        no_pv_years=[0.0] * years,
    )


@pytest.fixture
def one_way(request_pv) -> float:
    return math.sqrt(request_pv.battery.roundtrip_efficiency)


def test_efc_and_throughput_are_cell_side(request_pv, one_way):
    # 9 kWh usable; 1800 kWh delivered -> 1800/one_way at the cells
    raw = _raw(1800.0, 3600.0)
    check = check_warranty(request_pv, raw, WarrantyTerms(years=10))
    a = check.strategies["self_consumption"]
    assert check.usable_capacity_kwh == pytest.approx(9.0)
    assert a.throughput_mwh_per_year == pytest.approx(1.8 / one_way)
    assert a.equivalent_full_cycles_per_year == pytest.approx(1800.0 / one_way / 9.0)
    assert a.throughput_mwh_warranty_period == pytest.approx(18.0 / one_way)
    # years-only warranty: no limit, nothing expires, no warnings
    assert check.throughput_limit_mwh is None and check.limiting_factor is None
    assert not a.expires_by_throughput and a.years_until_limit is None
    assert check.warnings_da == []


def test_price_optimized_exceeds_throughput_limit(request_pv, one_way):
    b_mwh = 3.6 / one_way  # per year at the cells
    raw = _raw(1800.0, 3600.0)
    check = check_warranty(request_pv, raw, WarrantyTerms(years=10, throughput_mwh=30))
    a, b = check.strategies["self_consumption"], check.strategies["price_optimized"]
    assert check.limiting_factor == "throughput_mwh"
    assert not a.expires_by_throughput
    assert b.expires_by_throughput
    assert b.years_until_limit == pytest.approx(30 / b_mwh)
    assert b.limit_used_pct == pytest.approx(10 * b_mwh / 30 * 100)
    assert len(check.warnings_da) == 1
    w = check.warnings_da[0]
    assert w == b.warning_da
    assert w.startswith("Advarsel: Med prisoptimeret styring")
    assert "30,0 MWh gennemløb" in w and "før de 10 år" in w
    assert "Med standardstyring (egetforbrug) holder garantien hele perioden" in w


def test_strictest_limit_applies_cycles(request_pv):
    # 3000 cycles * 9 kWh = 27 MWh < 30 MWh -> cycles is binding
    raw = _raw(1000.0, 1000.0)
    check = check_warranty(
        request_pv, raw, WarrantyTerms(years=10, cycles=3000, throughput_mwh=30)
    )
    assert check.limiting_factor == "cycles"
    assert check.throughput_limit_mwh == pytest.approx(27.0)


def test_cycle_warning_text(request_pv):
    raw = _raw(4000.0, 4000.0)  # ~464 EFC/yr -> 3000 cycles reached in ~6.5 years
    check = check_warranty(request_pv, raw, WarrantyTerms(years=10, cycles=3000))
    assert all(s.expires_by_throughput for s in check.strategies.values())
    assert len(check.warnings_da) == 2
    assert "3.000 fulde cyklusser" in check.warnings_da[1]
    assert "holder garantien" not in check.warnings_da[1]


def test_no_contrast_sentence_when_self_consumption_idle(request_pv):
    # Without PV, self-consumption never cycles the battery: no "holder garantien (0,0 MWh)".
    raw = _raw(0.0, 4000.0)
    check = check_warranty(request_pv, raw, WarrantyTerms(years=10, cycles=3000))
    assert check.strategies["price_optimized"].expires_by_throughput
    assert len(check.warnings_da) == 1
    assert "holder garantien" not in check.warnings_da[0]


def test_warranty_years_beyond_lifetime_reuse_last_year(request_pv, one_way):
    raw = _raw(1000.0, 1000.0, years=5)
    check = check_warranty(request_pv, raw, WarrantyTerms(years=8))
    total = check.strategies["self_consumption"].throughput_mwh_warranty_period
    assert total == pytest.approx(8 * 1.0 / one_way)


def test_end_capacity_note(request_pv):
    raw = _raw(1000.0, 1000.0)
    # 1.5 %/yr * 10 yr -> 85 % modeled; a 90 % guarantee is stricter than the model
    check = check_warranty(request_pv, raw, WarrantyTerms(years=10, end_capacity_pct=90))
    assert check.modeled_end_capacity_pct == pytest.approx(85.0)
    assert any("85% restkapacitet" in w for w in check.warnings_da)
    relaxed = check_warranty(request_pv, raw, WarrantyTerms(years=10, end_capacity_pct=70))
    assert relaxed.warnings_da == []


@pytest.mark.parametrize(
    "bad", [{"years": 0}, {"years": 10, "cycles": 0}, {"years": 10, "end_capacity_pct": 120}]
)
def test_terms_validation(bad):
    with pytest.raises(ValidationError):
        WarrantyTerms(**bad)


def test_end_to_end_economics_unchanged(request_pv):
    """The warranty path must not alter the economic result in any way."""
    terms = WarrantyTerms(years=10, throughput_mwh=30, end_capacity_pct=70)
    result, check = run_simulation_with_warranty(request_pv, terms)
    assert result.model_dump_json() == run_simulation(request_pv).model_dump_json()
    a, b = check.strategies["self_consumption"], check.strategies["price_optimized"]
    # price-optimized dispatch cycles the battery harder than self-consumption
    assert b.equivalent_full_cycles_per_year > a.equivalent_full_cycles_per_year > 0
