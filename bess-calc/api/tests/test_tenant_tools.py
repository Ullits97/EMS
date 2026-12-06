"""Tests for the onboarding tools (tools/new_tenant.py, tools/validate_tenants.py).

Every test writes into tmp_path via --tenants-dir; the real api/tenants/
directory is only ever read (and its listing asserted unchanged).
"""

import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import new_tenant  # noqa: E402
import validate_tenants  # noqa: E402
from tenant_schema import (  # noqa: E402
    DEFAULT_TENANTS_DIR,
    contrast_ratio,
    validate_tenant_data,
    validate_tenant_file,
)

BATTERY_CSV = (
    "name,capacity_kwh,power_kw,price_dkk_installed\n"
    "Kompakt 5 kWh,5,3,32000\n"
    "Standard 10 kWh,10,5,52000\n"
)


@pytest.fixture
def batteries_csv(tmp_path):
    p = tmp_path / "batteries.csv"
    p.write_text(BATTERY_CSV, encoding="utf-8")
    return p


@pytest.fixture
def tenants_dir(tmp_path):
    d = tmp_path / "tenants"
    d.mkdir()
    return d


@pytest.fixture(autouse=True)
def real_tenants_untouched():
    before = sorted((p.name, p.stat().st_mtime_ns) for p in DEFAULT_TENANTS_DIR.iterdir())
    yield
    after = sorted((p.name, p.stat().st_mtime_ns) for p in DEFAULT_TENANTS_DIR.iterdir())
    assert before == after


def _args(tenants_dir, batteries_csv, **overrides):
    opts = {
        "--id": "solfix",
        "--name": "Solfix ApS",
        "--primary-color": "#0b5394",
        "--logo-url": "https://solfix.example/logo.svg",
        "--batteries": str(batteries_csv),
        "--tenants-dir": str(tenants_dir),
    }
    opts.update(overrides)
    argv = ["--no-input"]
    for k, v in opts.items():
        if v is not None:
            argv += [k, v]
    return argv


def _valid_raw():
    return {
        "branding": {"name": "X", "logo_url": "https://x.example/l.png", "primary_color": "#0b5394"},
        "products": [
            {
                "name": "B10",
                "capacity_kwh": 10,
                "power_kw": 5,
                "roundtrip_efficiency": 0.92,
                "depth_of_discharge": 0.9,
                "price_dkk_installed": 52000,
            }
        ],
    }


# --- new_tenant --------------------------------------------------------------


def test_creates_valid_tenant(tenants_dir, batteries_csv):
    rc = new_tenant.main(_args(tenants_dir, batteries_csv, **{"--notify-email": "leads@solfix.example"}))
    assert rc == 0
    path = tenants_dir / "solfix.yaml"
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert raw["branding"]["primary_color"] == "#0b5394"
    assert [p["name"] for p in raw["products"]] == ["Kompakt 5 kWh", "Standard 10 kWh"]
    assert raw["products"][0]["roundtrip_efficiency"] == 0.92  # default filled in
    assert "api_key" not in raw["leads"]  # never a plain-text key on disk
    assert len(raw["leads"]["api_key_sha256"]) == 64
    assert validate_tenant_file(path) == []


def test_generated_leads_key_works_against_api(tenants_dir, batteries_csv, monkeypatch, capsys):
    from fastapi.testclient import TestClient

    import api.main as api_main
    from api import tenant_config

    rc = new_tenant.main(_args(tenants_dir, batteries_csv, **{"--notify-email": "leads@solfix.example"}))
    assert rc == 0
    key = capsys.readouterr().out.split("SHA-256: ")[1].split()[0]
    assert key not in (tenants_dir / "solfix.yaml").read_text(encoding="utf-8")
    monkeypatch.setenv("BESSCALC_TENANTS_DIR", str(tenants_dir))
    monkeypatch.setenv("BESSCALC_LEADS_DB", str(tenants_dir.parent / "leads.db"))
    tenant_config.load_tenant_config.cache_clear()
    try:
        client = TestClient(api_main.app)
        assert client.get("/api/v1/tenants/solfix/leads", headers={"X-Leads-Key": key}).status_code == 200
        assert client.get("/api/v1/tenants/solfix/leads", headers={"X-Leads-Key": "x" * 20}).status_code == 403
    finally:
        tenant_config.load_tenant_config.cache_clear()


def test_leads_key_env_option(tenants_dir, batteries_csv):
    rc = new_tenant.main(
        _args(
            tenants_dir,
            batteries_csv,
            **{"--notify-email": "leads@solfix.example", "--leads-api-key-env": "BESSCALC_LEADS_KEY_SOLFIX"},
        )
    )
    assert rc == 0
    raw = yaml.safe_load((tenants_dir / "solfix.yaml").read_text(encoding="utf-8"))
    assert raw["leads"] == {"notify_email": "leads@solfix.example", "api_key_env": "BESSCALC_LEADS_KEY_SOLFIX"}


def test_generated_tenant_is_served_by_api(tenants_dir, batteries_csv, monkeypatch):
    from fastapi.testclient import TestClient

    import api.main as api_main
    from api import tenant_config

    assert new_tenant.main(_args(tenants_dir, batteries_csv)) == 0
    monkeypatch.setenv("BESSCALC_TENANTS_DIR", str(tenants_dir))
    tenant_config.load_tenant_config.cache_clear()
    try:
        resp = TestClient(api_main.app).get("/api/v1/tenants/solfix/catalog")
        assert resp.status_code == 200
        body = resp.json()
        assert body["branding"]["name"] == "Solfix ApS"
        assert len(body["products"]) == 2
        assert body["leads_enabled"] is False
    finally:
        tenant_config.load_tenant_config.cache_clear()


def test_refuses_to_overwrite(tenants_dir, batteries_csv):
    existing = tenants_dir / "solfix.yaml"
    existing.write_text("original\n", encoding="utf-8")
    assert new_tenant.main(_args(tenants_dir, batteries_csv)) == new_tenant.EXIT_EXISTS
    assert existing.read_text(encoding="utf-8") == "original\n"


def test_refuses_case_insensitive_clash(tenants_dir, batteries_csv):
    (tenants_dir / "Solfix.yaml").write_text("x\n", encoding="utf-8")
    assert new_tenant.main(_args(tenants_dir, batteries_csv)) == new_tenant.EXIT_EXISTS
    assert not (tenants_dir / "solfix.yaml").exists()


@pytest.mark.parametrize("bad_id", ["Solfix", "sol fix", "sol_fix", "-solfix", "søl", "../x", "a" * 65, "api"])
def test_rejects_unsafe_ids(tenants_dir, batteries_csv, bad_id):
    argv = _args(tenants_dir, batteries_csv, **{"--id": None}) + [f"--id={bad_id}"]
    assert new_tenant.main(argv) == 1
    assert list(tenants_dir.iterdir()) == []


@pytest.mark.parametrize("color", ["green", "#12345", "1d7a5f", "#ggg000"])
def test_rejects_bad_hex(tenants_dir, batteries_csv, color):
    assert new_tenant.main(_args(tenants_dir, batteries_csv, **{"--primary-color": color})) == 1
    assert list(tenants_dir.iterdir()) == []


def test_low_contrast_warns_but_writes(tenants_dir, batteries_csv, capsys):
    assert new_tenant.main(_args(tenants_dir, batteries_csv, **{"--primary-color": "#FFCC00"})) == 0
    assert "WCAG AA" in capsys.readouterr().err
    raw = yaml.safe_load((tenants_dir / "solfix.yaml").read_text(encoding="utf-8"))
    assert raw["branding"]["primary_color"] == "#ffcc00"


def test_strict_turns_warnings_into_errors(tenants_dir, batteries_csv):
    argv = _args(tenants_dir, batteries_csv, **{"--primary-color": "#ffcc00"}) + ["--strict"]
    assert new_tenant.main(argv) == 1
    assert list(tenants_dir.iterdir()) == []


def test_dry_run_writes_nothing(tenants_dir, batteries_csv, capsys):
    assert new_tenant.main(_args(tenants_dir, batteries_csv) + ["--dry-run"]) == 0
    assert list(tenants_dir.iterdir()) == []
    assert "Solfix ApS" in capsys.readouterr().out


def test_missing_flags_without_tty_is_usage_error(tenants_dir, batteries_csv):
    assert new_tenant.main(_args(tenants_dir, batteries_csv, **{"--name": None})) == 2


@pytest.mark.parametrize(
    "row",
    [
        "Wh-typo,5000,3,32000",  # capacity in Wh
        "Billig,10,5,520",  # price missing zeros
        "Hurtig,10,500,52000",  # power absurd
    ],
)
def test_implausible_batteries_rejected(tenants_dir, tmp_path, row):
    csv_path = tmp_path / "bad.csv"
    csv_path.write_text("name,capacity_kwh,power_kw,price_dkk_installed\n" + row + "\n", encoding="utf-8")
    assert new_tenant.main(_args(tenants_dir, csv_path)) == 1
    assert list(tenants_dir.iterdir()) == []


def test_cycle_life_out_of_range_rejected(tenants_dir, tmp_path):
    csv_path = tmp_path / "b.csv"
    csv_path.write_text(
        "name,capacity_kwh,power_kw,price_dkk_installed,cycle_life\nB,10,5,52000,60\n", encoding="utf-8"
    )
    assert new_tenant.main(_args(tenants_dir, csv_path)) == 1


def test_danish_excel_csv(tenants_dir, tmp_path):
    csv_path = tmp_path / "dk.csv"
    csv_path.write_text(
        "﻿Name;Capacity_kWh;Power_kW;Price_DKK_installed;roundtrip_efficiency\n"
        "Stor 15 kWh;15,0;7,5;72.000;0,91\n",
        encoding="utf-8",
    )
    assert new_tenant.main(_args(tenants_dir, csv_path)) == 0
    product = yaml.safe_load((tenants_dir / "solfix.yaml").read_text(encoding="utf-8"))["products"][0]
    assert product["capacity_kwh"] == 15.0
    assert product["power_kw"] == 7.5
    assert product["price_dkk_installed"] == 72000
    assert product["roundtrip_efficiency"] == 0.91


def test_csv_missing_column_is_usage_error(tenants_dir, tmp_path):
    csv_path = tmp_path / "b.csv"
    csv_path.write_text("name,capacity_kwh\nB,10\n", encoding="utf-8")
    assert new_tenant.main(_args(tenants_dir, csv_path)) == 2


def test_duplicate_battery_names_rejected(tenants_dir, tmp_path):
    csv_path = tmp_path / "b.csv"
    csv_path.write_text(
        "name,capacity_kwh,power_kw,price_dkk_installed\nB,10,5,52000\nb ,12,6,60000\n", encoding="utf-8"
    )
    assert new_tenant.main(_args(tenants_dir, csv_path)) == 1


def test_interactive_mode(tenants_dir):
    answers = iter(
        [
            "Bad Id",  # rejected, re-prompted
            "nordlys",
            "Nordlys El",
            "notacolor",  # rejected
            "#1d7a5f",
            "https://nordlys.example/logo.png",
            "",  # contact email
            "",  # contact phone
            "",  # notify email
            "Nordlys 10",
            "10",
            "5",
            "55000",
            "", "", "", "", "",  # accept battery defaults
            "",  # finish
        ]
    )
    rc = new_tenant.main(
        ["--interactive", "--tenants-dir", str(tenants_dir)], input_fn=lambda _p: next(answers)
    )
    assert rc == 0
    raw = yaml.safe_load((tenants_dir / "nordlys.yaml").read_text(encoding="utf-8"))
    assert raw["products"][0]["price_dkk_installed"] == 55000
    assert raw["products"][0]["cycle_life"] == 6000
    assert "leads" not in raw


def test_contrast_ratio_known_values():
    assert contrast_ratio("#000000", "#ffffff") == pytest.approx(21.0)
    assert contrast_ratio("#ffffff", "#fff") == pytest.approx(1.0)
    assert contrast_ratio("#1d7a5f", "#ffffff") > 4.5  # demo colour passes AA


# --- validate_tenants --------------------------------------------------------


def test_real_tenants_have_no_errors():
    assert validate_tenants.main(["-q"]) == 0


def test_validator_exit_codes(tenants_dir, capsys):
    (tenants_dir / "good.yaml").write_text(yaml.safe_dump(_valid_raw()), encoding="utf-8")
    assert validate_tenants.main(["--tenants-dir", str(tenants_dir)]) == 0

    bad = _valid_raw()
    del bad["products"][0]["power_kw"]
    (tenants_dir / "bad.yaml").write_text(yaml.safe_dump(bad), encoding="utf-8")
    assert validate_tenants.main(["--tenants-dir", str(tenants_dir)]) == 1
    assert "power_kw" in capsys.readouterr().out


def test_validator_invalid_yaml(tenants_dir):
    (tenants_dir / "broken.yaml").write_text("branding: [unclosed\n", encoding="utf-8")
    assert validate_tenants.main(["--tenants-dir", str(tenants_dir)]) == 1


def test_validator_empty_dir_is_usage_error(tenants_dir):
    assert validate_tenants.main(["--tenants-dir", str(tenants_dir)]) == 2


def test_validator_strict(tenants_dir):
    raw = _valid_raw()
    raw["branding"]["primary_colour"] = "#000000"  # typo -> unknown-key warning
    (tenants_dir / "t.yaml").write_text(yaml.safe_dump(raw), encoding="utf-8")
    assert validate_tenants.main(["--tenants-dir", str(tenants_dir)]) == 0
    assert validate_tenants.main(["--tenants-dir", str(tenants_dir), "--strict"]) == 1


def test_validator_shared_leads_key(tenants_dir):
    for tid in ("a", "b"):
        raw = _valid_raw()
        raw["leads"] = {"notify_email": f"{tid}@x.example", "api_key": "same-key-0123456789abcdef"}
        (tenants_dir / f"{tid}.yaml").write_text(yaml.safe_dump(raw), encoding="utf-8")
    assert validate_tenants.main(["--tenants-dir", str(tenants_dir)]) == 1


def test_validator_flags_yml_extension(tenants_dir):
    (tenants_dir / "good.yaml").write_text(yaml.safe_dump(_valid_raw()), encoding="utf-8")
    (tenants_dir / "other.yml").write_text(yaml.safe_dump(_valid_raw()), encoding="utf-8")
    assert validate_tenants.main(["--tenants-dir", str(tenants_dir)]) == 1


@pytest.mark.parametrize(
    "mutate, where",
    [
        (lambda r: r["branding"].update(primary_color="red"), "branding.primary_color"),
        (lambda r: r["branding"].update(logo_url="javascript:alert(1)"), "branding.logo_url"),
        (lambda r: r["branding"].update(contact_email="nope"), "branding.contact_email"),
        (lambda r: r.update(products=[]), "products"),
        (lambda r: r["products"][0].update(roundtrip_efficiency=1.5), "products[0].roundtrip_efficiency"),
        (lambda r: r.update(leads={"notify_email": "x"}), "leads.notify_email"),
    ],
)
def test_validate_data_errors(mutate, where):
    raw = _valid_raw()
    mutate(raw)
    errors = [i for i in validate_tenant_data("t", raw) if i.severity == "error"]
    assert any(i.where == where for i in errors), errors


def test_existing_ids_judged_by_api_rules():
    # Existing files only need what the API accepts; new ids are stricter.
    assert not [i for i in validate_tenant_data("Old_Tenant", _valid_raw()) if i.severity == "error"]
    assert [i for i in validate_tenant_data("Old_Tenant", _valid_raw(), new=True) if i.severity == "error"]
