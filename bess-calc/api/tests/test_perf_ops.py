"""Result cache, batch endpoint, health, error payloads, startup validation, OpenAPI."""

import copy
import os

import pytest
from besscalc.models import SimulationRequest
from fastapi.testclient import TestClient

from api import simcache, tenant_config
from api.main import app, create_app
from api.settings import RateLimit, Settings
from api.tests.test_api import VALID_BODY

client = TestClient(app)


def _variant(**battery) -> dict:
    req = copy.deepcopy(VALID_BODY["request"])
    req["battery"].update(battery)
    return req


# --- cache -------------------------------------------------------------------------


def test_cache_miss_then_hit_identical_result():
    fresh = TestClient(create_app(Settings()))
    first = fresh.post("/api/v1/simulate", json=VALID_BODY)
    second = fresh.post("/api/v1/simulate", json=VALID_BODY)
    assert first.headers["X-Cache"] == "MISS"
    assert second.headers["X-Cache"] == "HIT"
    assert first.json() == second.json()
    stats = fresh.app.state.sim_cache.stats()
    assert stats["hits"] == 1 and stats["misses"] == 1


def test_cache_key_is_canonical():
    explicit_defaults = copy.deepcopy(VALID_BODY["request"])
    explicit_defaults["scenario"]["discount_rate"] = 0.04
    a = SimulationRequest.model_validate(VALID_BODY["request"])
    b = SimulationRequest.model_validate(explicit_defaults)
    reordered = SimulationRequest.model_validate(dict(reversed(list(VALID_BODY["request"].items()))))
    fp = "x"
    assert simcache.cache_key(a, fp) == simcache.cache_key(b, fp) == simcache.cache_key(reordered, fp)
    c = SimulationRequest.model_validate(_variant(capacity_kwh=11))
    assert simcache.cache_key(a, fp) != simcache.cache_key(c, fp)
    assert simcache.cache_key(a, fp) != simcache.cache_key(a, "y")


def test_cache_key_includes_engine_version(monkeypatch):
    req = SimulationRequest.model_validate(VALID_BODY["request"])
    before = simcache.cache_key(req, "fp")
    monkeypatch.setattr(simcache, "ENGINE_VERSION", "9.9.9")
    assert simcache.cache_key(req, "fp") != before


def test_data_fingerprint_changes_when_data_changes(tmp_path, monkeypatch):
    data = tmp_path / "ref"
    data.mkdir()
    (data / "meta.json").write_text("{}", encoding="utf-8")
    monkeypatch.setenv("BESSCALC_DATA_DIR", str(data))
    fp1 = simcache.data_fingerprint()
    (data / "meta.json").write_text('{"synthetic": false}', encoding="utf-8")
    os.utime(data / "meta.json", ns=(1, 1))
    assert simcache.data_fingerprint() != fp1
    monkeypatch.setenv("BESSCALC_DATA_DIR", str(tmp_path / "missing"))
    assert simcache.data_fingerprint() != fp1


def test_cache_lru_eviction_and_disable():
    cache = simcache.SimulationCache(maxsize=2)
    cache.put("a", 1)
    cache.put("b", 2)
    assert cache.get("a") == 1
    cache.put("c", 3)
    assert cache.get("b") is None
    assert cache.get("a") == 1 and cache.get("c") == 3
    off = simcache.SimulationCache(maxsize=0)
    off.put("a", 1)
    assert off.get("a") is None
    cache.clear()
    assert cache.stats() == {"size": 0, "maxsize": 2, "hits": 0, "misses": 0}


# --- batch -------------------------------------------------------------------------


def test_batch_matches_single_requests():
    requests = [_variant(), _variant(name="Kompakt 5 kWh", capacity_kwh=5, power_kw=3, price_dkk_installed=32000)]
    resp = client.post("/api/v1/simulate/batch", json={"tenant_id": "demo", "requests": requests})
    assert resp.status_code == 200
    results = resp.json()["results"]
    assert len(results) == 2
    for req, res in zip(requests, results):
        single = client.post("/api/v1/simulate", json={"tenant_id": "demo", "request": req}).json()
        assert res == single
        assert "vejledende" in res["disclaimer"]


def test_batch_validation():
    assert client.post("/api/v1/simulate/batch", json={"tenant_id": "demo", "requests": []}).status_code == 422
    bad = _variant(capacity_kwh=-1)
    resp = client.post("/api/v1/simulate/batch", json={"tenant_id": "demo", "requests": [_variant(), bad]})
    assert resp.status_code == 422
    assert resp.json()["detail"][0]["loc"][:3] == ["body", "requests", 1]
    ghost = client.post("/api/v1/simulate/batch", json={"tenant_id": "ghost", "requests": [_variant()]})
    assert ghost.status_code == 404


def test_batch_max_items():
    small = TestClient(create_app(Settings(batch_max_items=2)))
    resp = small.post("/api/v1/simulate/batch", json={"tenant_id": "demo", "requests": [_variant()] * 3})
    assert resp.status_code == 422
    assert "Højst 2" in resp.json()["error"]["message"]


def test_batch_counts_each_item_against_rate_limit():
    limited = TestClient(create_app(Settings(simulate_rate=RateLimit(3, 60))))
    limited.app.state.sim_cache = app.state.sim_cache
    body = {"tenant_id": "demo", "requests": [_variant(), _variant()]}
    assert limited.post("/api/v1/simulate/batch", json=body).status_code == 200
    resp = limited.post("/api/v1/simulate/batch", json=body)
    assert resp.status_code == 429
    assert "Retry-After" in resp.headers


# --- data errors ----------------------------------------------------------------------


def test_simulate_missing_data_503(tmp_path, monkeypatch):
    monkeypatch.setenv("BESSCALC_DATA_DIR", str(tmp_path / "empty"))
    fresh = TestClient(create_app(Settings()))
    body = copy.deepcopy(VALID_BODY)
    body["request"]["consumption"]["annual_kwh"] = 4321
    resp = fresh.post("/api/v1/simulate", json=body)
    assert resp.status_code == 503
    payload = resp.json()
    assert payload["error"]["code"] == "data_unavailable"
    assert str(tmp_path) not in payload["error"]["message"]


# --- health -------------------------------------------------------------------------------


def test_health_reports_engine_and_synthetic_data():
    body = client.get("/health").json()
    assert body["status"] == "ok"
    assert body["engine_version"]
    assert body["data"]["synthetic"] is True
    assert body["data"]["reference_year"]
    assert body["data"]["missing_files"] == []
    assert body["tenants"] >= 1
    assert {"hits", "misses", "size", "maxsize"} <= set(body["cache"])


def test_health_degraded_when_data_missing(tmp_path, monkeypatch):
    monkeypatch.setenv("BESSCALC_DATA_DIR", str(tmp_path))
    body = client.get("/health").json()
    assert body["status"] == "degraded"
    assert "spot_dk1.parquet" in body["data"]["missing_files"]
    assert body["data"]["synthetic"] is True  # unknown provenance: reported pessimistically


def test_health_degraded_on_invalid_tenant(tmp_path, monkeypatch):
    tenants = tmp_path / "tenants"
    tenants.mkdir()
    (tenants / "bad.yaml").write_text("branding: {}\n", encoding="utf-8")
    monkeypatch.setattr(tenant_config, "TENANTS_DIR", tenants)
    body = client.get("/health").json()
    assert body["status"] == "degraded"
    assert body["tenants"] == -1


# --- structured errors ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("method", "path", "kwargs", "status", "code"),
    [
        ("get", "/api/v1/tenants/ghost/catalog", {}, 404, "not_found"),
        ("get", "/no/such/route", {}, 404, "not_found"),
        ("get", "/api/v1/simulate", {}, 405, "method_not_allowed"),
        ("post", "/api/v1/simulate", {"json": {"tenant_id": "demo"}}, 422, "validation_error"),
        ("post", "/api/v1/simulate", {"content": b"{not json", "headers": {"content-type": "application/json"}}, 422, "validation_error"),
        ("get", "/api/v1/tenants/demo/leads", {}, 403, "forbidden"),
    ],
)
def test_error_payloads_are_consistent(method, path, kwargs, status, code):
    resp = getattr(client, method)(path, **kwargs)
    assert resp.status_code == status
    body = resp.json()
    assert body["error"]["code"] == code
    assert isinstance(body["error"]["message"], str) and body["error"]["message"]
    assert "detail" in body


def test_unhandled_exception_returns_generic_500(monkeypatch):
    from api import main

    def boom(*_a, **_k):
        raise RuntimeError("secret internals /etc/passwd")

    monkeypatch.setattr(main, "run_simulation", boom)
    fresh = TestClient(create_app(Settings()), raise_server_exceptions=False)
    body = copy.deepcopy(VALID_BODY)
    body["request"]["consumption"]["annual_kwh"] = 1234
    resp = fresh.post("/api/v1/simulate", json=body)
    assert resp.status_code == 500
    assert resp.json()["error"]["code"] == "internal_error"
    assert "secret" not in resp.text


def test_invalid_tenant_config_returns_500_without_details(tmp_path, monkeypatch):
    tenants = tmp_path / "tenants"
    tenants.mkdir()
    (tenants / "broken.yaml").write_text("branding: [unclosed\n", encoding="utf-8")
    monkeypatch.setattr(tenant_config, "TENANTS_DIR", tenants)
    resp = client.get("/api/v1/tenants/broken/catalog")
    assert resp.status_code == 500
    assert resp.json()["error"]["code"] == "tenant_config_error"


# --- startup validation ----------------------------------------------------------------------


def test_repo_tenants_are_valid():
    configs = tenant_config.validate_all_tenants()
    assert "demo" in configs


@pytest.mark.parametrize(
    ("filename", "content", "expected"),
    [
        ("bad.yaml", "branding: [unclosed\n", "invalid YAML"),
        ("bad.yaml", "- a list\n", "top level must be a mapping"),
        ("bad.yaml", "branding:\n  name: X\nproducts: []\n", "products"),
        ("bad.yaml", "branding:\n  name: X\n  primary_color: red\nproducts: []\n", "branding.primary_color"),
        ("bad.yaml", "branding:\n  name: X\nprodukter: []\n", "produkter"),
        ("Bad Name.yaml", "branding:\n  name: X\n", "tenant id must match"),
    ],
)
def test_validate_all_tenants_reports_clear_errors(tmp_path, monkeypatch, filename, content, expected):
    (tmp_path / filename).write_text(content, encoding="utf-8")
    monkeypatch.setattr(tenant_config, "TENANTS_DIR", tmp_path)
    with pytest.raises(tenant_config.TenantConfigError) as excinfo:
        tenant_config.validate_all_tenants()
    assert expected in str(excinfo.value)


@pytest.mark.parametrize(
    "leads_block",
    [
        "leads:\n  notify_email: 'a@x.dk\\nBcc: evil@x.dk'\n",
        "leads:\n  notify_email: 'a@x.dk, b@x.dk'\n",
        "leads:\n  api_key: short\n",
        "leads:\n  api_key_env: lower-case\n",
        "leads:\n  api_key_sha256: nothex\n",
        "leads:\n  unknown: 1\n",
        "allowed_origins: ['javascript:alert(1)']\n",
        "branding:\n  name: X\n  logo_url: 'javascript:alert(1)'\n",
    ],
)
def test_tenant_schema_rejects_unsafe_values(tmp_path, monkeypatch, leads_block):
    base = "products:\n  - name: P\n    capacity_kwh: 5\n    power_kw: 3\n    roundtrip_efficiency: 0.9\n    depth_of_discharge: 0.9\n    price_dkk_installed: 1000\n"
    if not leads_block.startswith("branding"):
        base = "branding:\n  name: X\n" + base
    (tmp_path / "t.yaml").write_text(base + leads_block, encoding="utf-8")
    monkeypatch.setattr(tenant_config, "TENANTS_DIR", tmp_path)
    with pytest.raises(tenant_config.TenantConfigError):
        tenant_config.validate_all_tenants()


def test_startup_fails_fast_on_invalid_tenant(tmp_path, monkeypatch):
    (tmp_path / "bad.yaml").write_text("branding: {}\n", encoding="utf-8")
    monkeypatch.setattr(tenant_config, "TENANTS_DIR", tmp_path)
    with (
        pytest.raises(tenant_config.TenantConfigError, match="bad.yaml"),
        TestClient(create_app(Settings())),
    ):
        pass


def test_startup_succeeds_and_warns_on_unset_key_env(monkeypatch, caplog):
    import logging

    monkeypatch.delenv("BESSCALC_LEADS_KEY_DEMO", raising=False)
    with (
        caplog.at_level(logging.WARNING, logger="bess-calc.tenants"),
        TestClient(create_app(Settings())) as started,
    ):
        assert started.get("/health").status_code == 200
    assert "BESSCALC_LEADS_KEY_DEMO" in caplog.text


def test_tenants_dir_env_override(tmp_path, monkeypatch):
    monkeypatch.setenv("BESSCALC_TENANTS_DIR", str(tmp_path))
    assert tenant_config.tenants_dir() == tmp_path


# --- OpenAPI ------------------------------------------------------------------------------------


def test_openapi_has_examples_and_error_schema():
    spec = client.get("/openapi.json").json()
    paths = spec["paths"]
    for path in ("/api/v1/simulate", "/api/v1/simulate/batch", "/api/v1/tenants/{tenant_id}/leads"):
        body = paths[path]["post"]["requestBody"]["content"]["application/json"]
        assert body.get("examples"), path
    assert "429" in paths["/api/v1/simulate"]["post"]["responses"]
    assert "ErrorResponse" in spec["components"]["schemas"]


def test_openapi_examples_are_valid_requests():
    spec = client.get("/openapi.json").json()
    examples = spec["paths"]["/api/v1/simulate/batch"]["post"]["requestBody"]["content"]["application/json"]["examples"]
    for example in examples.values():
        resp = client.post("/api/v1/simulate/batch", json=example["value"])
        assert resp.status_code == 200, resp.text


def test_demo_routes():
    assert client.get("/demo").status_code in (200, 404)
    assert client.get("/widget.js").status_code in (200, 404)
