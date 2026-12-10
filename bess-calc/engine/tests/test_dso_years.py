"""Year-indexed DSO tariffs (dso_years.py, tariffs.yaml `by_year`)."""

import numpy as np
import pandas as pd
import pytest

from besscalc import dso_years
from besscalc.economics import run_simulation
from besscalc.models import (
    BatterySpec,
    ConsumptionSpec,
    PVSpec,
    ScenarioConfig,
    SimulationRequest,
    SiteSpec,
)
from besscalc.optimal_lifetime import exact_years
from besscalc.prices import build_prices, dso_tariff_series, feed_in_fees
from besscalc.simulate import LifetimeInputs, simulate_lifetime


def _index(*stamps: str) -> pd.DatetimeIndex:
    return pd.DatetimeIndex([pd.Timestamp(s, tz="Europe/Copenhagen") for s in stamps])


def _request(dso="n1", years=4, rule=None, pv=True, tax="low_2026_27") -> SimulationRequest:
    return SimulationRequest(
        battery=BatterySpec(
            name="T",
            capacity_kwh=10.0,
            power_kw=5.0,
            roundtrip_efficiency=0.92,
            depth_of_discharge=0.9,
            lifetime_years=years,
            price_dkk_installed=45000.0,
        ),
        pv=PVSpec(kwp=6.0, orientation="S") if pv else None,
        consumption=ConsumptionSpec(annual_kwh=5500.0, profile="base"),
        site=SiteSpec(price_area="DK1" if dso == "n1" else "DK2", dso=dso),
        scenario=ScenarioConfig(tax_scenario=tax, dso_tariff_rule=rule),
    )


@pytest.mark.parametrize("dso", ["radius", "n1", "cerius"])
def test_published_years_and_flat_rule(dso):
    assert dso_years.published_years(dso) == [2026, 2027]
    assert dso_years.sheet_year(dso, 2026) == 2026
    assert dso_years.sheet_year(dso, 2027) == 2027
    assert dso_years.sheet_year(dso, 2040) == 2027  # last known held flat
    assert dso_years.sheet_year(dso, 2040, "first_year_flat") == 2026
    assert dso_years.sheet(dso, 2027)["verified"] is True
    assert dso_years.sheet(dso, 2027)["source"]


def test_unknown_rule_rejected():
    with pytest.raises(ValueError):
        dso_years.sheet_year("n1", 2027, "guess")


@pytest.mark.parametrize(
    "dso, winter_peak, summer_peak, feed_in",
    [
        ("radius", 1.043399, 0.452139, 0.004307),
        ("n1", 0.884941, 0.383474, 0.017757),
        ("cerius", 1.109871, 0.480944, 0.009838),
    ],
)
def test_2027_sheets(dso, winter_peak, summer_peak, feed_in):
    """Published 2027 C tariffs (DataHub / DSO price sheets, docs/nettariffer.md)."""
    idx = _index("2027-01-15 18:00", "2027-07-15 18:00")
    rates = dso_tariff_series(idx, dso, sheet_year=2027)
    assert rates[0] == pytest.approx(winter_peak)
    assert rates[1] == pytest.approx(summer_peak)
    assert feed_in_fees(dso, 2027) == pytest.approx(0.0053 + feed_in)


def test_n1_2027_season_change():
    """N1 from 2027: winter Nov-Apr, summer May-Oct (time bands unchanged)."""
    assert dso_years.winter_months("n1", 2026) == frozenset({10, 11, 12, 1, 2, 3})
    assert dso_years.winter_months("n1", 2027) == frozenset({11, 12, 1, 2, 3, 4})
    idx = _index("2027-04-15 18:00", "2027-10-15 18:00", "2027-05-15 03:00")
    rates = dso_tariff_series(idx, "n1", sheet_year=2027)
    assert rates.tolist() == pytest.approx([0.884941, 0.383474, 0.098327])
    # Radius/Cerius keep Oct-Mar.
    assert dso_years.winter_months("radius", 2027) == dso_years.DEFAULT_WINTER_MONTHS


def test_build_prices_resolves_the_years_sheet():
    idx = _index("2030-01-15 18:00")
    spot = pd.Series([0.5], index=idx)
    site = SiteSpec(price_area="DK2", dso="radius")
    p_default = build_prices(spot, site, "low_2026_27", 2030)
    p_2027 = build_prices(spot, site, "low_2026_27", 2030, dso_year=2027)
    p_2026 = build_prices(spot, site, "low_2026_27", 2030, dso_year=2026)
    assert p_default.buy[0] == p_2027.buy[0]
    assert p_2027.buy[0] - p_2026.buy[0] == pytest.approx((1.043399 - 0.955573) * 1.25)
    assert p_2027.sell[0] - p_2026.sell[0] == pytest.approx(-(0.004307 - 0.004158))


@pytest.mark.parametrize("tax", ["low_2026_27", "normalized_post_2027"])
def test_shifted_years_equal_full_rebuild(tax):
    """A later-sheet year (sheet year built in full + flat shift) equals the
    year's prices built directly."""
    req = _request(years=5, tax=tax)
    life = LifetimeInputs(req)
    from besscalc.data import load_spot

    spot = load_spot("DK1")
    for k in range(5):
        _, _, prices, _, _ = life.year(k)
        direct = build_prices(spot, req.site, tax, 2026 + k)
        np.testing.assert_allclose(prices.buy, direct.buy, rtol=0, atol=1e-12)
        np.testing.assert_array_equal(prices.sell, direct.sell)


def test_first_year_flat_is_the_old_rule():
    flat = simulate_lifetime(_request(rule="first_year_flat"))
    new = simulate_lifetime(_request())
    assert flat.no_pv_years[0] == new.no_pv_years[0]  # year 1 = 2026 sheet either way
    assert new.no_pv_years[1] > flat.no_pv_years[1]  # 2027 tariffs are higher
    assert new.no_pv_years[3] - new.no_pv_years[2] == pytest.approx(0.0, abs=1e-6)


def test_regime_boundaries_unchanged_for_optimal_sampling():
    """2026, 2027 and 2028+ stay the three price regimes (DSO step and
    Energinet step coincide in 2027), so C samples the same exact years."""
    life = LifetimeInputs(_request(years=15))
    assert exact_years(life, 15, True) == [0, 1, 2, 14]


def test_result_lists_known_and_assumed_years():
    res = run_simulation(_request(years=4, pv=False))
    table = [(r.year, r.tariff_year, r.known) for r in res.dso_tariff_years]
    assert table == [(2026, 2026, True), (2027, 2027, True), (2028, 2027, False), (2029, 2027, False)]
    line = next(a for a in res.assumptions if a.startswith("Nettarif (N1)"))
    assert "offentliggjorte tariffer for 2026 og 2027" in line
    assert "fra 2028 er 2027-tariffen fastholdt i faste priser" in line
    assert "Fra 2027 gælder sommertariffen i maj–oktober (før april–september)." in line
    dumped = res.model_dump(mode="json")
    assert dumped["dso_tariff_years"][2] == {"year": 2028, "tariff_year": 2027, "known": False}
    assert "dso_tariff_rule" not in dumped["input_echo"]["scenario"]


def test_result_first_year_flat_and_short_horizon():
    res = run_simulation(_request(dso="radius", years=4, pv=False, rule="first_year_flat"))
    assert [r.known for r in res.dso_tariff_years] == [True, False, False, False]
    line = next(a for a in res.assumptions if a.startswith("Nettarif (Radius Elnet)"))
    assert "2026-tariffen bruges i alle år" in line and "2027 er ikke medregnet" in line
    short = run_simulation(_request(dso="cerius", years=2, pv=False))
    line = next(a for a in short.assumptions if a.startswith("Nettarif (Cerius)"))
    assert line == "Nettarif (Cerius): offentliggjorte tariffer for 2026 og 2027."
