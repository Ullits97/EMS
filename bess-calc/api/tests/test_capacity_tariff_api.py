"""API contract for the optional capacity-tariff (effektbetaling) scenario."""

import copy
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from test_api import VALID_BODY

from api import main, tenant_config

client = TestClient(main.app)

TENANT_YAML = """
branding:
  name: "Effekt ApS"
capacity_tariff_scenarios: true
products:
  - name: "Test 5 kWh"
    capacity_kwh: 5
    power_kw: 3
    roundtrip_efficiency: 0.9
    depth_of_discharge: 0.9
    price_dkk_installed: 30000
"""


@pytest.fixture
def tenant_dir(tmp_path, monkeypatch):
    directory = tmp_path / "tenants"
    directory.mkdir()
    monkeypatch.setenv("BESSCALC_TENANTS_DIR", str(directory))
    tenant_config.load_tenant_config.cache_clear()
    yield directory
    tenant_config.load_tenant_config.cache_clear()


def test_catalog_omits_fields_when_tenant_did_not_opt_in():
    body = client.get("/api/v1/tenants/demo/catalog").json()
    assert "capacity_tariff_scenarios" not in body
    assert "capacity_tariff_design" not in body


def test_catalog_exposes_opt_in(tenant_dir):
    (tenant_dir / "effekt.yaml").write_text(TENANT_YAML, encoding="utf-8")
    body = client.get("/api/v1/tenants/effekt/catalog").json()
    assert body["capacity_tariff_scenarios"] is True
    assert body["capacity_tariff_design"] == "monthly_peak_17_21"


def test_unknown_tenant_design_is_rejected():
    import yaml

    raw = yaml.safe_load(TENANT_YAML)
    tenant_config.TenantConfig.model_validate(raw)  # valid as written
    with pytest.raises(ValueError, match="capacity_tariff_design"):
        tenant_config.TenantConfig.model_validate({**raw, "capacity_tariff_design": "nope"})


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


def test_simulate_with_capacity_tariff_english():
    req = copy.deepcopy(VALID_BODY)
    req["request"]["capacity_tariff"] = {"design_id": "monthly_peak_17_21", "enabled": True}
    req["language"] = "en"
    body = client.post("/api/v1/simulate", json=req).json()
    assert body["capacity_tariff"]["name"].startswith("Monthly peak")
    assert any("HYPOTHETICAL" in a for a in body["assumptions"])
