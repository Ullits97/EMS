"""Optional day view: tenant flag in the catalog + day samples via the API."""

import copy
import sys
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from api import tenant_config  # noqa: E402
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


def _body(flag: bool | None) -> dict:
    body = copy.deepcopy(BODY)
    if flag is not None:
        body["request"]["include_day_samples"] = flag
    return body


def test_catalog_omits_day_view_by_default():
    assert "day_view" not in client.get("/api/v1/tenants/demo/catalog").json()


@pytest.fixture
def day_view_tenant(tmp_path, monkeypatch):
    src = tenant_config.tenants_dir()
    raw = yaml.safe_load((src / "demo.yaml").read_text(encoding="utf-8"))
    raw["day_view"] = True
    (tmp_path / "dayview.yaml").write_text(yaml.safe_dump(raw), encoding="utf-8")
    monkeypatch.setenv("BESSCALC_TENANTS_DIR", str(tmp_path))
    tenant_config.load_tenant_config.cache_clear()
    yield "dayview"
    tenant_config.load_tenant_config.cache_clear()


def test_catalog_day_view_true(day_view_tenant):
    body = client.get(f"/api/v1/tenants/{day_view_tenant}/catalog").json()
    assert body["day_view"] is True


def test_simulate_without_flag_has_no_day_samples():
    plain = client.post("/api/v1/simulate", json=_body(None))
    explicit_off = client.post("/api/v1/simulate", json=_body(False))
    assert plain.status_code == explicit_off.status_code == 200
    assert "day_samples" not in plain.json()
    assert "include_day_samples" not in plain.json()["input_echo"]
    assert plain.text == explicit_off.text


def test_simulate_with_flag_returns_day_samples():
    resp = client.post("/api/v1/simulate", json=_body(True))
    assert resp.status_code == 200
    samples = resp.json()["day_samples"]
    assert 2 <= len(samples["days"]) <= 3
    for day in samples["days"]:
        assert len(day["price_dkk_kwh"]) == 96
        assert set(day["strategies"]) == {"self_consumption", "price_optimized"}
    assert len(resp.content) < 60_000  # payload stays small


def test_day_samples_english():
    body = _body(True)
    body["language"] = "en"
    samples = client.post("/api/v1/simulate", json=body).json()["day_samples"]
    assert samples["days"][0]["label"] == "Sunny summer day"
    assert samples["note"].startswith("Sample days")
