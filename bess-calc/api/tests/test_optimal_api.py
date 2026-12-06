"""Opt-in strategy C over the API: tenant gating, response shape, and that
nothing changes for tenants/requests without the flag."""

import shutil
import sys
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from besscalc.economics import run_simulation
from besscalc.models import SimulationRequest
from test_api import VALID_BODY

from api import main

client = TestClient(main.app)


@pytest.fixture
def optimal_tenant(tmp_path, monkeypatch):
    shutil.copy(main.TENANTS_DIR / "demo.yaml", tmp_path / "demo.yaml")
    raw = yaml.safe_load((main.TENANTS_DIR / "demo.yaml").read_text(encoding="utf-8"))
    raw["optimal_dispatch"] = True
    (tmp_path / "opt.yaml").write_text(
        yaml.safe_dump(raw, allow_unicode=True), encoding="utf-8"
    )
    monkeypatch.setattr(main, "TENANTS_DIR", tmp_path)
    main._load_tenant_raw.cache_clear()
    yield "opt"
    main._load_tenant_raw.cache_clear()


def test_default_catalog_has_no_flag():
    body = client.get("/api/v1/tenants/demo/catalog").json()
    assert "optimal_dispatch" not in body


def test_default_simulate_unchanged():
    resp = client.post("/api/v1/simulate", json=VALID_BODY)
    assert resp.status_code == 200
    body = resp.json()
    assert set(body["strategies"]) == {"self_consumption", "price_optimized"}
    assert "optimal_dispatch" not in body
    direct = run_simulation(SimulationRequest(**VALID_BODY["request"])).model_dump(
        mode="json"
    )
    assert body == direct


def test_optimal_requires_tenant_flag():
    resp = client.post(
        "/api/v1/simulate", json={**VALID_BODY, "strategies": ["optimal"]}
    )
    assert resp.status_code == 403
    assert "ikke aktiveret" in resp.json()["detail"]


def test_unknown_strategy_422():
    resp = client.post("/api/v1/simulate", json={**VALID_BODY, "strategies": ["magic"]})
    assert resp.status_code == 422


def test_optimal_enabled_tenant(optimal_tenant):
    cat = client.get(f"/api/v1/tenants/{optimal_tenant}/catalog").json()
    assert cat["optimal_dispatch"] is True
    # Flag on, but request without strategies: plain response.
    plain = client.post(
        "/api/v1/simulate", json={**VALID_BODY, "tenant_id": optimal_tenant}
    ).json()
    assert "optimal" not in plain["strategies"]

    resp = client.post(
        "/api/v1/simulate",
        json={**VALID_BODY, "tenant_id": optimal_tenant, "strategies": ["optimal"]},
    )
    assert resp.status_code == 200
    body = resp.json()
    c = body["strategies"]["optimal"]
    assert c["label_da"] == "Optimeret styring (avanceret)"
    assert (
        body["strategies"]["price_optimized"] == plain["strategies"]["price_optimized"]
    )
    rep = body["optimal_dispatch"]
    assert rep["year1_savings_perfect_dkk"] >= rep["year1_savings_realistic_dkk"] - 1.0
    assert 0.0 < rep["foresight_capture"] <= 1.01
    assert any("Optimeret styring" in a for a in body["assumptions"])
    assert body["disclaimer"] == plain["disclaimer"]
