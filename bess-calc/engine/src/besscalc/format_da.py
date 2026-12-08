"""Danish number formatting and display labels for end-user text.

Homeowner-facing strings use decimal comma and thousands dot (``12.500``,
``5,2``), a space before ``%`` (``4,0 %``) and readable Danish names instead
of internal codes (``E_W`` -> ``øst/vest``). Terms follow
docs/terminology-da.md on the danish-copy-review branch.
"""

from __future__ import annotations

ORIENTATION_DA = {
    "S": "syd",
    "SE_SW": "sydøst/sydvest",
    "E_W": "øst/vest",
}

CONSUMPTION_PROFILE_DA = {
    "base": "almindelig husstand",
    "base_ev": "husstand med elbil",
    "base_hp": "husstand med varmepumpe",
    "base_ev_hp": "husstand med elbil og varmepumpe",
}

TAX_SCENARIO_DA = {
    "low_2026_27": "nedsat elafgift 2026–27, derefter fuld sats",
    "normalized_post_2027": "fuld elafgift alle år",
}


def fmt_number(value: float, decimals: int = 0) -> str:
    """``12500`` -> ``12.500``; ``5.25, 1`` -> ``5,2`` (Python rounding)."""
    text = f"{value:,.{decimals}f}"  # e.g. "12,500.5"
    return text.replace(",", "\x00").replace(".", ",").replace("\x00", ".")


def fmt_percent(percent: float, decimals: int = 0) -> str:
    """``4.0, 1`` -> ``4,0 %`` (input already in percent)."""
    return f"{fmt_number(percent, decimals)} %"


def label_da(mapping: dict[str, str], code: str) -> str:
    """Danish label for an internal code; falls back to the code itself."""
    return mapping.get(code, code)


def spot_source_da(meta: dict) -> str:
    """Spot-price source for the assumption list, without the parenthesised
    dataset names (e.g. "(Elspotprices + DayAheadPrices)") that meta.json
    keeps for operators."""
    source = str(meta.get("spot_source", "ukendt kilde"))
    return source.split(" (", 1)[0].strip() or "ukendt kilde"


def consumption_profile_note_da(meta: dict, profile: str) -> str:
    """How the consumption profile was made, per reference-data status: real
    DataHub household aggregates (the EV-charging block stays modelled) or
    the synthetic standard profiles."""
    if meta.get("consumption_synthetic", meta.get("synthetic", True)):
        return "standardiseret syntetisk profil."
    note = (
        "forbrugsmønster fra DataHub for danske parcel- og rækkehuse "
        f"({meta.get('reference_year', 'referenceåret')})"
    )
    if "ev" in profile.split("_"):
        note += "; elbilsopladningen er et modelleret tillæg"
    return note + "."
