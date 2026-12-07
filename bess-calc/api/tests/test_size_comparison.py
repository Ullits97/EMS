"""Optional `size_comparison` tenant flag (README "Optional: size comparison")."""

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import api.main as main  # noqa: E402
from api import tenant_config  # noqa: E402

client = TestClient(main.app)

TENANT_YAML = """
branding:
  name: "Size Compare ApS"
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


def test_model_default_is_false():
    catalog = main.TenantCatalog(
        tenant_id="x", branding=main.Branding(name="X"), products=[]
    )
    assert not catalog.size_comparison
    assert "size_comparison" not in catalog.model_dump()


def test_flag_absent_by_default_and_response_unchanged(tenant_dir):
    (tenant_dir / "plain.yaml").write_text(TENANT_YAML, encoding="utf-8")
    body = client.get("/api/v1/tenants/plain/catalog").json()
    assert "size_comparison" not in body  # default off: catalog JSON keys unchanged
    assert set(body) == {
        "tenant_id",
        "branding",
        "products",
        "pv_products",
        "leads_enabled",
        "default_language",
        "languages",
    }
    assert tenant_config.load_tenant_config("plain").size_comparison is False


def test_flag_explicit_false_is_omitted(tenant_dir):
    (tenant_dir / "off.yaml").write_text(TENANT_YAML + "size_comparison: false\n", encoding="utf-8")
    assert "size_comparison" not in client.get("/api/v1/tenants/off/catalog").json()


def test_flag_enabled(tenant_dir):
    (tenant_dir / "on.yaml").write_text(TENANT_YAML + "size_comparison: true\n", encoding="utf-8")
    body = client.get("/api/v1/tenants/on/catalog").json()
    assert body["size_comparison"] is True
