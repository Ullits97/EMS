"""API contract of POST /api/v1/simulate/timeseries (operation chart)."""

import copy
import gzip
import json
import sys
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from api import installer  # noqa: E402
from api import timeseries as ts_api  # noqa: E402
from api.main import app  # noqa: E402
from api.simcache import get_cache  # noqa: E402
from besscalc import timeseries_store  # noqa: E402
from besscalc.reuse import clear_lifetime_cache  # noqa: E402

client = TestClient(app)
PATH = "/api/v1/simulate/timeseries"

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
        "pv": {"kwp": 6, "orientation": "S"},
        "consumption": {"annual_kwh": 5500, "profile": "base_ev"},
        "site": {"price_area": "DK1", "dso": "n1"},
        "scenario": {"tax_scenario": "low_2026_27"},
    },
}
STRATEGY_KEYS = {
    "charge_pv_kwh",
    "charge_grid_kwh",
    "discharge_kwh",
    "import_kwh",
    "export_kwh",
    "soc_kwh",
}


@pytest.fixture(autouse=True)
def fresh_cache():
    ts_api.body_cache.clear(reset=True)
    yield
    ts_api.body_cache.clear(reset=True)


def _post(body=BODY, **headers):
    return client.post(PATH, json=body, headers=headers)


def test_contract_and_balance():
    resp = _post()
    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"] == "application/json"
    body = resp.json()
    assert body["format"] == 1 and body["encoding"] == "delta-int"
    assert body["step_minutes"] == 15 and body["timezone"] == "Europe/Copenhagen"
    assert body["start"].startswith("2025-01-01T00:00:00")
    assert body["units"] == {"energy_kwh": 0.001, "price_dkk_kwh": 0.0001}
    assert set(body["series"]) == {"pv_kwh", "load_kwh", "buy_dkk_kwh", "sell_dkk_kwh"}
    assert list(body["strategies"]) == ["self_consumption", "price_optimized", "optimal"]
    n = body["n"]
    pv = np.cumsum(body["series"]["pv_kwh"])
    load = np.cumsum(body["series"]["load_kwh"])
    for strat in body["strategies"].values():
        assert set(strat["series"]) == STRATEGY_KEYS
        assert strat["label_da"]
        assert {"import_kwh", "export_kwh", "equivalent_full_cycles"} <= set(strat["summary"])
        s = {k: np.cumsum(v) for k, v in strat["series"].items()}
        assert all(len(v) == n for v in s.values())
        assert np.array_equal(
            pv + s["import_kwh"] + s["discharge_kwh"],
            load + s["export_kwh"] + s["charge_pv_kwh"] + s["charge_grid_kwh"],
        )


def test_gzip_when_accepted_and_cached():
    resp = client.post(PATH, json=BODY, headers={"Accept-Encoding": "gzip"})
    assert resp.status_code == 200
    assert resp.headers.get("content-encoding") == "gzip"
    assert "Accept-Encoding" in resp.headers.get("vary", "")
    assert len(ts_api.body_cache._data) == 1
    # Served from the body cache, identical bytes.
    again = client.post(PATH, json=BODY, headers={"Accept-Encoding": "identity"})
    assert again.headers.get("content-encoding") is None
    assert json.loads(again.content) == resp.json()
    assert len(ts_api.body_cache._data) == 1
    assert len(gzip.compress(again.content)) < 600_000


def test_strategy_filter():
    body = copy.deepcopy(BODY)
    body["strategies"] = ["optimal"]
    resp = _post(body)
    assert resp.status_code == 200
    assert list(resp.json()["strategies"]) == ["optimal"]


def test_simulate_response_has_no_series():
    resp = client.post("/api/v1/simulate", json=BODY)
    assert resp.status_code == 200
    text = resp.text
    assert "soc_kwh" not in text and "day_starts" not in text


def test_unknown_tenant_404_and_invalid_422():
    body = copy.deepcopy(BODY)
    body["tenant_id"] = "nope"
    assert _post(body).status_code == 404
    bad = copy.deepcopy(BODY)
    bad["request"]["battery"]["capacity_kwh"] = 0
    assert _post(bad).status_code == 422
    bad = copy.deepcopy(BODY)
    bad["strategies"] = ["a", "b", "c", "d"]
    assert _post(bad).status_code == 422


def test_advanced_requires_installer_token(monkeypatch):
    monkeypatch.setenv(installer.SECRET_ENV, "test-secret-0123456789")
    monkeypatch.setenv("BESSCALC_DEMO_INSTALLER_KEY", "demo-installer-test-key")
    installer.limiter.reset()
    body = copy.deepcopy(BODY)
    body["request"]["advanced"] = {"battery": {"roundtrip_efficiency_pct": 88}}
    assert _post(body).status_code == 403
    verify = client.post(
        "/api/v1/tenants/demo/installer/verify", json={"key": "demo-installer-test-key"}
    )
    assert verify.status_code == 200, verify.text
    resp = client.post(PATH, json=body, headers={"X-Installer-Token": verify.json()["token"]})
    assert resp.status_code == 200, resp.text
    assert resp.json()["battery"]["roundtrip_efficiency"] == pytest.approx(0.88)


def test_simulate_then_timeseries_reuses_traces(monkeypatch):
    # Cold caches: earlier tests may have served this physics from the
    # lifetime cache (then /simulate runs no dispatch and stores no trace,
    # and the endpoint falls back to dispatching year 1 itself).
    get_cache().clear()
    clear_lifetime_cache()
    timeseries_store.clear()
    assert client.post("/api/v1/simulate", json=BODY).status_code == 200

    def boom(*a, **kw):
        raise AssertionError("year 1 dispatched again")

    monkeypatch.setattr("besscalc.timeseries.dispatch_year", boom)
    monkeypatch.setattr("besscalc.timeseries.OptimalSolver", boom)
    assert _post().status_code == 200
