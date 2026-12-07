"""Opt-in Danish tax/tariff policy scenarios (besscalc.tax_scenarios)."""

from __future__ import annotations

import copy

import pytest

from besscalc import prices as prices_mod
from besscalc import simulate as simulate_mod
from besscalc import tax_scenarios as ts
from besscalc.data import DataError
from besscalc.economics import run_simulation
from besscalc.simulate import simulate_lifetime

EXPECTED_IDS = ["vedtaget", "lav_afgift_fortsaetter", "tilbage_til_tidligere_niveau"]


@pytest.fixture(scope="module")
def pv_case():
    from besscalc.models import (
        BatterySpec,
        ConsumptionSpec,
        PVSpec,
        ScenarioConfig,
        SimulationRequest,
        SiteSpec,
    )

    request = SimulationRequest(
        battery=BatterySpec(
            name="T 10",
            capacity_kwh=10.0,
            power_kw=5.0,
            roundtrip_efficiency=0.92,
            depth_of_discharge=0.9,
            lifetime_years=15,
            price_dkk_installed=45000.0,
        ),
        pv=PVSpec(kwp=6.0, orientation="S"),
        consumption=ConsumptionSpec(annual_kwh=5500.0, profile="base_ev"),
        site=SiteSpec(price_area="DK1", dso="n1"),
        scenario=ScenarioConfig(),
    )
    raw = simulate_lifetime(request)
    return request, raw, ts.compute_tax_scenarios(request, raw)


def test_config_has_three_dated_sourced_scenarios():
    cfg = ts.load_tax_scenarios()
    assert list(cfg["scenarios"]) == EXPECTED_IDS
    assert cfg["meta"]["version_date"]
    for scen in cfg["scenarios"].values():
        for key in ts.TIMELINES:
            for step in scen[key]:
                assert isinstance(step["verified"], bool)
                assert isinstance(step["from"], int)
    # The legislated 2026-27 rate: 0.8 øre/kWh, sourced and verified.
    first = cfg["scenarios"]["vedtaget"]["elafgift_dkk_kwh"][0]
    assert first["value"] == pytest.approx(0.008)
    assert first["source"] == "lov_1775_2025" and first["verified"] is True


def test_timeline_lookup():
    assert ts.rate_for_year("vedtaget", "elafgift_dkk_kwh", 2026) == pytest.approx(0.008)
    assert ts.rate_for_year("vedtaget", "elafgift_dkk_kwh", 2027) == pytest.approx(0.008)
    assert ts.rate_for_year("vedtaget", "elafgift_dkk_kwh", 2028) == pytest.approx(0.727)
    assert ts.rate_for_year("vedtaget", "elafgift_dkk_kwh", 2040) == pytest.approx(0.727)
    assert ts.rate_for_year("vedtaget", "elafgift_dkk_kwh", 2020) == pytest.approx(0.008)
    assert ts.rate_for_year("lav_afgift_fortsaetter", "elafgift_dkk_kwh", 2040) == pytest.approx(
        0.008
    )
    assert ts.rate_for_year("vedtaget", "energinet_dkk_kwh", 2027) == pytest.approx(0.105)


@pytest.mark.parametrize(
    "mutate, match",
    [
        (lambda c: c["scenarios"]["vedtaget"]["elafgift_dkk_kwh"].reverse(), "ascending"),
        (
            lambda c: c["scenarios"]["vedtaget"]["elafgift_dkk_kwh"][0].pop("verified"),
            "verified",
        ),
        (
            lambda c: c["scenarios"]["vedtaget"]["elafgift_dkk_kwh"][0].update(source="nope"),
            "unknown source",
        ),
        (lambda c: c["scenarios"]["vedtaget"].update(energinet_dkk_kwh=[]), "empty"),
    ],
)
def test_validation_rejects_bad_config(mutate, match):
    cfg = copy.deepcopy(ts.load_tax_scenarios())
    mutate(cfg)
    with pytest.raises(DataError, match=match):
        ts.validate_config(cfg)


def test_scenario_ordering_matches_policy(pv_case):
    _, _, result = pv_case
    by_id = {s.id: s for s in result.scenarios}
    assert [s.id for s in result.scenarios] == EXPECTED_IDS
    low = by_id["lav_afgift_fortsaetter"].strategies["price_optimized"]
    leg = by_id["vedtaget"].strategies["price_optimized"]
    high = by_id["tilbage_til_tidligere_niveau"].strategies["price_optimized"]
    # Higher per-kWh charges -> more value per avoided kWh -> better economics.
    assert low.annual_savings_dkk_low < leg.annual_savings_dkk_low < high.annual_savings_dkk_low
    assert low.npv_dkk < leg.npv_dkk < high.npv_dkk
    # 2026-27 are identical across scenarios (the cut is law in all of them).
    for i in (0, 1):
        assert by_id["lav_afgift_fortsaetter"].years[i].savings_dkk == pytest.approx(
            by_id["tilbage_til_tidligere_niveau"].years[i].savings_dkk
        )
    assert by_id["lav_afgift_fortsaetter"].hypothetical
    assert not by_id["vedtaget"].hypothetical
    assert {s.id for s in result.sources} >= {"lov_1775_2025", "energinet_tarifkatalog_2026"}


def test_identity_scenario_reproduces_base_result(pv_case, monkeypatch):
    """A scenario equal to the base pricing must give the base economics."""
    request, raw, _ = pv_case
    base = run_simulation(request)
    en = prices_mod.energinet_flat()
    years = range(raw.start_year, raw.start_year + request.battery.lifetime_years)
    timeline = [
        {
            "from": y,
            "value": prices_mod.elafgift_for_year(request.scenario.tax_scenario, y),
            "source": None,
            "verified": False,
        }
        for y in years
    ]
    cfg = copy.deepcopy(ts.load_tax_scenarios())
    cfg["scenarios"] = {
        "identity": {
            "label_da": "x",
            "description_da": "x",
            "elafgift_dkk_kwh": timeline,
            "energinet_dkk_kwh": [{"from": 2026, "value": en, "source": None, "verified": False}],
            "dso_tariff_factor": [{"from": 2026, "value": 1.0, "source": None, "verified": False}],
        }
    }
    monkeypatch.setattr(ts, "load_tax_scenarios", lambda: cfg)
    got = ts.compute_tax_scenarios(request, raw).scenarios[0].strategies
    for name in ("self_consumption", "price_optimized"):
        exp = base.strategies[name]
        assert got[name].annual_savings_dkk_low == pytest.approx(exp.annual_savings_dkk_low)
        assert got[name].annual_savings_dkk_high == pytest.approx(exp.annual_savings_dkk_high)
        assert got[name].npv_dkk == pytest.approx(exp.npv_dkk)
        assert got[name].npv_dkk_high == pytest.approx(exp.npv_dkk_high)
        assert got[name].payback_years_low == exp.payback_years_low
        assert got[name].payback_years_high == exp.payback_years_high


def test_repricing_matches_full_resimulation(pv_case, monkeypatch):
    """Analytic re-pricing equals actually re-simulating with a different
    elafgift timeline (year-1 rate kept equal, so the dispatch plan is the
    same and the comparison is exact)."""
    request, raw, _ = pv_case
    base_el = prices_mod.elafgift_for_year
    scen = request.scenario.tax_scenario
    y1 = raw.start_year

    def alt_el(_scenario, year):
        return base_el(scen, y1) if year == y1 else 0.30 + 0.01 * (year - y1)

    monkeypatch.setattr(simulate_mod, "elafgift_for_year", alt_el)
    monkeypatch.setattr(prices_mod, "elafgift_for_year", alt_el)
    resim = simulate_lifetime(request)

    vat = prices_mod.vat_factor()
    en = prices_mod.energinet_flat()
    from besscalc.data import load_spot

    residual = ts._residual_import_kwh(request, len(load_spot(request.site.price_area)))
    for name in ("self_consumption", "price_optimized"):
        for i, run in enumerate(resim.years[name]):
            year = y1 + i
            got = ts.reprice_year(
                raw.years[name][i],
                residual,
                base_el(scen, year) + en,
                alt_el(scen, year) + en,
                1.0,
                vat,
            )
            assert got == pytest.approx(run.savings_total_dkk, rel=1e-9, abs=1e-6), (name, year)
