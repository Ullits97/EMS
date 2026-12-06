"""End-user text catalogue: disclaimer + assumption/warning strings per language.

Danish ("da") is the default and the source of truth; its templates must
render byte-identical to the historical hard-coded strings (the golden and
API tests pin the Danish output). English ("en") is a translation of the
same keys — a test asserts both catalogues have exactly the same keys and
placeholders.

Templates use `str.format` syntax; callers pass already-computed values.
Installer-facing texts (lead notification emails) are deliberately NOT here:
they stay Danish regardless of the end user's language.
"""

from __future__ import annotations

from typing import Literal

Language = Literal["da", "en"]
DEFAULT_LANGUAGE: Language = "da"
LANGUAGES: tuple[Language, ...] = ("da", "en")

TEXTS: dict[str, dict[str, str]] = {
    "da": {
        # Hard requirement (SPEC §10): fixed disclaimer, returned in every result.
        "disclaimer": (
            "Beregningen er vejledende og baseret på historiske priser og "
            "standardforudsætninger. Den udgør ikke finansiel, teknisk eller "
            "skattemæssig rådgivning. Faktiske besparelser afhænger af fremtidige "
            "elpriser, afgifter, tariffer, forbrugsmønster og batteriets faktiske "
            "ydelse og kan afvige væsentligt."
        ),
        "unknown_source": "ukendt kilde",
        "unknown_version": "ukendt",
        "reference_year": "Referenceår for priser og profiler: {year} ({source}).",
        "synthetic_warning": (
            "ADVARSEL: Referencedata er syntetiske pladsholdere — kør ingestion-scripts "
            "med rigtige data, før resultater vises eksternt."
        ),
        "dso": "Netselskab: {dso_name}, tarifversion {version}{verified_suffix}",
        "dso_suffix_unverified": " (satser ikke verificeret).",
        "dso_suffix_verified": ".",
        "tax_scenario": (
            "Afgiftsscenarie: {scenario} med årsindekseret elafgift; "
            "moms {vat_pct:.0f}% på hele købsprisen (satser ikke verificeret)."
        ),
        "contract": "Elaftale: spotpris + {markup_ore:.1f} øre/kWh leverandørtillæg.",
        "consumption": (
            "Forbrugsprofil: '{profile}' ({annual_kwh:.0f} kWh/år), "
            "standardiseret syntetisk profil."
        ),
        "pv": "Solceller: {kwp:.1f} kWp, orientering {orientation}, hældning {tilt}°.",
        "no_pv": "Ingen solceller medregnet.",
        "degradation": (
            "Batteridegradering: lineær {pct:.1f}%/år over {years} år; "
            "hvert år simuleres med reduceret kapacitet."
        ),
        "realism": (
            "Prisoptimeret styring antager kendte day-ahead-priser; gevinsten er skaleret med "
            "realismefaktor {factor:.2f} (interval viser begge)."
        ),
        "no_export": (
            "Batteriet eksporterer ikke til nettet (kun solcelleoverskud sælges) — det holder "
            "afgiftsbehandlingen simpel."
        ),
        "sell_side": (
            "Salg afregnes som spot minus indfødningsgebyr; ingen elafgift eller moms på salg for "
            "private (regler ikke verificeret). {note}"
        ),
        "npv": "Nutidsværdi (NPV) beregnet med {rate_pct:.1f}% diskonteringsrente.",
        "pv_package_horizon": (
            "Solceller alene og den samlede pakke (solceller + batteri): tilbagebetalingstid "
            "og nutidsværdi beregnes over samme horisont ({years} år) "
            "og diskonteringsrente som batteriet, uden separat levetid for solcelleanlægget."
        ),
    },
    "en": {
        "disclaimer": (
            "The calculation is indicative and based on historical prices and "
            "standard assumptions. It does not constitute financial, technical or "
            "tax advice. Actual savings depend on future electricity prices, taxes, "
            "tariffs, consumption patterns and the battery's actual performance and "
            "may differ significantly."
        ),
        "unknown_source": "unknown source",
        "unknown_version": "unknown",
        "reference_year": "Reference year for prices and profiles: {year} ({source}).",
        "synthetic_warning": (
            "WARNING: Reference data are synthetic placeholders — run the ingestion scripts "
            "with real data before showing results externally."
        ),
        "dso": "Grid company: {dso_name}, tariff version {version}{verified_suffix}",
        "dso_suffix_unverified": " (rates not verified).",
        "dso_suffix_verified": ".",
        "tax_scenario": (
            "Tax scenario: {scenario} with year-indexed electricity tax; "
            "VAT {vat_pct:.0f}% on the full purchase price (rates not verified)."
        ),
        "contract": "Electricity contract: spot price + {markup_ore:.1f} øre/kWh supplier markup.",
        "consumption": (
            "Consumption profile: '{profile}' ({annual_kwh:.0f} kWh/year), "
            "standardised synthetic profile."
        ),
        "pv": "Solar PV: {kwp:.1f} kWp, orientation {orientation}, tilt {tilt}°.",
        "no_pv": "No solar PV included.",
        "degradation": (
            "Battery degradation: linear {pct:.1f}%/year over {years} years; "
            "each year is simulated with reduced capacity."
        ),
        "realism": (
            "Price-optimised control assumes known day-ahead prices; the gain is scaled by "
            "a realism factor of {factor:.2f} (the interval shows both)."
        ),
        "no_export": (
            "The battery does not export to the grid (only solar surplus is sold) — this keeps "
            "the tax treatment simple."
        ),
        "sell_side": (
            "Sales are settled at spot minus the feed-in fee; no electricity tax or VAT on sales "
            "for private households (rules not verified). {note}"
        ),
        "npv": "Net present value (NPV) calculated at a {rate_pct:.1f}% discount rate.",
        "pv_package_horizon": (
            "Solar PV alone and the combined package (solar PV + battery): payback time "
            "and net present value are calculated over the same horizon ({years} years) "
            "and discount rate as the battery, without a separate lifetime for the PV system."
        ),
    },
}


def normalize_language(language: str | None) -> Language:
    """Map any input to a supported language, falling back to Danish."""
    return language if language in LANGUAGES else DEFAULT_LANGUAGE  # type: ignore[return-value]


def text(language: str | None, key: str, **values: object) -> str:
    """Render catalogue entry `key` in `language` (unknown language -> Danish)."""
    template = TEXTS[normalize_language(language)][key]
    return template.format(**values) if values else template
