"""Opt-in strategy C over the API: tenant gating, response shape, and that
nothing changes for tenants/requests without the flag."""

import copy
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import api.main as main  # noqa: E402
from api import tenant_config  # noqa: E402
from besscalc.economics import run_simulation  # noqa: E402
from besscalc.models import SimulationRequest  # noqa: E402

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


@pytest.fixture
def optimal_tenant(tmp_path, monkeypatch):
    raw = (tenant_config.tenants_dir() / "demo.yaml").read_text(encoding="utf-8")
    (tmp_path / "demo.yaml").write_text(raw, encoding="utf-8")
    (tmp_path / "optdemo.yaml").write_text(raw + "\noptimal_dispatch: true\n", encoding="utf-8")
    monkeypatch.setenv("BESSCALC_TENANTS_DIR", str(tmp_path))
    tenant_config.load_tenant_config.cache_clear()
    yield "optdemo"
    tenant_config.load_tenant_config.cache_clear()


def test_default_catalog_has_no_flag():
    body = client.get("/api/v1/tenants/demo/catalog").json()
    assert "optimal_dispatch" not in body


def test_default_simulate_unchanged():
    resp = client.post("/api/v1/simulate", json=VALID_BODY)
    assert resp.status_code == 200
    body = resp.json()
    assert set(body["strategies"]) == {"self_consumption", "price_optimized"}
    assert "optimal_dispatch" not in body
    direct = run_simulation(SimulationRequest(**VALID_BODY["request"])).model_dump(mode="json")
    assert body == direct


def test_optimal_requires_tenant_flag():
    resp = client.post("/api/v1/simulate", json={**VALID_BODY, "strategies": ["optimal"]})
    assert resp.status_code == 403
    assert "ikke aktiveret" in resp.json()["detail"]


def test_unknown_strategy_422():
    resp = client.post("/api/v1/simulate", json={**VALID_BODY, "strategies": ["magic"]})
    assert resp.status_code == 422


def test_optimal_enabled_tenant(optimal_tenant):
    cat = client.get(f"/api/v1/tenants/{optimal_tenant}/catalog").json()
    assert cat["optimal_dispatch"] is True
    # Flag on, but request without strategies: plain response.
    plain = client.post("/api/v1/simulate", json={**VALID_BODY, "tenant_id": optimal_tenant}).json()
    assert "optimal" not in plain["strategies"]
    assert "optimal_dispatch" not in plain

    resp = client.post(
        "/api/v1/simulate",
        json={**VALID_BODY, "tenant_id": optimal_tenant, "strategies": ["optimal"]},
    )
    assert resp.status_code == 200
    body = resp.json()
    c = body["strategies"]["optimal"]
    assert c["label_da"] == "Optimeret styring (avanceret)"
    assert body["strategies"]["price_optimized"] == plain["strategies"]["price_optimized"]
    rep = body["optimal_dispatch"]
    assert rep["year1_savings_perfect_dkk"] >= rep["year1_savings_realistic_dkk"] - 1.0
    assert 0.0 < rep["foresight_capture"] <= 1.01
    assert any("Optimeret styring" in a for a in body["assumptions"])
    assert body["disclaimer"] == plain["disclaimer"]


def test_optimal_english(optimal_tenant):
    req = copy.deepcopy(VALID_BODY)
    req.update(tenant_id=optimal_tenant, strategies=["optimal"], language="en")
    body = client.post("/api/v1/simulate", json=req).json()
    assert any(a.startswith("Optimised control (advanced):") for a in body["assumptions"])
