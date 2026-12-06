"""Text catalogue (i18n): every Danish key has an English twin with the same
placeholders, and the default (Danish) output is byte-identical to the
pre-catalogue hard-coded strings."""

from __future__ import annotations

import json
import string
from pathlib import Path

import pytest

from besscalc.data import load_taxes
from besscalc.economics import build_assumptions, sizing_hints
from besscalc.models import (
    DISCLAIMER,
    SimulationRequest,
)
from besscalc.sensitivity import case_definitions, sensitivity_assumptions
from besscalc.simulate import simulate_lifetime
from besscalc.texts import (
    LANGUAGES,
    TEXTS,
    format_decimal,
    format_number,
    normalize_language,
    text,
)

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


# Danish texts frozen from the engine as it was just before the catalogue took
# over the degradation, consumption, sizing-hint, DSO-approximation, escalation
# and sensitivity strings (generated once from that code; never regenerate it
# from the current engine, or the test becomes a tautology). Merging
# real-data-readiness then applied that branch's intended Danish changes to
# it: the ADVARSEL line became its consolidated data-quality line (computed
# with the branch's own pre-catalogue provenance.py) and the per-line
# "(satser ikke verificeret)" suffixes on DSO/tax lines were dropped.
LEGACY = json.loads(
    (Path(__file__).parent / "legacy_danish_texts.json").read_text(encoding="utf-8")
)


@pytest.fixture(scope="module", params=sorted(LEGACY))
def legacy_case(request):
    case = LEGACY[request.param]
    req = SimulationRequest.model_validate(case["request"])
    return case, req, simulate_lifetime(req)


def test_default_danish_texts_byte_identical(legacy_case):
    case, req, raw = legacy_case
    assert build_assumptions(req, raw) == case["assumptions"]
    assert build_assumptions(req, raw, "da") == case["assumptions"]
    assert sizing_hints(req, raw) == case["sizing_hints"]
    assert sensitivity_assumptions(req) == case["sensitivity_assumptions"]
    assert {c.key: c.label_da for c in case_definitions(req)} == case["case_labels"]


DANISH_ONLY_WORDS = (
    "Referenceår",
    "Netselskab",
    "Elaftale",
    "ikke verificeret",
    "skattepligtigt",
    "cyklusser",
    "husholdning",
    "elbil",
    "varmepumpe",
    "Prisfremskrivning",
    "Batteriets effekt",
    "Følsomhedsanalyse",
    "Spotpriser",
    "elafgift",
)


def test_english_texts(legacy_case):
    _, req, raw = legacy_case
    da = build_assumptions(req, raw)
    en = build_assumptions(req, raw, "en")
    assert len(en) == len(da)
    assert all(e != d for e, d in zip(en, da))
    joined = " ".join(
        en
        + sizing_hints(req, raw, "en")
        + sensitivity_assumptions(req, "en")
        + [c.label("en") for c in case_definitions(req)]
    )
    for token in ("Reference year", "tariff version", "realism factor", "degradation"):
        assert token in joined
    for word in DANISH_ONLY_WORDS:
        assert word not in joined, word
    assert len(sizing_hints(req, raw, "en")) == len(sizing_hints(req, raw))


def test_english_number_format():
    assert format_number("da", 12345.67, 1) == "12.345,7"
    assert format_number("en", 12345.67, 1) == "12,345.7"
    assert format_decimal("da", 0.18) == "0,18"
    assert format_decimal("en", 0.18) == "0.18"
