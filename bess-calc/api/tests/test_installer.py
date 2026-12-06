"""Installer (advanced) mode: key verification, tokens and the /simulate guard."""

from __future__ import annotations

import copy
import hashlib
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "engine" / "src"))

import api.installer as installer  # noqa: E402
from api.main import app  # noqa: E402

client = TestClient(app)

DEMO_KEY = "demo-installer-test-key"
SECRET = "test-secret-0123456789"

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
        "pv": None,
        "consumption": {"annual_kwh": 4500, "profile": "base"},
        "site": {"price_area": "DK2", "dso": "radius"},
        "scenario": {"tax_scenario": "low_2026_27"},
    },
}


def advanced_body(advanced: dict | None = None) -> dict:
    body = copy.deepcopy(BODY)
    body["request"]["advanced"] = advanced if advanced is not None else {
        "battery": {"roundtrip_efficiency_pct": 88}
    }
    return body


@pytest.fixture(autouse=True)
def configured(monkeypatch):
    monkeypatch.setenv(installer.SECRET_ENV, SECRET)
    monkeypatch.setenv("BESSCALC_DEMO_INSTALLER_KEY", DEMO_KEY)
    installer.limiter.reset()
    yield
    installer.limiter.reset()


def token() -> str:
    resp = client.post("/api/v1/tenants/demo/installer/verify", json={"key": DEMO_KEY})
    assert resp.status_code == 200, resp.text
    return resp.json()["token"]


def test_status_reports_enabled_and_available():
    body = client.get("/api/v1/tenants/demo/installer").json()
    assert body == {"enabled": True, "available": True, "message": None}


def test_status_without_secret_is_disabled_with_message(monkeypatch):
    monkeypatch.delenv(installer.SECRET_ENV)
    body = client.get("/api/v1/tenants/demo/installer").json()
    assert body["enabled"] is True and body["available"] is False
    assert installer.SECRET_ENV in body["message"]
    resp = client.post("/api/v1/tenants/demo/installer/verify", json={"key": DEMO_KEY})
    assert resp.status_code == 503
    assert installer.SECRET_ENV in resp.json()["detail"]


def test_status_without_key_env_is_unavailable(monkeypatch):
    monkeypatch.delenv("BESSCALC_DEMO_INSTALLER_KEY")
    assert client.get("/api/v1/tenants/demo/installer").json()["available"] is False
    resp = client.post("/api/v1/tenants/demo/installer/verify", json={"key": DEMO_KEY})
    assert resp.status_code == 503


def test_catalog_does_not_leak_advanced_config():
    body = client.get("/api/v1/tenants/demo/catalog").json()
    assert "advanced_mode" not in body
    assert DEMO_KEY not in str(body)


def test_verify_wrong_key_403_then_rate_limited():
    for _ in range(installer.MAX_FAILURES):
        resp = client.post("/api/v1/tenants/demo/installer/verify", json={"key": "wrong"})
        assert resp.status_code == 403
    resp = client.post("/api/v1/tenants/demo/installer/verify", json={"key": DEMO_KEY})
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


def test_simulate_with_token_applies_overrides():
    resp = client.post(
        "/api/v1/simulate", json=advanced_body(), headers={"X-Installer-Token": token()}
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["advanced_used"][0]["key"] == "battery.roundtrip_efficiency_pct"
    assert body["effective_input"]["battery"]["roundtrip_efficiency"] == pytest.approx(0.88)
    assert "Avanceret: batteriets virkningsgrad sat til 88 %." in body["assumptions"]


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


def test_tenant_without_advanced_mode_rejects(tmp_path, monkeypatch):
    import api.main as main

    tenant_dir = tmp_path / "tenants"
    tenant_dir.mkdir()
    yaml_text = (main.TENANTS_DIR / "demo.yaml").read_text(encoding="utf-8")
    yaml_text = yaml_text.split("advanced_mode:")[0]
    (tenant_dir / "plain.yaml").write_text(yaml_text, encoding="utf-8")
    monkeypatch.setattr(main, "TENANTS_DIR", tenant_dir)
    main._load_tenant_raw.cache_clear()
    try:
        assert client.get("/api/v1/tenants/plain/installer").json()["enabled"] is False
        resp = client.post("/api/v1/tenants/plain/installer/verify", json={"key": DEMO_KEY})
        assert resp.status_code == 403
        # Even a token signed for that tenant is refused when the mode is off.
        forged = installer.issue_token("plain").token
        body = advanced_body()
        body["tenant_id"] = "plain"
        resp = client.post("/api/v1/simulate", json=body, headers={"X-Installer-Token": forged})
        assert resp.status_code == 403
    finally:
        main._load_tenant_raw.cache_clear()


def test_key_sha256_config(monkeypatch):
    raw = {"advanced_mode": {"enabled": True, "key_sha256": hashlib.sha256(b"abc").hexdigest()}}
    assert installer.status_for(raw).available is True
    assert installer._expected_digest(raw["advanced_mode"]) == hashlib.sha256(b"abc").hexdigest()


def test_guard_403_carries_cors_headers():
    resp = client.post(
        "/api/v1/simulate", json=advanced_body(), headers={"Origin": "https://example.dk"}
    )
    assert resp.status_code == 403
    assert resp.headers.get("access-control-allow-origin") == "*"
