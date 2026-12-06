"""Text catalogue (i18n): every Danish key has an English twin with the same
placeholders, and the default (Danish) output is byte-identical to the
pre-catalogue hard-coded strings."""

from __future__ import annotations

import string
from types import SimpleNamespace

import pytest

from besscalc.data import load_reference_meta, load_tariffs, load_taxes
from besscalc.economics import build_assumptions
from besscalc.models import (
    DISCLAIMER,
    BatterySpec,
    ConsumptionSpec,
    PVSpec,
    ScenarioConfig,
    SimulationRequest,
    SiteSpec,
)
from besscalc.texts import LANGUAGES, TEXTS, normalize_language, text

# SPEC §10 wording, verbatim — must never drift.
SPEC_DISCLAIMER = (
    "Beregningen er vejledende og baseret på historiske priser og standardforudsætninger. "
    "Den udgør ikke finansiel, teknisk eller skattemæssig rådgivning. Faktiske besparelser "
    "afhænger af fremtidige elpriser, afgifter, tariffer, forbrugsmønster og batteriets "
    "faktiske ydelse og kan afvige væsentligt."
)


def _placeholders(template: str) -> set[tuple[str, str]]:
    return {
        (name, spec or "")
        for _, name, spec, _ in string.Formatter().parse(template)
        if name is not None
    }


def test_every_danish_key_has_english():
    assert set(TEXTS) == set(LANGUAGES)
    assert set(TEXTS["en"]) == set(TEXTS["da"])
    for key, da in TEXTS["da"].items():
        en = TEXTS["en"][key]
        assert en.strip(), f"empty English text for {key}"
        assert _placeholders(en) == _placeholders(da), f"placeholder mismatch for {key}"


def test_config_notes_have_english():
    taxes = load_taxes()
    for key in [k for k in taxes if k.endswith("_da")]:
        assert taxes.get(key[:-3] + "_en"), f"taxes.yaml: {key} has no _en twin"


def test_disclaimer_unchanged():
    assert DISCLAIMER == SPEC_DISCLAIMER
    assert text(None, "disclaimer") == SPEC_DISCLAIMER
    assert text("xx", "disclaimer") == SPEC_DISCLAIMER  # unknown -> Danish
    assert normalize_language("en") == "en"


def _legacy_danish_assumptions(request: SimulationRequest, reference_year: int) -> list[str]:
    """Frozen copy of build_assumptions as it was before the text catalogue."""
    meta = load_reference_meta()
    tariff_meta = load_tariffs().get("meta", {})
    taxes = load_taxes()
    dso_name = load_tariffs()["dsos"][request.site.dso].get("display_name", request.site.dso)

    source = meta.get("spot_source", "ukendt kilde")
    assumptions = [
        f"Referenceår for priser og profiler: {reference_year} ({source}).",
    ]
    if meta.get("synthetic"):
        assumptions.append(
            "ADVARSEL: Referencedata er syntetiske pladsholdere — kør ingestion-scripts "
            "med rigtige data, før resultater vises eksternt."
        )
    assumptions += [
        f"Netselskab: {dso_name}, tarifversion {tariff_meta.get('version_date', 'ukendt')}"
        + (" (satser ikke verificeret)." if not tariff_meta.get("verified") else "."),
        f"Afgiftsscenarie: {request.scenario.tax_scenario} med årsindekseret elafgift; "
        f"moms {taxes['vat_rate'] * 100:.0f}% på hele købsprisen (satser ikke verificeret).",
        f"Elaftale: spotpris + {request.site.supplier_markup_dkk_kwh * 100:.1f} øre/kWh "
        "leverandørtillæg.",
        f"Forbrugsprofil: '{request.consumption.profile}' "
        f"({request.consumption.annual_kwh:.0f} kWh/år), standardiseret syntetisk profil.",
        (
            f"Solceller: {request.pv.kwp:.1f} kWp, orientering {request.pv.orientation}, "
            f"hældning {request.pv.tilt_deg}°."
            if request.pv
            else "Ingen solceller medregnet."
        ),
        f"Batteridegradering: lineær {request.battery.calendar_degradation_pct_yr:.1f}%/år "
        f"over {request.battery.lifetime_years} år; hvert år simuleres med reduceret kapacitet.",
        f"Prisoptimeret styring antager kendte day-ahead-priser; gevinsten er skaleret med "
        f"realismefaktor {request.scenario.realism_factor:.2f} (interval viser begge).",
        "Batteriet eksporterer ikke til nettet (kun solcelleoverskud sælges) — det holder "
        "afgiftsbehandlingen simpel.",
        "Salg afregnes som spot minus indfødningsgebyr; ingen elafgift eller moms på salg for "
        "private (regler ikke verificeret). " + taxes.get("sell_side_note_da", ""),
        f"Nutidsværdi (NPV) beregnet med {request.scenario.discount_rate * 100:.1f}% "
        "diskonteringsrente.",
    ]
    if request.pv and request.pv.price_dkk_installed:
        assumptions.append(
            "Solceller alene og den samlede pakke (solceller + batteri): tilbagebetalingstid "
            f"og nutidsværdi beregnes over samme horisont ({request.battery.lifetime_years} år) "
            "og diskonteringsrente som batteriet, uden separat levetid for solcelleanlægget."
        )
    return assumptions


def _request(pv: PVSpec | None, dso: str, area: str, **scenario) -> SimulationRequest:
    return SimulationRequest(
        battery=BatterySpec(
            name="T",
            capacity_kwh=7.5,
            power_kw=3.7,
            roundtrip_efficiency=0.9,
            depth_of_discharge=0.95,
            calendar_degradation_pct_yr=2.25,
            lifetime_years=12,
            price_dkk_installed=41000,
        ),
        pv=pv,
        consumption=ConsumptionSpec(annual_kwh=6234.6, profile="base_ev_hp"),
        site=SiteSpec(price_area=area, dso=dso, supplier_markup_dkk_kwh=0.0525),
        scenario=ScenarioConfig(**scenario),
    )


REQUESTS = [
    _request(None, "radius", "DK2"),
    _request(PVSpec(kwp=6.25, orientation="E_W", tilt_deg=20), "n1", "DK1"),
    _request(
        PVSpec(kwp=9, orientation="SE_SW", price_dkk_installed=78000),
        "cerius",
        "DK2",
        tax_scenario="normalized_post_2027",
        realism_factor=0.775,
        discount_rate=0.035,
    ),
]


@pytest.mark.parametrize("request_", REQUESTS)
def test_default_danish_assumptions_byte_identical(request_):
    raw = SimpleNamespace(reference_year=2025)
    expected = _legacy_danish_assumptions(request_, 2025)
    assert build_assumptions(request_, raw) == expected
    assert build_assumptions(request_, raw, "da") == expected


@pytest.mark.parametrize("request_", REQUESTS)
def test_english_assumptions(request_):
    raw = SimpleNamespace(reference_year=2025)
    da = build_assumptions(request_, raw)
    en = build_assumptions(request_, raw, "en")
    assert len(en) == len(da)
    assert en != da
    joined = " ".join(en)
    for token in ("Reference year", "tariff version", "realism factor", "degradation"):
        assert token in joined
    # No Danish-only words leak into the English list.
    for word in ("Referenceår", "Netselskab", "Elaftale", "ikke verificeret", "skattepligtigt"):
        assert word not in joined
