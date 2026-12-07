"""API contract for the optional flex-alternatives analysis: request flag,
tenant catalog flag, and unchanged responses when neither is set."""

import copy
import sys
from pathlib import Path

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import api.main as main  # noqa: E402
from api import tenant_config  # noqa: E402

client = TestClient(main.app)

VALID_BODY = {
    "tenant_id": "demo",
    "request": {
        "battery": {
            "name": "Standard 10 kWh",
            "capacity_kwh": 10,
            "power_kw": 5,
            "roundtrip_efficiency": 0.92,
            "depth_of_discharge": 0.9,
            "price_dkk_installed": 52000,
        },
        "pv": {"kwp": 6, "orientation": "S"},
        "consumption": {"annual_kwh": 5500, "profile": "base_ev"},
        "site": {"price_area": "DK1", "dso": "n1"},
        "scenario": {"tax_scenario": "low_2026_27"},
    },
}


def test_simulate_without_flag_has_no_flex_keys():
    body = client.post("/api/v1/simulate", json=VALID_BODY).json()
    assert "flex_alternatives" not in body
    assert "include_flex_alternatives" not in body["input_echo"]


def test_simulate_with_flag_returns_comparison():
    req = copy.deepcopy(VALID_BODY)
    req["request"]["include_flex_alternatives"] = True
    resp = client.post("/api/v1/simulate", json=req)
    assert resp.status_code == 200
    flex = resp.json()["flex_alternatives"]
    assert flex["applicable"] is True  # VALID_BODY uses the base_ev profile
    assert flex["ev_smart_charging"]["applicable"] is True
    assert flex["heat_pump_smart_control"]["applicable"] is False
    assert flex["battery_after_flex"]["cost_dkk"] == 52000
    assert flex["summary_da"]
    assert resp.json()["input_echo"]["include_flex_alternatives"] is True


def test_catalog_flag_hidden_by_default():
    assert "flex_alternatives" not in client.get("/api/v1/tenants/demo/catalog").json()


def test_catalog_flag_when_tenant_enables_it(tmp_path, monkeypatch):
    raw = (tenant_config.tenants_dir() / "demo.yaml").read_text(encoding="utf-8")
    (tmp_path / "flexdemo.yaml").write_text(raw + "\nflex_alternatives: true\n", encoding="utf-8")
    monkeypatch.setenv("BESSCALC_TENANTS_DIR", str(tmp_path))
    tenant_config.load_tenant_config.cache_clear()
    try:
        body = client.get("/api/v1/tenants/flexdemo/catalog").json()
        assert body["flex_alternatives"] is True
    finally:
        tenant_config.load_tenant_config.cache_clear()


def test_simulate_with_flag_english():
    req = copy.deepcopy(VALID_BODY)
    req["request"]["include_flex_alternatives"] = True
    req["language"] = "en"
    flex = client.post("/api/v1/simulate", json=req).json()["flex_alternatives"]
    assert flex["summary"].startswith("Price-smart control")
    assert flex["summary_da"].startswith("Prisstyring af")
