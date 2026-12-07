"""API contract for the optional grid-services scenario (grid_services.py)."""

import copy
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from api.main import app  # noqa: E402

client = TestClient(app)

BODY = {
    "tenant_id": "demo",
    "request": {
        "battery": {
            "name": "Standard 10 kWh",
            "capacity_kwh": 10,
            "power_kw": 5,
            "roundtrip_efficiency": 0.92,
            "depth_of_discharge": 0.9,
            "lifetime_years": 2,
            "price_dkk_installed": 52000,
        },
        "pv": {"kwp": 6, "orientation": "S"},
        "consumption": {"annual_kwh": 5500, "profile": "base_ev"},
        "site": {"price_area": "DK1", "dso": "n1"},
        "scenario": {"tax_scenario": "low_2026_27"},
    },
}


def _body(**request_extra) -> dict:
    body = copy.deepcopy(BODY)
    body["request"].update(request_extra)
    return body


def test_catalog_omits_flag_by_default():
    assert "grid_services_offered" not in client.get("/api/v1/tenants/demo/catalog").json()


def test_catalog_exposes_flag_when_offered(tmp_path, monkeypatch):
    from api import tenant_config

    text = (tenant_config.TENANTS_DIR / "demo.yaml").read_text(encoding="utf-8")
    (tmp_path / "demo.yaml").write_text("grid_services_offered: true\n" + text, encoding="utf-8")
    monkeypatch.setenv("BESSCALC_TENANTS_DIR", str(tmp_path))
    tenant_config.load_tenant_config.cache_clear()
    assert client.get("/api/v1/tenants/demo/catalog").json()["grid_services_offered"] is True


def test_simulate_with_block_english_and_sensitivity():
    block = {"enabled": True, "product": "fcr_d_up"}
    body = _body(grid_services=block)
    body["request"]["battery"]["lifetime_years"] = 2
    body["language"] = "en"
    body["include_sensitivity"] = True
    resp = client.post("/api/v1/simulate", json=body)
    assert resp.status_code == 200
    data = resp.json()
    gs = data["grid_services"]
    assert gs["label"].startswith("Grid services") and gs["product_label"].startswith("FCR-D up")
    assert any("SCENARIO" in a for a in gs["assumptions"])
    assert data["assumptions"][-len(gs["assumptions"]):] == gs["assumptions"]
    assert data["sensitivity"] is not None


def test_simulate_without_block_has_no_grid_services_keys():
    body = client.post("/api/v1/simulate", json=_body()).json()
    assert "grid_services" not in body
    assert "grid_services" not in body["input_echo"]


def test_simulate_with_block():
    resp = client.post(
        "/api/v1/simulate",
        json=_body(
            grid_services={
                "enabled": True,
                "product": "fcr_d_up",
                "share": 0.5,
                "aggregator_share": 0.6,
            }
        ),
    )
    assert resp.status_code == 200
    body = resp.json()
    gs = body["grid_services"]
    assert gs["reserved_power_kw"] == pytest.approx(2.5)
    assert gs["household_power_kw"] == pytest.approx(2.5)
    assert gs["revenue_year1_dkk_low"] < gs["revenue_year1_dkk_high"]
    assert set(gs["strategies"]) == {"self_consumption", "price_optimized"}
    assert body["input_echo"]["grid_services"]["product"] == "fcr_d_up"


@pytest.mark.parametrize(
    "block", [{"share": 0.95}, {"product": "afrr"}, {"soc_band_low": 0.2}]
)
def test_simulate_invalid_block_422(block):
    resp = client.post("/api/v1/simulate", json=_body(grid_services=block))
    assert resp.status_code == 422
