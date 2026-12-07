"""Opt-in /api/v1/tax-scenarios endpoint: tenant gating and contract."""

import shutil
import sys
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from api import tax_scenarios as ts_api  # noqa: E402
from api.main import app  # noqa: E402

from test_api import VALID_BODY  # noqa: E402

client = TestClient(app)
URL = "/api/v1/tax-scenarios"


@pytest.fixture
def enabled_tenant_dir(tmp_path, monkeypatch):
    src = Path(ts_api.__file__).parent / "tenants" / "demo.yaml"
    raw = yaml.safe_load(src.read_text(encoding="utf-8"))
    raw["tax_scenarios"] = True
    (tmp_path / "demo.yaml").write_text(yaml.safe_dump(raw, allow_unicode=True), encoding="utf-8")
    shutil.copy(src, tmp_path / "off.yaml")
    monkeypatch.setattr(ts_api, "TENANTS_DIR", tmp_path)
    return tmp_path


def test_disabled_by_default_for_demo():
    resp = client.post(URL, json=VALID_BODY)
    assert resp.status_code == 204
    assert resp.content == b""


def test_unknown_tenant_404():
    assert client.post(URL, json={**VALID_BODY, "tenant_id": "nope"}).status_code == 404
    assert client.post(URL, json={**VALID_BODY, "tenant_id": "../demo"}).status_code == 404


def test_not_in_openapi_schema():
    assert URL not in client.get("/openapi.json").json()["paths"]


def test_enabled_tenant_contract(enabled_tenant_dir):
    assert client.post(URL, json={**VALID_BODY, "tenant_id": "off"}).status_code == 204
    resp = client.post(URL, json=VALID_BODY)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    ids = [s["id"] for s in body["scenarios"]]
    assert ids == ["vedtaget", "lav_afgift_fortsaetter", "tilbage_til_tidligere_niveau"]
    assert body["lifetime_years"] == 15
    for scen in body["scenarios"]:
        assert scen["label_da"]
        assert len(scen["years"]) == 15
        assert scen["years"][0]["year"] == 2026
        assert set(scen["strategies"]) == {"self_consumption", "price_optimized"}
        assert all(isinstance(y["verified"], bool) for y in scen["years"])
    assert any(s["url"].startswith("https://") for s in body["sources"])


def test_simulate_response_unchanged_by_feature(enabled_tenant_dir):
    """The main /simulate output carries no tax-scenario fields."""
    body = client.post("/api/v1/simulate", json=VALID_BODY).json()
    assert "tax_scenarios" not in body
    catalog = client.get("/api/v1/tenants/demo/catalog").json()
    assert "tax_scenarios" not in catalog
