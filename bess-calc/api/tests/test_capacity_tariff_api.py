"""API contract for the optional capacity-tariff (effektbetaling) scenario."""

import copy
import sys
from pathlib import Path

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from test_api import VALID_BODY

from api import main

client = TestClient(main.app)


def test_catalog_omits_fields_when_tenant_did_not_opt_in():
    body = client.get("/api/v1/tenants/demo/catalog").json()
    assert "capacity_tariff_scenarios" not in body
    assert "capacity_tariff_design" not in body


def test_catalog_exposes_opt_in(monkeypatch):
    raw = copy.deepcopy(main._load_tenant_raw("demo"))
    raw["capacity_tariff_scenarios"] = True
    monkeypatch.setattr(main, "_load_tenant_raw", lambda tenant_id: raw)
    body = client.get("/api/v1/tenants/demo/catalog").json()
    assert body["capacity_tariff_scenarios"] is True
    assert body["capacity_tariff_design"] == "monthly_peak_17_21"


def test_simulate_without_block_has_no_capacity_keys():
    body = client.post("/api/v1/simulate", json=VALID_BODY).json()
    assert "capacity_tariff" not in body
    assert "capacity_tariff" not in body["input_echo"]


def test_simulate_with_capacity_tariff():
    req = copy.deepcopy(VALID_BODY)
    req["request"]["capacity_tariff"] = {"design_id": "monthly_peak_17_21", "enabled": True}
    resp = client.post("/api/v1/simulate", json=req)
    assert resp.status_code == 200
    body = resp.json()
    ct = body["capacity_tariff"]
    assert ct["hypothetical"] is True
    assert set(ct["strategies"]) == {"self_consumption", "price_optimized"}
    assert ct["extra_savings_dkk_low"] <= ct["extra_savings_dkk_high"]
    assert body["input_echo"]["capacity_tariff"]["design_id"] == "monthly_peak_17_21"
    assert any("HYPOTETISK" in a for a in body["assumptions"])


def test_simulate_unknown_design_422():
    req = copy.deepcopy(VALID_BODY)
    req["request"]["capacity_tariff"] = {"design_id": "does_not_exist"}
    assert client.post("/api/v1/simulate", json=req).status_code == 422
