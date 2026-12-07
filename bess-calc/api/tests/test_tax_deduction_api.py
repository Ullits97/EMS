"""API gating of the optional tax-deduction feature (tenant flag)."""

import copy
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import api.main as main  # noqa: E402

client = TestClient(main.app)

REQUEST = {
    "battery": {
        "name": "Standard 10 kWh",
        "capacity_kwh": 10,
        "power_kw": 5,
        "roundtrip_efficiency": 0.92,
        "depth_of_discharge": 0.9,
        "price_dkk_installed": 52000,
    },
    "pv": {"kwp": 6, "orientation": "S", "price_dkk_installed": 54000},
    "consumption": {"annual_kwh": 5500, "profile": "base_ev"},
    "site": {"price_area": "DK1", "dso": "n1"},
}


@pytest.fixture
def tax_tenant(monkeypatch):
    original = main._load_tenant_raw

    def fake(tenant_id: str) -> dict:
        if tenant_id != "taxdemo":
            return original(tenant_id)
        raw = copy.deepcopy(original("demo"))
        raw["tax_deduction"] = True
        raw["tax_deduction_settings"] = {
            "labour_share_battery": 0.2,
            "subsidies": [{"label_da": "Kampagnerabat", "amount_dkk": 3000}],
        }
        return raw

    monkeypatch.setattr(main, "_load_tenant_raw", fake)
    return "taxdemo"


def _simulate(tenant: str, request: dict) -> dict:
    resp = client.post("/api/v1/simulate", json={"tenant_id": tenant, "request": request})
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_catalog_has_no_field_when_flag_off():
    assert "tax_deduction" not in client.get("/api/v1/tenants/demo/catalog").json()


def test_flag_off_drops_client_block_byte_identical():
    plain = client.post("/api/v1/simulate", json={"tenant_id": "demo", "request": REQUEST})
    with_block = dict(REQUEST, tax_deduction={"haandvaerkerfradrag": True, "adults": 2})
    gated = client.post("/api/v1/simulate", json={"tenant_id": "demo", "request": with_block})
    assert gated.content == plain.content


def test_catalog_offer_when_flag_on(tax_tenant):
    offer = client.get(f"/api/v1/tenants/{tax_tenant}/catalog").json()["tax_deduction"]
    assert offer["enabled"] is True
    assert offer["labour_share_battery"] == 0.2
    assert offer["parameters_verified"] is False
    assert offer["subsidies"][0]["label_da"] == "Kampagnerabat"


def test_flag_on_uses_tenant_settings_not_client(tax_tenant):
    body = dict(
        REQUEST,
        tax_deduction={
            "haandvaerkerfradrag": True,
            "adults": 2,
            "labour_share_battery": 1.0,  # client attempt: ignored
            "subsidies": [{"label_da": "Snyd", "amount_dkk": 50000}],  # ignored
        },
    )
    result = _simulate(tax_tenant, body)
    td = result["tax_deduction"]
    assert td["labour_share_battery"] == 0.2
    assert [s["label_da"] for s in td["subsidies"]] == ["Kampagnerabat"]
    assert td["battery"]["subsidy_dkk"] == 3000
    assert td["battery"]["net_dkk"] < 52000 - 3000
    gross = _simulate("demo", REQUEST)
    assert (
        result["strategies"]["price_optimized"]["npv_dkk"]
        > gross["strategies"]["price_optimized"]["npv_dkk"]
    )


def test_flag_on_without_block_is_unchanged(tax_tenant):
    assert _simulate(tax_tenant, REQUEST) == _simulate("demo", REQUEST)


def test_adults_validated(tax_tenant):
    body = dict(REQUEST, tax_deduction={"haandvaerkerfradrag": True, "adults": 0})
    resp = client.post("/api/v1/simulate", json={"tenant_id": tax_tenant, "request": body})
    assert resp.status_code == 422
