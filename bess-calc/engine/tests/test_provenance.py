"""Config provenance schema, consolidated data-quality assumption line and
tools/check_config.py."""

from __future__ import annotations

import copy
import importlib.util
from datetime import date
from pathlib import Path

import pytest
import yaml

from besscalc.data import load_config_raw, load_tariffs, load_taxes, strip_provenance
from besscalc.economics import run_simulation
from besscalc.provenance import (
    CONFIG_FILES,
    all_config_values,
    config_status,
    data_quality_note,
    iter_config_values,
    values_used,
)

TOOLS = Path(__file__).resolve().parents[2] / "tools"
YEARS = range(2026, 2041)


def _load_check_config():
    spec = importlib.util.spec_from_file_location("check_config", TOOLS / "check_config.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _set_all(raw, **fields):
    """Recursively set provenance fields on every mapping that has `verified`."""
    if isinstance(raw, dict):
        if "verified" in raw:
            raw.update(fields)
        for v in raw.values():
            _set_all(v, **fields)
    elif isinstance(raw, list):
        for v in raw:
            _set_all(v, **fields)
    return raw


def _verified_configs() -> dict[str, dict]:
    return {
        name: _set_all(
            copy.deepcopy(load_config_raw(name)), verified=True, valid_from=None, valid_to=None
        )
        for name in CONFIG_FILES
    }


# --------------------------------------------------------------------------
# Schema
# --------------------------------------------------------------------------


def test_every_value_has_full_provenance():
    values = all_config_values()
    assert len(values) == 28  # 2x2 Energinet + 3x6 DSO bands + VAT + 4 elafgift + feed-in
    for v in values:
        assert v.source and "http" in v.source, v.path
        assert v.verified is False, v.path  # nothing could be fetched/checked offline
    # The keys are present literally (or via YAML merge) on every value.
    raw = load_config_raw("tariffs.yaml")
    for dso in raw["dsos"].values():
        for band in dso["bands"]:
            assert {"source", "valid_from", "valid_to", "verified"} <= set(band)


def test_loader_view_is_plain_numbers():
    tariffs, taxes = load_tariffs(), load_taxes()
    assert isinstance(tariffs["energinet"]["system_tariff_dkk_kwh"][2026], float)
    assert set(tariffs["dsos"]["radius"]["bands"][0]) == {"season", "name", "hours", "rate_dkk_kwh"}
    assert taxes["vat_rate"] == 0.25
    assert taxes["elafgift_dkk_kwh"]["low_2026_27"][2027] == pytest.approx(0.008)
    assert "_provenance" not in tariffs and "_elafgift_sources" not in taxes


def test_strip_provenance_accepts_legacy_and_annotated():
    legacy = {"meta": {"verified": False}, "a": 0.1, "bands": [{"rate_dkk_kwh": 0.2}]}
    annotated = {
        "meta": {"verified": False},
        "_anchors": {"x": 1},
        "a": {"value": 0.1, "source": "doc", "valid_from": "2026-01-01", "verified": True},
        "bands": [{"rate_dkk_kwh": 0.2, "source": "doc", "valid_to": None, "verified": False}],
    }
    assert strip_provenance(legacy) == legacy
    assert strip_provenance(annotated) == legacy


def test_legacy_values_reported_without_provenance():
    values = list(iter_config_values({"vat_rate": 0.25}, "taxes.yaml"))
    assert len(values) == 1 and not values[0].has_provenance and not values[0].verified


def test_inherited_provenance_nearest_wins():
    raw = {
        "x": {
            "source": "sheet A",
            "verified": True,
            "items": [
                {"season": "w", "name": "low", "rate_dkk_kwh": 0.1},
                {"season": "w", "name": "hi", "rate_dkk_kwh": 0.2, "verified": False},
            ],
        }
    }
    vals = {v.path: v for v in iter_config_values(raw, "t.yaml")}
    assert vals["x.items[w/low]"].verified and vals["x.items[w/low]"].source == "sheet A"
    assert not vals["x.items[w/hi]"].verified


def test_values_used_picks_elafgift_per_year():
    used = values_used("radius", "low_2026_27", [2026, 2027, 2030])
    paths = {y: {v.path for v in vs} for y, vs in used.items()}
    assert "elafgift_dkk_kwh.low_2026_27.2026" in paths[2026]
    assert "elafgift_dkk_kwh.low_2026_27.2027" in paths[2027]
    assert "elafgift_dkk_kwh.low_2026_27.default" in paths[2030]
    # Energinet tariffs are year-indexed too: the 2026 entries, then "default".
    assert "energinet.system_tariff_dkk_kwh.2026" in paths[2026]
    assert "energinet.system_tariff_dkk_kwh.default" not in paths[2026]
    assert "energinet.transmission_tariff_dkk_kwh.default" in paths[2027]
    assert not any("dsos.n1" in p for p in paths[2026])
    assert len(paths[2026]) == 2 + 6 + 2 + 1


# --------------------------------------------------------------------------
# Consolidated assumption line
# --------------------------------------------------------------------------


def test_note_synthetic_is_single_advarsel_line():
    note = data_quality_note("n1", "low_2026_27", YEARS, meta={"synthetic": True})
    assert note.startswith("ADVARSEL")
    assert "syntetiske" in note and "ikke verificeret" in note
    assert "2027–2040" in note  # tariffs valid for 2026 only, extrapolated


def test_note_real_but_unverified_is_warning_not_advarsel():
    note = data_quality_note("n1", "low_2026_27", YEARS, meta={"synthetic": False})
    assert not note.startswith("ADVARSEL")
    assert "ikke verificeret" in note



def test_note_english():
    """Same consolidated line through the texts catalogue in English; the
    widget keys its banner/callout off WARNING / "not verified"."""
    synthetic = data_quality_note(
        "n1", "low_2026_27", YEARS, meta={"synthetic": True}, language="en"
    )
    assert synthetic.startswith("WARNING about the data basis")
    assert "synthetic placeholders" in synthetic and "not verified" in synthetic
    assert "2027–2040" in synthetic
    real = data_quality_note("n1", "low_2026_27", YEARS, meta={"synthetic": False}, language="en")
    assert real.startswith("Data basis:") and "not verified" in real
    da = data_quality_note("n1", "low_2026_27", YEARS, meta={"synthetic": True})
    assert [c for c in synthetic if c.isdigit()] == [c for c in da if c.isdigit()]

def test_note_only_validity():
    values = all_config_values(
        {
            name: _set_all(copy.deepcopy(load_config_raw(name)), verified=True)
            for name in CONFIG_FILES
        }
    )
    note = data_quality_note("n1", "low_2026_27", YEARS, meta={"synthetic": False}, values=values)
    assert note.startswith("Bemærk") and "fremskrevet uændret" in note
    assert "ikke verificeret" not in note
    # Simulating only the validity year: nothing to say.
    assert (
        data_quality_note("n1", "low_2026_27", [2026], meta={"synthetic": False}, values=values)
        is None
    )


def test_note_none_when_clean():
    values = all_config_values(_verified_configs())
    assert (
        data_quality_note(
            "cerius", "normalized_post_2027", YEARS, meta={"synthetic": False}, values=values
        )
        is None
    )


def test_assumptions_contain_one_consolidated_line(request_pv):
    result = run_simulation(request_pv)
    hits = [a for a in result.assumptions if "datagrundlag" in a.lower()]
    assert len(hits) == 1
    # No other line repeats the synthetic/unverified warning.
    others = [a for a in result.assumptions if a not in hits]
    assert not any(a.startswith("ADVARSEL") for a in others)
    assert not any("satser ikke verificeret" in a for a in others)


def test_config_status_counts():
    st = config_status(as_of=date(2027, 1, 1))
    assert st["total"] == 28 and st["verified"] == 0 and st["unverified"] == 28
    # 2026-only values: 2 Energinet 2026 + 18 bands + elafgift 2026 + feed-in.
    assert st["expired"] == 22
    assert st["valid_through"] == "2026-12-31"


# --------------------------------------------------------------------------
# tools/check_config.py
# --------------------------------------------------------------------------


def test_check_config_strict_fails_on_current_config(capsys):
    cc = _load_check_config()
    assert cc.run(["--strict", "--as-of", "2026-06-01"]) == 1
    out = capsys.readouterr().out
    assert "dsos.radius.bands[winter/peak]" in out and "unverified" in out
    assert "SYNTHETIC" in out
    # Non-strict mode reports but succeeds.
    assert cc.run(["--as-of", "2026-06-01"]) == 0


def _write_configs(tmp_path: Path, configs: dict[str, dict]) -> Path:
    for name, raw in configs.items():
        (tmp_path / name).write_text(yaml.safe_dump(raw, allow_unicode=True), encoding="utf-8")
    return tmp_path


def test_check_config_strict_passes_when_all_verified(tmp_path, capsys):
    cc = _load_check_config()
    cfg_dir = _write_configs(tmp_path, _verified_configs())
    assert cc.run(["--strict", "--config-only", "--config-dir", str(cfg_dir)]) == 0
    assert "OK" in capsys.readouterr().out


def test_check_config_flags_expired(tmp_path, capsys):
    cc = _load_check_config()
    configs = _verified_configs()
    configs["taxes.yaml"]["feed_in_fees_dkk_kwh"]["valid_to"] = "2026-12-31"
    cfg_dir = _write_configs(tmp_path, configs)
    args = ["--strict", "--config-only", "--config-dir", str(cfg_dir)]
    assert cc.run(args + ["--as-of", "2026-12-31"]) == 0
    assert cc.run(args + ["--as-of", "2027-01-01"]) == 1
    assert "expired 2026-12-31" in capsys.readouterr().out


def test_check_config_real_data_dir(tmp_path, capsys):
    cc = _load_check_config()
    (tmp_path / "cfg").mkdir()
    cfg_dir = _write_configs(tmp_path / "cfg", _verified_configs())
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "meta.json").write_text('{"synthetic": false, "reference_year": 2025}')
    assert cc.run(["--strict", "--config-dir", str(cfg_dir), "--data-dir", str(data_dir)]) == 0
    (data_dir / "meta.json").write_text('{"synthetic": true}')
    assert cc.run(["--strict", "--config-dir", str(cfg_dir), "--data-dir", str(data_dir)]) == 1
