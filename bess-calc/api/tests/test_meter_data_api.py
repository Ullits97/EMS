"""Meter data upload: tenant opt-in, catalog exposure and /simulate validation."""

import copy
import shutil
import sys
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import api.main as main  # noqa: E402
from api import tenant_config  # noqa: E402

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
        "pv": None,
        "consumption": {"annual_kwh": 4500, "profile": "base"},
        "site": {"price_area": "DK2", "dso": "radius"},
        "scenario": {"tax_scenario": "low_2026_27"},
    },
}

client = TestClient(main.app)


@pytest.fixture
def meter_tenant(tmp_path, monkeypatch):
    """A copy of the demo tenant with meter_data_upload: true."""
    src = tenant_config.tenants_dir()
    shutil.copy(src / "demo.yaml", tmp_path / "demo.yaml")
    raw = yaml.safe_load((src / "demo.yaml").read_text(encoding="utf-8"))
    raw["meter_data_upload"] = True
    (tmp_path / "metertest.yaml").write_text(yaml.safe_dump(raw), encoding="utf-8")
    monkeypatch.setenv("BESSCALC_TENANTS_DIR", str(tmp_path))
    tenant_config.load_tenant_config.cache_clear()
    yield "metertest"
    tenant_config.load_tenant_config.cache_clear()


def _body(tenant: str, series: list[float] | None) -> dict:
    body = copy.deepcopy(VALID_BODY)
    body["tenant_id"] = tenant
    body["request"]["pv"] = None
    if series is not None:
        body["request"]["consumption"]["consumption_series"] = series
    return body


def test_catalog_unchanged_when_not_enabled():
    data = client.get("/api/v1/tenants/demo/catalog").json()
    assert "meter_data_upload" not in data
    assert "reference_year" not in data


def test_catalog_exposes_flag_and_reference_year(meter_tenant):
    data = client.get(f"/api/v1/tenants/{meter_tenant}/catalog").json()
    assert data["meter_data_upload"] is True
    assert data["reference_year"] == 2025


def test_simulate_without_series_has_no_series_in_echo():
    resp = client.post("/api/v1/simulate", json=_body("demo", None))
    assert resp.status_code == 200
    assert "consumption_series" not in resp.text


def test_series_rejected_when_tenant_not_enabled():
    resp = client.post("/api/v1/simulate", json=_body("demo", [0.5] * 8760))
    assert resp.status_code == 422
    assert "ikke slået til" in resp.json()["detail"]


def test_series_accepted_when_enabled(meter_tenant):
    resp = client.post("/api/v1/simulate", json=_body(meter_tenant, [0.5] * 8760))
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["input_echo"]["consumption"]["annual_kwh"] == pytest.approx(4380.0)
    assert any("egne måledata" in a for a in data["assumptions"])


@pytest.mark.parametrize(
    "series",
    [[0.5] * 8000, [0.5] * 8759 + [-1.0], [0.5] * 8759 + [80.0], [0.5] * 35041],
)
def test_invalid_series_is_422(meter_tenant, series):
    resp = client.post("/api/v1/simulate", json=_body(meter_tenant, series))
    assert resp.status_code == 422


def test_sensitivity_and_batch_also_check_opt_in(meter_tenant):
    body = _body("demo", [0.5] * 8760)
    assert client.post("/api/v1/sensitivity", json=body).status_code == 422
    batch = {"tenant_id": "demo", "requests": [body["request"]]}
    assert client.post("/api/v1/simulate/batch", json=batch).status_code == 422
    ok = {"tenant_id": meter_tenant, "requests": [body["request"]]}
    assert client.post("/api/v1/simulate/batch", json=ok).status_code == 200


def test_quarter_series_fits_body_limit(meter_tenant):
    """35040 values at Wh precision stay below the default body limit."""
    import json

    series = [round(0.05 + (i % 96) * 0.004, 3) for i in range(35040)]
    body = _body(meter_tenant, series)
    assert len(json.dumps(body).encode()) < 256 * 1024
    assert client.post("/api/v1/simulate", json=body).status_code == 200
