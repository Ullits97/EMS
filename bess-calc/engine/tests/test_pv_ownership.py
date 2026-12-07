"""Existing vs. considered PV (PVSpec.ownership)."""

import pytest

from besscalc.economics import run_simulation
from besscalc.models import PVSpec
from besscalc.pv_ownership import EXISTING_PV_ASSUMPTION_DA


def _with_pv(request, **pv_fields):
    return request.model_copy(
        update={"pv": request.pv.model_copy(update={"price_dkk_installed": 54000.0, **pv_fields})}
    )


@pytest.fixture
def results(request_pv):
    return {
        "legacy": run_simulation(_with_pv(request_pv)),
        "considering": run_simulation(_with_pv(request_pv, ownership="considering")),
        "existing": run_simulation(_with_pv(request_pv, ownership="existing")),
    }


def test_omitted_ownership_behaves_like_considering(results):
    legacy, considering = results["legacy"], results["considering"]
    assert legacy.package_economics == considering.package_economics
    assert legacy.pv_economics == considering.pv_economics
    assert legacy.strategies == considering.strategies
    assert legacy.package_economics is not None
    assert legacy.package_economics.price_dkk_installed == pytest.approx(
        legacy.input_echo.battery.price_dkk_installed + 54000.0
    )


def test_existing_pv_has_no_package_or_pv_case(results):
    existing = results["existing"]
    assert existing.package_economics is None
    assert existing.pv_economics is None
    assert EXISTING_PV_ASSUMPTION_DA in existing.assumptions


def test_existing_pv_battery_case_uses_battery_price_with_pv_in_both_baselines(results):
    existing, considering = results["existing"], results["considering"]
    # Battery-only economics are identical: PV production is in both the
    # with- and without-battery cost, and only the battery price is invested.
    assert existing.strategies == considering.strategies
    b = existing.strategies["price_optimized"]
    assert b.year1.baseline_cost_dkk < existing.cost_without_pv_dkk_year1  # PV in baseline


def test_existing_pv_price_is_optional_and_ignored(request_pv):
    unpriced = request_pv.model_copy(
        update={"pv": request_pv.pv.model_copy(update={"ownership": "existing"})}
    )
    result = run_simulation(unpriced)
    assert result.package_economics is None and result.pv_economics is None


def test_unset_ownership_is_not_serialized():
    assert "ownership" not in PVSpec(kwp=6, orientation="S").model_dump()
    assert "ownership" not in PVSpec(kwp=6, orientation="S").model_dump_json()
    dumped = PVSpec(kwp=6, orientation="S", ownership="existing").model_dump()
    assert dumped["ownership"] == "existing"
