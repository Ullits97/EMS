"""Optional warranty check via /api/v1/simulate (tenant flag warranty_check)."""

import copy
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import api.main as main  # noqa: E402
from api.tests.test_api import VALID_BODY  # noqa: E402
from api.warranty import warranty_terms_for  # noqa: E402

client = TestClient(main.app)

TENANT_YAML = """
branding:
  name: "Garanti Test ApS"
warranty_check: {flag}
products:
  - name: "Standard 10 kWh"
    capacity_kwh: 10
    power_kw: 5
    roundtrip_efficiency: 0.92
    depth_of_discharge: 0.9
    price_dkk_installed: 52000
    warranty:
      years: 10
      throughput_mwh: {mwh}
      end_capacity_pct: 70
"""


@pytest.fixture
def tenant(tmp_path, monkeypatch):
    def make(flag: str = "true", mwh: str = "30") -> str:
        tenant_dir = tmp_path / "tenants"
        tenant_dir.mkdir(exist_ok=True)
        (tenant_dir / "garanti.yaml").write_text(
            TENANT_YAML.format(flag=flag, mwh=mwh), encoding="utf-8"
        )
        monkeypatch.setattr(main, "TENANTS_DIR", tenant_dir)
        main._load_tenant_raw.cache_clear()
        return "garanti"

    yield make
    main._load_tenant_raw.cache_clear()


def _body(tenant_id: str) -> dict:
    body = copy.deepcopy(VALID_BODY)
    body["tenant_id"] = tenant_id
    return body


def test_terms_lookup_off_by_default():
    product = {"name": "X", "warranty": {"years": 10, "cycles": 6000}}
    assert warranty_terms_for({"products": [product]}, "X") is None
    assert warranty_terms_for({"warranty_check": False, "products": [product]}, "X") is None
    on = {"warranty_check": True, "products": [product]}
    assert warranty_terms_for(on, "X").cycles == 6000
    assert warranty_terms_for(on, "Other") is None
    assert warranty_terms_for({"warranty_check": True, "products": [{"name": "X"}]}, "X") is None


def test_invalid_terms_are_ignored():
    bad = {"warranty_check": True, "products": [{"name": "X", "warranty": {"years": 0}}]}
    assert warranty_terms_for(bad, "X") is None


def test_demo_catalog_does_not_expose_warranty():
    resp = client.get("/api/v1/tenants/demo/catalog")
    assert resp.status_code == 200
    data = resp.json()
    assert "warranty_check" not in data
    assert all("warranty" not in p for p in data["products"])


def test_flag_off_response_is_identical(tenant):
    demo = client.post("/api/v1/simulate", json=VALID_BODY)  # before re-pointing TENANTS_DIR
    off_id = tenant(flag="false")
    off = client.post("/api/v1/simulate", json=_body(off_id))
    assert off.status_code == 200
    assert "warranty" not in off.json()
    assert off.content == demo.content


def test_flag_on_adds_warranty_block(tenant):
    plain = client.post("/api/v1/simulate", json=VALID_BODY).json()
    on_id = tenant(flag="true", mwh="30")
    resp = client.post("/api/v1/simulate", json=_body(on_id))
    assert resp.status_code == 200
    data = resp.json()
    w = data.pop("warranty")
    assert data == plain  # economics untouched
    assert w["product_name"] == "Standard 10 kWh"
    assert w["limiting_factor"] == "throughput_mwh"
    b = w["strategies"]["price_optimized"]
    a = w["strategies"]["self_consumption"]
    assert b["equivalent_full_cycles_per_year"] > a["equivalent_full_cycles_per_year"]
    # On the committed reference data, price-optimized dispatch uses ~3.3 MWh/yr
    # at the cells, so a 30 MWh / 10-year warranty runs out by throughput.
    assert b["expires_by_throughput"] is True
    assert a["expires_by_throughput"] is False
    assert any(x.startswith("Advarsel: Med prisoptimeret styring") for x in w["warnings_da"])
