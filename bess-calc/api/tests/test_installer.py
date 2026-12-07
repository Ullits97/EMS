"""Installer (advanced) mode: key verification, tokens and the simulation guard."""

from __future__ import annotations

import copy
import hashlib
import sys
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "engine" / "src"))

import api.installer as installer  # noqa: E402
from api import tenant_config  # noqa: E402
from api.main import app  # noqa: E402

client = TestClient(app)

DEMO_KEY = "demo-installer-test-key"
SECRET = "test-secret-0123456789"
TENANT = "installerdemo"
PLAIN = "plaindemo"  # demo with advanced mode removed

BODY = {
    "tenant_id": TENANT,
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
        "pv": None,
        "consumption": {"annual_kwh": 4500, "profile": "base"},
        "site": {"price_area": "DK2", "dso": "radius"},
        "scenario": {"tax_scenario": "low_2026_27"},
    },
}

ADVANCED_BLOCK = """
advanced_mode:
  enabled: true
  key_env: "BESSCALC_DEMO_INSTALLER_KEY"
"""


def advanced_body(advanced: dict | None = None) -> dict:
    body = copy.deepcopy(BODY)
    body["request"]["advanced"] = (
        advanced if advanced is not None else {"battery": {"roundtrip_efficiency_pct": 88}}
    )
    return body


@pytest.fixture(autouse=True)
def configured(tmp_path, monkeypatch):
    """A scratch tenant dir: the demo tenant plus `installerdemo` (= demo with
    advanced mode on). The committed demo tenant has advanced mode on too."""
    demo = (tenant_config.tenants_dir() / "demo.yaml").read_text(encoding="utf-8")
    (tmp_path / "demo.yaml").write_text(demo, encoding="utf-8")
    extra = "" if "\nadvanced_mode:" in demo else ADVANCED_BLOCK
    (tmp_path / f"{TENANT}.yaml").write_text(demo + extra, encoding="utf-8")
    plain = yaml.safe_load(demo)
    plain.pop("advanced_mode", None)
    (tmp_path / f"{PLAIN}.yaml").write_text(yaml.safe_dump(plain, allow_unicode=True), encoding="utf-8")
    monkeypatch.setenv("BESSCALC_TENANTS_DIR", str(tmp_path))
    monkeypatch.setenv(installer.SECRET_ENV, SECRET)
    monkeypatch.setenv("BESSCALC_DEMO_INSTALLER_KEY", DEMO_KEY)
    tenant_config.load_tenant_config.cache_clear()
    installer.limiter.reset()
    yield
    installer.limiter.reset()
    tenant_config.load_tenant_config.cache_clear()


def token() -> str:
    resp = client.post(f"/api/v1/tenants/{TENANT}/installer/verify", json={"key": DEMO_KEY})
    assert resp.status_code == 200, resp.text
    return resp.json()["token"]


def test_status_reports_enabled_and_available():
    body = client.get(f"/api/v1/tenants/{TENANT}/installer").json()
    assert body == {"enabled": True, "available": True, "message": None}


def test_demo_tenant_has_advanced_mode_on():
    assert client.get("/api/v1/tenants/demo/installer").json()["enabled"] is True


def test_status_without_secret_is_disabled_with_message(monkeypatch):
    monkeypatch.delenv(installer.SECRET_ENV)
    body = client.get(f"/api/v1/tenants/{TENANT}/installer").json()
    assert body["enabled"] is True and body["available"] is False
    assert installer.SECRET_ENV in body["message"]
    resp = client.post(f"/api/v1/tenants/{TENANT}/installer/verify", json={"key": DEMO_KEY})
    assert resp.status_code == 503
    assert installer.SECRET_ENV in resp.json()["detail"]


def test_status_without_key_env_is_unavailable(monkeypatch):
    monkeypatch.delenv("BESSCALC_DEMO_INSTALLER_KEY")
    assert client.get(f"/api/v1/tenants/{TENANT}/installer").json()["available"] is False
    resp = client.post(f"/api/v1/tenants/{TENANT}/installer/verify", json={"key": DEMO_KEY})
    assert resp.status_code == 503


def test_catalog_does_not_leak_advanced_config():
    body = client.get(f"/api/v1/tenants/{TENANT}/catalog").json()
    assert "advanced_mode" not in body
    assert DEMO_KEY not in str(body)


def test_verify_wrong_key_403_then_rate_limited():
    for _ in range(installer.MAX_FAILURES):
        resp = client.post(f"/api/v1/tenants/{TENANT}/installer/verify", json={"key": "wrong"})
        assert resp.status_code == 403
    resp = client.post(f"/api/v1/tenants/{TENANT}/installer/verify", json={"key": DEMO_KEY})
    assert resp.status_code == 429


def test_verify_unknown_tenant_404():
    resp = client.post("/api/v1/tenants/nope/installer/verify", json={"key": DEMO_KEY})
    assert resp.status_code == 404


def test_token_signature_tenant_and_expiry():
    issued = installer.issue_token("demo", now=1_000_000)
    assert installer.token_valid(issued.token, "demo", now=1_000_001)
    assert not installer.token_valid(issued.token, "other", now=1_000_001)
    assert not installer.token_valid(
        issued.token, "demo", now=1_000_000 + installer.TOKEN_TTL_SECONDS + 1
    )
    payload, sig = issued.token.split(".")
    assert not installer.token_valid(f"{payload}.{sig[:-2]}xx", "demo", now=1_000_001)
    assert not installer.token_valid("garbage", "demo")
    assert not installer.token_valid(None, "demo")


def test_simulate_with_advanced_requires_token():
    resp = client.post("/api/v1/simulate", json=advanced_body())
    assert resp.status_code == 403
    assert "installatør" in resp.json()["detail"].lower()
    resp = client.post(
        "/api/v1/simulate", json=advanced_body(), headers={"X-Installer-Token": "nope.nope"}
    )
    assert resp.status_code == 403


def test_simulate_with_empty_advanced_still_requires_token():
    assert client.post("/api/v1/simulate", json=advanced_body({})).status_code == 403


def test_physics_fields_without_block_require_token():
    body = copy.deepcopy(BODY)
    body["request"]["battery"]["max_soc"] = 0.95
    assert client.post("/api/v1/simulate", json=body).status_code == 403
    body = copy.deepcopy(BODY)
    body["request"]["site"]["export_allowed"] = False
    assert client.post("/api/v1/simulate", json=body).status_code == 403


@pytest.mark.parametrize("path", ["/api/v1/sensitivity", "/api/v1/simulate/batch"])
def test_other_simulation_endpoints_are_guarded(path):
    body = advanced_body()
    if path.endswith("batch"):
        body = {"tenant_id": TENANT, "requests": [body["request"]]}
    assert client.post(path, json=body).status_code == 403


def test_lead_with_advanced_requires_token():
    body = {"contact": {"email": "kunde@example.dk"}, "request": advanced_body()["request"]}
    assert client.post(f"/api/v1/tenants/{TENANT}/leads", json=body).status_code == 403


def test_simulate_with_token_applies_overrides():
    resp = client.post(
        "/api/v1/simulate", json=advanced_body(), headers={"X-Installer-Token": token()}
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["advanced_used"][0]["key"] == "battery.roundtrip_efficiency_pct"
    assert body["effective_input"]["battery"]["roundtrip_efficiency"] == pytest.approx(0.88)
    assert "Avanceret: batteriets virkningsgrad sat til 88 %." in body["assumptions"]


def test_simulate_with_token_in_english():
    body = advanced_body()
    body["language"] = "en"
    resp = client.post("/api/v1/simulate", json=body, headers={"X-Installer-Token": token()})
    assert resp.status_code == 200, resp.text
    out = resp.json()
    assert "Advanced: the battery's efficiency set to 88 %." in out["assumptions"]
    assert out["advanced_used"][0]["label"] == "Round-trip efficiency"


def test_simulate_without_advanced_unchanged_and_needs_no_token():
    resp = client.post("/api/v1/simulate", json=BODY)
    assert resp.status_code == 200
    body = resp.json()
    assert "advanced_used" not in body
    assert "effective_input" not in body
    assert "advanced" not in body["input_echo"]
    # An explicit null is the same as absent.
    explicit_null = advanced_body()
    explicit_null["request"]["advanced"] = None
    assert client.post("/api/v1/simulate", json=explicit_null).status_code == 200


def test_simulate_advanced_validation_422_with_token():
    resp = client.post(
        "/api/v1/simulate",
        json=advanced_body({"battery": {"roundtrip_efficiency_pct": 20}}),
        headers={"X-Installer-Token": token()},
    )
    assert resp.status_code == 422


def test_tenant_without_advanced_mode_rejects():
    assert client.get(f"/api/v1/tenants/{PLAIN}/installer").json()["enabled"] is False
    resp = client.post(f"/api/v1/tenants/{PLAIN}/installer/verify", json={"key": DEMO_KEY})
    assert resp.status_code == 403
    # Even a token signed for that tenant is refused when the mode is off.
    forged = installer.issue_token(PLAIN).token
    body = advanced_body()
    body["tenant_id"] = PLAIN
    resp = client.post("/api/v1/simulate", json=body, headers={"X-Installer-Token": forged})
    assert resp.status_code == 403


def test_token_for_other_tenant_is_refused():
    body = advanced_body()
    other = installer.issue_token("demo").token
    resp = client.post("/api/v1/simulate", json=body, headers={"X-Installer-Token": other})
    assert resp.status_code == 403


def test_key_sha256_config():
    cfg = installer.AdvancedModeConfig(enabled=True, key_sha256=hashlib.sha256(b"abc").hexdigest())
    assert installer.status_for(type("T", (), {"advanced_mode": cfg})()).available is True
    assert cfg.expected_digest() == hashlib.sha256(b"abc").hexdigest()
    with pytest.raises(ValueError):
        installer.AdvancedModeConfig(key_sha256="not-hex")


def test_guard_403_carries_cors_headers():
    resp = client.post(
        "/api/v1/simulate", json=advanced_body(), headers={"Origin": "https://example.dk"}
    )
    assert resp.status_code == 403
    assert resp.headers.get("access-control-allow-origin") == "*"


def test_cors_allows_the_token_header():
    resp = client.options(
        "/api/v1/simulate",
        headers={
            "Origin": "https://example.dk",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type,x-installer-token",
        },
    )
    assert resp.status_code == 200
