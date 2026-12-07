"""Savings-tracker endpoint: off by default (404), works when the tenant opts in."""

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import api.savings_tracker as api_savings_tracker  # noqa: E402
from api.main import app  # noqa: E402

client = TestClient(app)

REQUEST = {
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
}

CSV = "timestamp,import_kwh,export_kwh,soc_pct\n" + "\n".join(
    f"2026-05-0{d} {h:02d}:00,{0.4 if h < 8 or h > 18 else 0},{0.8 if 10 <= h <= 15 else 0},"
    f"{min(10 + max(h - 9, 0) * 12, 90) if h < 19 else 10}"
    for d in (1, 2)
    for h in range(24)
)

URL = "/api/v1/tenants/demo/savings-tracker"


@pytest.fixture
def tracker_on(monkeypatch):
    raw = dict(api_savings_tracker._tenant_raw("demo"))
    raw["savings_tracker"] = True
    monkeypatch.setattr(api_savings_tracker, "_tenant_raw", lambda tenant_id: raw)


def test_enabled_via_tenant_yaml(tmp_path, monkeypatch):
    (tmp_path / "t1.yaml").write_text("savings_tracker: true\n", encoding="utf-8")
    (tmp_path / "t2.yaml").write_text("branding: {}\n", encoding="utf-8")
    monkeypatch.setenv("BESSCALC_TENANTS_DIR", str(tmp_path))
    assert api_savings_tracker.savings_tracker_enabled(api_savings_tracker._tenant_raw("t1"))
    assert not api_savings_tracker.savings_tracker_enabled(api_savings_tracker._tenant_raw("t2"))


def test_disabled_by_default_returns_404():
    resp = client.post(URL, json={"request": REQUEST, "csv": CSV})
    # Status only: some branches map 404 details to a generic message.
    assert resp.status_code == 404


def test_unknown_tenant_404():
    resp = client.post(
        "/api/v1/tenants/nope/savings-tracker", json={"request": REQUEST, "csv": CSV}
    )
    assert resp.status_code == 404


def test_flag_off_leaves_catalog_and_openapi_unchanged():
    catalog = client.get("/api/v1/tenants/demo/catalog").json()
    assert "savings_tracker" not in catalog
    paths = client.get("/openapi.json").json()["paths"]
    assert not any("savings-tracker" in p for p in paths)


def test_enabled_returns_comparison(tracker_on):
    resp = client.post(URL, json={"request": REQUEST, "csv": CSV, "strategy": "self_consumption"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["has_soc"] is True
    assert body["hours"] == 48
    assert [m["month"] for m in body["months"]] == ["2026-05"]
    assert body["months"][0]["label_da"] == "maj 2026"
    assert body["causes"] and body["notes"] and body["disclaimer"]


def test_enabled_bad_csv_422(tracker_on):
    resp = client.post(URL, json={"request": REQUEST, "csv": "foo,bar\n1,2\n"})
    assert resp.status_code == 422
    assert "Mangler kolonne" in resp.json()["detail"]
