"""Danish end-user text: decimal comma, no internal codes, no developer text."""

import re

import pytest

from besscalc.economics import run_simulation
from besscalc.format_da import fmt_number, fmt_percent
from besscalc.models import (
    BatterySpec,
    ConsumptionSpec,
    PVSpec,
    ScenarioConfig,
    SimulationRequest,
    SiteSpec,
)

# "5.2" / "0.90" / "1.2345" are decimal points; "12.500" and "1.250.000" are
# Danish thousands separators and allowed.
DECIMAL_POINT = re.compile(r"\d\.\d(?!\d\d(?:\D|$))")
SNAKE_CODE = re.compile(r"\b[A-Za-z0-9]+_[A-Za-z0-9_]+\b")
DEVELOPER_TEXT = re.compile(r"\.py\b|SYNTHETIC|placeholder|ingestion|fetch_", re.IGNORECASE)


def test_fmt_number():
    assert fmt_number(12500) == "12.500"
    assert fmt_number(5.2, 1) == "5,2"
    assert fmt_number(0.9, 2) == "0,90"
    assert fmt_number(1234567.891, 2) == "1.234.567,89"
    assert fmt_number(-1.5, 1) == "-1,5"
    assert fmt_percent(4.0, 1) == "4,0 %"
    assert fmt_percent(25) == "25 %"


def test_patterns_self_check():
    assert DECIMAL_POINT.search("spotpris + 5.2 øre/kWh")
    assert DECIMAL_POINT.search("realismefaktor 0.90")
    assert DECIMAL_POINT.search("4.0%")
    assert not DECIMAL_POINT.search("12.500 kWh/år og 1.250.000 kr.")
    assert not DECIMAL_POINT.search("tarifversion 2026-01-01, 4,0 %")
    assert SNAKE_CODE.search("Afgiftsscenarie: low_2026_27")
    assert SNAKE_CODE.search("orientering E_W")
    assert not SNAKE_CODE.search("nedsat elafgift 2026–27, derefter fuld sats")


def _requests():
    for orientation, profile, tax in [
        ("S", "base", "low_2026_27"),
        ("SE_SW", "base_ev", "normalized_post_2027"),
        ("E_W", "base_hp", "low_2026_27"),
        (None, "base_ev_hp", "normalized_post_2027"),
    ]:
        yield SimulationRequest(
            battery=BatterySpec(
                name="Standard 10 kWh",
                capacity_kwh=10.5,
                power_kw=5.0,
                roundtrip_efficiency=0.92,
                depth_of_discharge=0.9,
                calendar_degradation_pct_yr=2.25,
                lifetime_years=15,
                price_dkk_installed=52000.0,
            ),
            pv=(
                PVSpec(kwp=6.5, orientation=orientation, price_dkk_installed=54000.0)
                if orientation
                else None
            ),
            consumption=ConsumptionSpec(annual_kwh=12500.0, profile=profile),
            site=SiteSpec(price_area="DK2", dso="radius", supplier_markup_dkk_kwh=0.052),
            scenario=ScenarioConfig(tax_scenario=tax, realism_factor=0.85, discount_rate=0.015),
        )


@pytest.mark.parametrize("request_", list(_requests()))
def test_user_facing_danish_text_is_clean(request_):
    result = run_simulation(request_)
    texts = list(result.assumptions) + [result.disclaimer]
    texts += [s.label_da for s in result.strategies.values()]
    for text in texts:
        assert not DECIMAL_POINT.search(text), f"decimal point in: {text}"
        assert not SNAKE_CODE.search(text), f"internal code in: {text}"
        assert not DEVELOPER_TEXT.search(text), f"developer text in: {text}"
    joined = " ".join(result.assumptions)
    assert "12.500 kWh/år" in joined
    assert "5,2 øre/kWh" in joined
    assert "1,5 % diskonteringsrente" in joined
    assert "realismefaktor 0,85" in joined
    assert re.search(r"kalenderaldring 2,[23] %/år plus cyklusaldring", joined)
    assert "Prisoptimeret styring: ca. " in joined
    if request_.pv:
        assert "6,5 kWp" in joined
        assert "Optimal styring (beta) beregnes automatisk" in joined
    else:
        assert "Optimal styring" not in joined


def _assert_clean(texts):
    for text in texts:
        assert not DECIMAL_POINT.search(text), f"decimal point in: {text}"
        assert not SNAKE_CODE.search(text), f"internal code in: {text}"
        assert not DEVELOPER_TEXT.search(text), f"developer text in: {text}"


def test_existing_pv_and_advanced_texts_are_clean():
    from besscalc.advanced import AdvancedOverrides

    base = next(_requests())
    existing = base.model_copy(
        update={"pv": base.pv.model_copy(update={"ownership": "existing"})}
    )
    _assert_clean(run_simulation(existing).assumptions)
    advanced = existing.model_copy(
        update={
            "advanced": AdvancedOverrides.model_validate(
                {"battery": {"roundtrip_efficiency_pct": 88.5}, "pv": {"tilt_deg": 25}}
            )
        }
    )
    _assert_clean(run_simulation(advanced).assumptions)


def test_data_status_follows_reference_meta():
    """Real reference data (meta synthetic: false): no test-data warning, and
    the sources are named in plain Danish."""
    from besscalc.data import load_reference_meta

    meta = load_reference_meta()
    joined = " ".join(run_simulation(next(_requests())).assumptions)
    if meta.get("synthetic"):
        assert "syntetiske testdata" in joined
    else:
        assert "ADVARSEL" not in joined
        assert "syntetiske testdata" not in joined
        assert "Energi Data Service" in joined
        assert "DataHub" in joined
