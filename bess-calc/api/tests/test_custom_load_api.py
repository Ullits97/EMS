"""API: custom load series (Eloverblik upload) — validation, echo, cache, leads."""

import copy
import json
import sqlite3
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "engine" / "tests"))

from api.main import app  # noqa: E402
from api.simcache import SimulationCache, cache_key, set_cache  # noqa: E402
from besscalc.models import SimulationRequest  # noqa: E402
from parity_cases import synthetic_export, synthetic_series  # noqa: E402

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
            "lifetime_years": 3,
            "price_dkk_installed": 52000,
        },
        "pv": {"kwp": 6, "orientation": "S", "ownership": "existing"},
        "consumption": {
            "series_kwh": synthetic_series(),
            "export_series_kwh": synthetic_export(),
        },
        "site": {"price_area": "DK1", "dso": "n1"},
        "scenario": {"tax_scenario": "low_2026_27", "optimal_dispatch": False},
    },
}


@pytest.fixture(autouse=True)
def isolated_env(tmp_path, monkeypatch):
    monkeypatch.setenv("BESSCALC_LEADS_DB", str(tmp_path / "leads.db"))
    monkeypatch.delenv("SMTP_HOST", raising=False)
    set_cache(SimulationCache(maxsize=8))
    yield
    set_cache(None)


def _with(**consumption) -> dict:
    body = copy.deepcopy(BODY)
    body["request"]["consumption"] = consumption
    return body


def test_simulate_with_series_echoes_digest_only():
    resp = client.post("/api/v1/simulate", json=BODY)
    assert resp.status_code == 200, resp.text
    echo = resp.json()["input_echo"]["consumption"]
    assert set(echo) == {"annual_kwh", "profile", "series_info"}
    assert echo["series_info"]["net_of_pv"] is True
    assert echo["annual_kwh"] == pytest.approx(sum(synthetic_series()))
    assert len(resp.content) < 60_000  # no 8760 values in the response


@pytest.mark.parametrize(
    "consumption",
    [
        {"series_kwh": [0.5] * 100},
        {"series_kwh": [0.5] * 8759 + [-1]},
        {"series_kwh": [0.5] * 8760, "export_series_kwh": [0.1] * 8000},
        {"series_kwh": [0.5] * 40000},
    ],
)
def test_invalid_series_422(consumption):
    assert client.post("/api/v1/simulate", json=_with(**consumption)).status_code == 422


def test_echo_without_values_cannot_be_simulated_422():
    echo = client.post("/api/v1/simulate", json=BODY).json()["input_echo"]
    resp = client.post("/api/v1/simulate", json={"tenant_id": "demo", "request": echo})
    assert resp.status_code == 422
    assert "series_kwh" in resp.json()["detail"]


def test_cache_key_contains_series_hash():
    a = SimulationRequest.model_validate(BODY["request"])
    other = copy.deepcopy(BODY["request"])
    other["consumption"]["series_kwh"] = synthetic_series(seed=99)
    b = SimulationRequest.model_validate(other)
    assert cache_key("demo", a, "fp") != cache_key("demo", b, "fp")
    assert cache_key("demo", a, "fp") == cache_key(
        "demo", SimulationRequest.model_validate(copy.deepcopy(BODY["request"])), "fp"
    )
    r1 = client.post("/api/v1/simulate", json=BODY).json()
    r2 = client.post("/api/v1/simulate", json={"tenant_id": "demo", "request": other}).json()
    assert r1["cost_without_pv_dkk_year1"] != r2["cost_without_pv_dkk_year1"]


def test_lead_never_stores_series_values(tmp_path):
    result = client.post("/api/v1/simulate", json=BODY).json()
    # Even if a client posts the full request (with the values), only the digest is stored.
    lead = {"contact": {"email": "kunde@example.dk"}, "request": BODY["request"], "result": result}
    resp = client.post("/api/v1/tenants/demo/leads", json=lead)
    assert resp.status_code == 200, resp.text
    conn = sqlite3.connect(tmp_path / "leads.db")
    request_json, result_json = conn.execute("SELECT request_json, result_json FROM leads").fetchone()
    conn.close()
    for stored in (request_json, result_json):
        assert "series_kwh" not in stored and "export_series_kwh" not in stored
    assert json.loads(request_json)["consumption"]["series_info"]["sha256"]
    listed = client.get(
        "/api/v1/tenants/demo/leads", headers={"X-Leads-Key": "demo-leads-key-change-me"}
    ).json()
    assert listed[0]["annual_kwh"] == pytest.approx(sum(synthetic_series()))
