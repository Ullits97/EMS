"""Schedule export endpoint: off by default (404), on via tenant flag."""

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import api.schedule
from api import main

client = TestClient(main.app)

BODY = {
    "date": "2026-12-08",
    "battery": {"capacity_kwh": 10, "power_kw": 5},
    "soc_pct": 20,
    "load_kwh": 0.5,
}


@pytest.fixture
def enabled(monkeypatch):
    """Simulate a tenant with `schedule_export: true` (demo.yaml ships false)."""
    monkeypatch.setattr(api.schedule, "schedule_export_enabled", lambda raw: True)


def test_flag_parsing():
    assert api.schedule.schedule_export_enabled({"schedule_export": True}) is True
    assert api.schedule.schedule_export_enabled({"schedule_export": False}) is False
    assert api.schedule.schedule_export_enabled({}) is False
    assert api.schedule.schedule_export_enabled({"schedule_export": "yes"}) is False


def test_disabled_by_default_returns_404():
    resp = client.post("/api/v1/tenants/demo/schedule", json=BODY)
    assert resp.status_code == 404


def test_unknown_tenant_404():
    resp = client.post("/api/v1/tenants/nope/schedule", json=BODY)
    assert resp.status_code == 404


def test_catalog_unchanged_by_flag():
    resp = client.get("/api/v1/tenants/demo/catalog")
    assert "schedule_export" not in resp.json()


def test_enabled_json_plan(enabled):
    resp = client.post("/api/v1/tenants/demo/schedule", json=BODY)
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["date"] == "2026-12-08"
    assert data["price_source"] == "sample"
    assert len(data["slots"]) == 24
    assert {s["mode"] for s in data["slots"]} <= {
        "charge",
        "solar_charge",
        "discharge",
        "idle",
    }
    assert data["summary"]["estimated_savings_dkk"] > 0


def test_enabled_home_assistant_format(enabled):
    resp = client.post(
        "/api/v1/tenants/demo/schedule",
        params={"format": "ha", "now": "2026-12-08T18:30:00+01:00"},
        json=BODY,
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["state"] == "discharge"
    assert len(data["attributes"]["plan"]) == 24


def test_enabled_bad_length_422(enabled):
    resp = client.post(
        "/api/v1/tenants/demo/schedule",
        json={**BODY, "spot_prices_dkk_kwh": [1.0, 2.0]},
    )
    assert resp.status_code == 422
