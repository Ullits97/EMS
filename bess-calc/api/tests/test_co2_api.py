"""Optional CO2 add-on in POST /api/v1/simulate: off by default (response
unchanged), on via the tenant `co2` flag."""

import copy
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from besscalc.data import DataError
from test_api import VALID_BODY

from api import main
from api.co2 import co2_settings

client = TestClient(main.app)


@pytest.fixture
def tenant_with(monkeypatch):
    """Patch the demo tenant's raw YAML with a given `co2` value."""

    def apply(value):
        raw = copy.deepcopy(main._load_tenant_raw("demo"))
        raw["co2"] = value
        monkeypatch.setattr(main, "_load_tenant_raw", lambda tenant_id: raw)

    return apply


def test_settings_parsing():
    assert co2_settings({}) is None
    assert co2_settings({"co2": False}) is None
    assert co2_settings({"co2": True}) == {}
    assert co2_settings({"co2": {"enabled": False}}) is None
    assert co2_settings({"co2": {"embodied_kg_per_kwh": 80}}) == {"embodied_kg_per_kwh": 80.0}


def test_demo_tenant_off_by_default():
    assert co2_settings(main._load_tenant_raw("demo")) is None
    resp = client.post("/api/v1/simulate", json=VALID_BODY)
    assert resp.status_code == 200
    assert "co2" not in resp.json()


def test_enabled_adds_co2_and_keeps_rest_identical(tenant_with):
    off = client.post("/api/v1/simulate", json=VALID_BODY).json()
    tenant_with(True)
    resp = client.post("/api/v1/simulate", json=VALID_BODY)
    assert resp.status_code == 200
    body = resp.json()
    co2 = body.pop("co2")
    assert body == off
    assert co2["price_area"] == "DK1"
    assert set(co2["strategies"]) == {"self_consumption", "price_optimized"}
    assert co2["embodied_kg_per_kwh"] == 100.0
    assert co2["notes_da"]


def test_embodied_override(tenant_with):
    tenant_with({"enabled": True, "embodied_kg_per_kwh": 70})
    co2 = client.post("/api/v1/simulate", json=VALID_BODY).json()["co2"]
    assert co2["embodied_kg_per_kwh"] == 70.0
    assert co2["embodied_kg_total"] == pytest.approx(700.0)


def test_missing_co2_data_is_503(tenant_with, monkeypatch):
    tenant_with(True)

    def boom(_area):
        raise DataError("Reference dataset missing: co2_dk1.parquet")

    monkeypatch.setattr("besscalc.co2.load_co2_intensity", boom)
    resp = client.post("/api/v1/simulate", json=VALID_BODY)
    assert resp.status_code == 503
