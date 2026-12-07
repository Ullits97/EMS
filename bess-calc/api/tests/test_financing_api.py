"""Financing: tenant catalog block + simulate request/response contract."""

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
            "price_dkk_installed": 52000,
        },
        "pv": None,
        "consumption": {"annual_kwh": 4500, "profile": "base"},
        "site": {"price_area": "DK2", "dso": "radius"},
    },
}

FINANCING = {
    "down_payment_dkk": 0,
    "term_years": 10,
    "annual_interest_rate": 0.0695,
    "establishment_fee_dkk": 1500,
}


def test_demo_catalog_offers_financing():
    fin = client.get("/api/v1/tenants/demo/catalog").json()["financing"]
    assert fin["offered"] is True
    assert fin["default_term_years"] in fin["terms_years"]
    assert 0 <= fin["default_interest_rate_pct"] <= 25


def _tenant(tmp_path, monkeypatch, name: str, extra: str = "") -> None:
    from api import tenant_config

    tenant_dir = tmp_path / "tenants"
    tenant_dir.mkdir(exist_ok=True)
    (tenant_dir / f"{name}.yaml").write_text(
        """
branding:
  name: "Test ApS"
products:
  - name: "Test 5 kWh"
    capacity_kwh: 5
    power_kw: 3
    roundtrip_efficiency: 0.9
    depth_of_discharge: 0.9
    price_dkk_installed: 30000
"""
        + extra,
        encoding="utf-8",
    )
    monkeypatch.setenv("BESSCALC_TENANTS_DIR", str(tenant_dir))
    tenant_config.load_tenant_config.cache_clear()


@pytest.mark.parametrize("extra", ["", "financing:\n  offered: false\n"])
def test_catalog_omits_financing_unless_offered(tmp_path, monkeypatch, extra):
    from api import tenant_config

    _tenant(tmp_path, monkeypatch, "nofin", extra)
    body = client.get("/api/v1/tenants/nofin/catalog").json()
    assert "financing" not in body
    tenant_config.load_tenant_config.cache_clear()


def test_catalog_financing_defaults(tmp_path, monkeypatch):
    from api import tenant_config

    _tenant(tmp_path, monkeypatch, "fin", "financing:\n  offered: true\n  terms_years: [15, 5]\n")
    fin = client.get("/api/v1/tenants/fin/catalog").json()["financing"]
    assert fin["terms_years"] == [5, 15]
    assert fin["default_term_years"] in (5, 15)
    tenant_config.load_tenant_config.cache_clear()


def test_simulate_with_financing():
    body = copy.deepcopy(BODY)
    body["request"]["financing"] = FINANCING
    resp = client.post("/api/v1/simulate", json=body)
    assert resp.status_code == 200
    fin = resp.json()["financing"]
    assert fin["monthly_payment_dkk"] > 0
    assert fin["total_repayable_dkk"] > fin["loan_amount_dkk"]
    assert fin["aaop"] > 0.0695
    assert resp.json()["input_echo"]["financing"]["term_years"] == 10


def test_simulate_without_financing_has_no_key():
    resp = client.post("/api/v1/simulate", json=BODY)
    assert resp.status_code == 200
    assert "financing" not in resp.json()
    assert "financing" not in resp.json()["input_echo"]


@pytest.mark.parametrize(
    "override",
    [
        {"annual_interest_rate": -0.01},
        {"annual_interest_rate": 3.0},
        {"term_years": 0},
        {"term_years": 99},
        {"down_payment_dkk": -100},
        {"down_payment_dkk": 52000},  # >= price
    ],
)
def test_simulate_financing_validation_422(override):
    body = copy.deepcopy(BODY)
    body["request"]["financing"] = {**FINANCING, **override}
    assert client.post("/api/v1/simulate", json=body).status_code == 422
