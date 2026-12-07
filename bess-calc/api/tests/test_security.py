"""Security hardening: tenant id traversal, leads-key auth, contact validation,
email header injection, CORS configuration, body size limit, rate limiting."""

import copy
import hashlib
import logging

import pytest
from fastapi.testclient import TestClient

from api import tenant_config
from api.leads import LeadContact, LeadSummary
from api.main import app, create_app
from api.notifications import (
    HeaderInjectionError,
    build_message,
    send_lead_notification,
)
from api.ratelimit import RateLimiter
from api.settings import RateLimit, Settings
from api.tests.test_api import VALID_BODY

client = TestClient(app)

LEADS_KEY = "test-demo-leads-key-0123456789"

MINIMAL_TENANT = """
branding:
  name: "Test ApS"
products:
  - name: "Test 5 kWh"
    capacity_kwh: 5
    power_kw: 3
    roundtrip_efficiency: 0.9
    depth_of_discharge: 0.9
    price_dkk_installed: 30000
"""


@pytest.fixture(autouse=True)
def isolated_env(tmp_path, monkeypatch):
    monkeypatch.setenv("BESSCALC_LEADS_DB", str(tmp_path / "leads.db"))
    monkeypatch.delenv("SMTP_HOST", raising=False)
    monkeypatch.setenv("BESSCALC_LEADS_KEY_DEMO", LEADS_KEY)


def _lead_body(**contact) -> dict:
    return {"contact": contact or {"email": "kunde@example.dk"}, "request": VALID_BODY["request"]}


# --- tenant id / path traversal ----------------------------------------------


@pytest.mark.parametrize(
    "tenant_id",
    ["..", "../demo", "..%2Fdemo", "%2e%2e%2fdemo", "demo%00", "Demo", "demo.yaml", "a" * 65, "_demo"],
)
def test_catalog_rejects_traversal_and_bad_ids(tenant_id):
    resp = client.get(f"/api/v1/tenants/{tenant_id}/catalog")
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "not_found"


@pytest.mark.parametrize("tenant_id", ["../tenants/demo", "..\\demo", "/etc/passwd", "demo/../demo"])
def test_load_tenant_config_rejects_traversal(tenant_id):
    with pytest.raises(tenant_config.TenantNotFound):
        tenant_config.load_tenant_config(tenant_id)


def test_symlink_outside_tenants_dir_is_rejected(tmp_path, monkeypatch):
    tenants = tmp_path / "tenants"
    tenants.mkdir()
    outside = tmp_path / "secret.yaml"
    outside.write_text(MINIMAL_TENANT, encoding="utf-8")
    (tenants / "evil.yaml").symlink_to(outside)
    monkeypatch.setattr(tenant_config, "TENANTS_DIR", tenants)
    with pytest.raises(tenant_config.TenantNotFound):
        tenant_config.load_tenant_config("evil")


def test_simulate_traversal_tenant_404():
    body = {**VALID_BODY, "tenant_id": "../tenants/demo"}
    assert client.post("/api/v1/simulate", json=body).status_code == 404


# --- leads auth --------------------------------------------------------------


def test_leads_listing_disabled_when_key_env_unset(monkeypatch):
    monkeypatch.delenv("BESSCALC_LEADS_KEY_DEMO")
    resp = client.get("/api/v1/tenants/demo/leads", headers={"X-Leads-Key": LEADS_KEY})
    assert resp.status_code == 403
    assert resp.json()["error"]["code"] == "forbidden"


def test_leads_listing_rejects_short_env_key(monkeypatch):
    monkeypatch.setenv("BESSCALC_LEADS_KEY_DEMO", "short")
    resp = client.get("/api/v1/tenants/demo/leads", headers={"X-Leads-Key": "short"})
    assert resp.status_code == 403


def test_leads_listing_accepts_env_key():
    resp = client.get("/api/v1/tenants/demo/leads", headers={"X-Leads-Key": LEADS_KEY})
    assert resp.status_code == 200
    assert resp.json() == []


def test_leads_key_compare_is_constant_time(monkeypatch):
    calls = []
    import hmac as hmac_mod

    real = hmac_mod.compare_digest

    def spy(a, b):
        calls.append((a, b))
        return real(a, b)

    monkeypatch.setattr(tenant_config.hmac, "compare_digest", spy)
    client.get("/api/v1/tenants/demo/leads", headers={"X-Leads-Key": "x" * 40})
    assert len(calls) == 1
    assert len(calls[0][0]) == len(calls[0][1]) == 32


def test_leads_key_sha256_config(tmp_path, monkeypatch):
    tenants = tmp_path / "tenants"
    tenants.mkdir()
    digest = hashlib.sha256(b"hashed-key-0123456789").hexdigest()
    (tenants / "hashed.yaml").write_text(
        MINIMAL_TENANT + f"leads:\n  api_key_sha256: {digest}\n", encoding="utf-8"
    )
    monkeypatch.setattr(tenant_config, "TENANTS_DIR", tenants)
    ok = client.get("/api/v1/tenants/hashed/leads", headers={"X-Leads-Key": "hashed-key-0123456789"})
    assert ok.status_code == 200
    bad = client.get("/api/v1/tenants/hashed/leads", headers={"X-Leads-Key": digest})
    assert bad.status_code == 403


def test_leads_auth_failures_are_rate_limited():
    for _ in range(10):
        assert (
            client.get("/api/v1/tenants/demo/leads", headers={"X-Leads-Key": "wrong"}).status_code
            == 403
        )
    resp = client.get("/api/v1/tenants/demo/leads", headers={"X-Leads-Key": LEADS_KEY})
    assert resp.status_code == 429
    assert int(resp.headers["Retry-After"]) >= 1


def test_plaintext_key_logs_warning_without_value(tmp_path, monkeypatch, caplog):
    tenants = tmp_path / "tenants"
    tenants.mkdir()
    (tenants / "legacy.yaml").write_text(
        MINIMAL_TENANT + "leads:\n  api_key: legacy-plaintext-key-123\n", encoding="utf-8"
    )
    monkeypatch.setattr(tenant_config, "TENANTS_DIR", tenants)
    with caplog.at_level(logging.WARNING, logger="bess-calc.tenants"):
        tenant_config.validate_all_tenants(warn=True)
    assert "plain-text" in caplog.text
    assert "legacy-plaintext-key-123" not in caplog.text
    resp = client.get("/api/v1/tenants/legacy/leads", headers={"X-Leads-Key": "legacy-plaintext-key-123"})
    assert resp.status_code == 200


# --- lead submission validation ------------------------------------------------


@pytest.mark.parametrize(
    "contact",
    [
        {"name": "x" * 101},
        {"email": "not-an-email"},
        {"email": "a@b.dk\r\nBcc: victim@example.com"},
        {"phone": "call me maybe"},
        {"phone": "1" * 31},
        {"name": "Jens\nHansen"},
        {"name": "Jens", "is_admin": True},
    ],
)
def test_submit_lead_rejects_invalid_contact(contact):
    resp = client.post("/api/v1/tenants/demo/leads", json=_lead_body(**contact))
    assert resp.status_code == 422
    body = resp.json()
    assert body["error"]["code"] == "validation_error"
    assert all("input" not in err for err in body["detail"])


def test_submit_lead_whitespace_only_contact_422():
    resp = client.post("/api/v1/tenants/demo/leads", json=_lead_body(name="   "))
    assert resp.status_code == 422


def test_submit_lead_ignores_forged_result():
    sim = client.post("/api/v1/simulate", json=VALID_BODY).json()
    forged = copy.deepcopy(sim)
    forged["strategies"]["price_optimized"]["npv_dkk"] = 9_999_999.0
    body = {"contact": {"name": "Jens"}, "request": sim["input_echo"], "result": forged}
    assert client.post("/api/v1/tenants/demo/leads", json=body).status_code == 200
    leads = client.get("/api/v1/tenants/demo/leads", headers={"X-Leads-Key": LEADS_KEY}).json()
    assert leads[0]["npv_dkk"] == pytest.approx(sim["strategies"]["price_optimized"]["npv_dkk"])


def test_submit_lead_tenant_without_leads_403(tmp_path, monkeypatch):
    tenants = tmp_path / "tenants"
    tenants.mkdir()
    (tenants / "noleads.yaml").write_text(MINIMAL_TENANT, encoding="utf-8")
    monkeypatch.setattr(tenant_config, "TENANTS_DIR", tenants)
    resp = client.post("/api/v1/tenants/noleads/leads", json=_lead_body())
    assert resp.status_code == 403


def test_sql_injection_payload_is_stored_verbatim():
    name = "Robert'); DROP TABLE leads;--"
    assert client.post("/api/v1/tenants/demo/leads", json=_lead_body(name=name)).status_code == 200
    leads = client.get("/api/v1/tenants/demo/leads", headers={"X-Leads-Key": LEADS_KEY}).json()
    assert leads[0]["name"] == name


def test_lead_pii_never_logged(caplog):
    with caplog.at_level(logging.DEBUG):
        resp = client.post(
            "/api/v1/tenants/demo/leads",
            json=_lead_body(name="Hemmelig Person", email="hemmelig@example.dk", phone="+4512345678"),
        )
    assert resp.status_code == 200
    for secret in ("Hemmelig Person", "hemmelig@example.dk", "12345678"):
        assert secret not in caplog.text


# --- email header injection ---------------------------------------------------


def _summary() -> LeadSummary:
    return LeadSummary(
        id=1, created_at="2026-01-01", name="A", phone=None, email=None, annual_kwh=5000,
        battery_name="B", pv_kwp=None, annual_savings_dkk_low=1, annual_savings_dkk_high=2,
        npv_dkk=3, payback_years_low=None, payback_years_high=None,
    )


@pytest.mark.parametrize(
    ("to", "sender"),
    [
        ("leads@x.dk\r\nBcc: evil@x.dk", "noreply@x.dk"),
        ("leads@x.dk", "noreply@x.dk\nBcc: evil@x.dk"),
        ("leads@x.dk, evil@x.dk", "noreply@x.dk"),
    ],
)
def test_build_message_rejects_header_injection(to, sender):
    with pytest.raises(HeaderInjectionError):
        build_message(to, sender, 1, LeadContact(name="A"), _summary())


def test_build_message_contact_only_in_body_and_reply_to():
    contact = LeadContact.model_construct(name="Eve\r\nBcc: evil@x.dk", phone=None, email="eve@x.dk")
    msg = build_message("leads@x.dk", "noreply@x.dk", 7, contact, _summary())
    assert msg["Reply-To"] == "eve@x.dk"
    assert msg["Bcc"] is None
    assert "Eve" not in msg["Subject"]


def test_build_message_drops_unsafe_reply_to():
    contact = LeadContact.model_construct(name="A", phone=None, email="a@x.dk\nBcc: evil@x.dk")
    msg = build_message("leads@x.dk", "noreply@x.dk", 7, contact, _summary())
    assert msg["Reply-To"] is None


def test_send_notification_skips_on_injection(monkeypatch, caplog):
    monkeypatch.setenv("SMTP_HOST", "smtp.invalid")
    sent = []
    monkeypatch.setattr("smtplib.SMTP", lambda *a, **k: sent.append(a))
    with caplog.at_level(logging.ERROR):
        send_lead_notification("leads@x.dk\nBcc: evil@x.dk", 5, LeadContact(name="A"), _summary())
    assert not sent
    assert "evil" not in caplog.text


def test_send_notification_smtp_error_logs_no_pii(monkeypatch, caplog):
    import smtplib

    class FailingSMTP:
        def __init__(self, *a, **k):
            raise smtplib.SMTPRecipientsRefused({"leads@x.dk": (550, b"no")})

    monkeypatch.setenv("SMTP_HOST", "smtp.invalid")
    monkeypatch.setattr(smtplib, "SMTP", FailingSMTP)
    with caplog.at_level(logging.ERROR):
        send_lead_notification("leads@x.dk", 5, LeadContact(email="kunde@x.dk"), _summary())
    assert "lead 5" in caplog.text
    assert "kunde@x.dk" not in caplog.text and "leads@x.dk" not in caplog.text


def test_send_notification_sends_via_smtp(monkeypatch):
    import smtplib

    sent = []

    class FakeSMTP:
        def __init__(self, host, port, timeout):
            self.args = (host, port)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def starttls(self, context=None):
            sent.append("tls")

        def login(self, user, password):
            sent.append("login")

        def send_message(self, msg):
            sent.append(msg["To"])

    monkeypatch.setenv("SMTP_HOST", "smtp.invalid")
    monkeypatch.setenv("SMTP_USER", "user@x.dk")
    monkeypatch.setenv("SMTP_PASSWORD", "pw")
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    send_lead_notification("leads@x.dk", 5, LeadContact(email="kunde@x.dk"), _summary())
    assert sent == ["tls", "login", "leads@x.dk"]


# --- CORS ----------------------------------------------------------------------


def _preflight(test_client: TestClient, origin: str):
    return test_client.options(
        "/api/v1/simulate",
        headers={"Origin": origin, "Access-Control-Request-Method": "POST"},
    )


def test_cors_demo_default_allows_any_origin():
    resp = _preflight(client, "https://anything.example")
    assert resp.status_code == 200
    assert resp.headers["access-control-allow-origin"] == "*"


def test_cors_env_origins_restrict():
    restricted = TestClient(create_app(Settings(cors_origins=["https://installer.dk"])))
    ok = _preflight(restricted, "https://installer.dk")
    assert ok.headers["access-control-allow-origin"] == "https://installer.dk"
    bad = _preflight(restricted, "https://evil.example")
    assert bad.status_code == 400
    assert "access-control-allow-origin" not in bad.headers


def test_cors_tenant_allowed_origins(tmp_path, monkeypatch):
    tenants = tmp_path / "tenants"
    tenants.mkdir()
    (tenants / "a.yaml").write_text(
        MINIMAL_TENANT + "allowed_origins: ['https://a.dk/']\n", encoding="utf-8"
    )
    monkeypatch.setattr(tenant_config, "TENANTS_DIR", tenants)
    tenant_client = TestClient(create_app(Settings(demo_mode=False)))
    assert _preflight(tenant_client, "https://a.dk").headers["access-control-allow-origin"] == "https://a.dk"
    assert "access-control-allow-origin" not in _preflight(tenant_client, "https://b.dk").headers


def test_cors_production_without_origins_sends_no_cors_headers(tmp_path, monkeypatch):
    tenants = tmp_path / "tenants"
    tenants.mkdir()
    monkeypatch.setattr(tenant_config, "TENANTS_DIR", tenants)
    prod = TestClient(create_app(Settings(demo_mode=False)))
    resp = prod.get("/health", headers={"Origin": "https://x.dk"})
    assert "access-control-allow-origin" not in resp.headers
    assert prod.get("/demo").status_code == 404


def test_settings_from_env(monkeypatch):
    monkeypatch.setenv("BESSCALC_DEMO_MODE", "0")
    monkeypatch.setenv("BESSCALC_CORS_ORIGINS", "https://a.dk/, https://b.dk")
    monkeypatch.setenv("BESSCALC_RATE_LEADS", "3")
    s = Settings.from_env()
    assert s.demo_mode is False
    assert s.cors_origins == ["https://a.dk", "https://b.dk"]
    assert s.leads_rate == RateLimit(3, 600)
    monkeypatch.setenv("BESSCALC_RATE_LEADS", "many")
    with pytest.raises(ValueError, match="BESSCALC_RATE_LEADS"):
        Settings.from_env()


# --- body size -----------------------------------------------------------------


def test_body_size_limit_content_length():
    small = TestClient(create_app(Settings(max_body_bytes=1024)))
    body = copy.deepcopy(VALID_BODY)
    body["request"]["battery"]["name"] = "x" * 2000
    resp = small.post("/api/v1/simulate", json=body)
    assert resp.status_code == 413
    assert resp.json()["error"]["code"] == "payload_too_large"


def test_body_size_limit_chunked():
    small = TestClient(create_app(Settings(max_body_bytes=1024)))

    def chunks():
        yield b'{"tenant_id": "demo", "request": {"x": "'
        for _ in range(10):
            yield b"y" * 200
        yield b'"}}'

    resp = small.post("/api/v1/simulate", content=chunks(), headers={"content-type": "application/json"})
    assert resp.status_code == 413


def test_body_size_limit_allows_small_chunked_body():
    small = TestClient(create_app(Settings(max_body_bytes=1024)))

    def chunks():
        yield b'{"tenant_id": "demo",'
        yield b' "request": {}}'

    resp = small.post("/api/v1/simulate", content=chunks(), headers={"content-type": "application/json"})
    assert resp.status_code == 422


def test_security_headers_present():
    resp = client.get("/health")
    assert resp.headers["x-content-type-options"] == "nosniff"


# --- input bounds -------------------------------------------------------------------


@pytest.mark.parametrize(
    "raw",
    [
        b'"annual_kwh": Infinity',
        b'"annual_kwh": 1e12',
        b'"annual_kwh": NaN',
    ],
)
def test_simulate_rejects_non_finite_and_huge_numbers(raw):
    import json

    text = json.dumps(VALID_BODY).replace('"annual_kwh": 5500', raw.decode())
    resp = client.post("/api/v1/simulate", content=text, headers={"content-type": "application/json"})
    assert resp.status_code == 422


def test_simulate_rejects_long_strings():
    body = copy.deepcopy(VALID_BODY)
    body["request"]["battery"]["name"] = "x" * 500
    assert client.post("/api/v1/simulate", json=body).status_code == 422


# --- rate limiting -----------------------------------------------------------------


def test_simulate_rate_limit_429():
    limited = TestClient(create_app(Settings(simulate_rate=RateLimit(2, 60))))
    limited.app.state.sim_cache = app.state.sim_cache
    codes = [limited.post("/api/v1/simulate", json=VALID_BODY).status_code for _ in range(3)]
    assert codes == [200, 200, 429]
    resp = limited.post("/api/v1/simulate", json=VALID_BODY)
    body = resp.json()
    assert body["error"]["code"] == "rate_limited"
    assert "For mange forespørgsler" in body["error"]["message"]
    assert int(resp.headers["Retry-After"]) >= 1


def test_lead_rate_limit_429():
    limited = TestClient(create_app(Settings(leads_rate=RateLimit(1, 600))))
    limited.app.state.sim_cache = app.state.sim_cache
    assert limited.post("/api/v1/tenants/demo/leads", json=_lead_body()).status_code == 200
    resp = limited.post("/api/v1/tenants/demo/leads", json=_lead_body())
    assert resp.status_code == 429
    assert "Vent" in resp.json()["error"]["message"]


def test_rate_limit_is_per_client_ip():
    limited_app = create_app(Settings(leads_rate=RateLimit(1, 600), trust_proxy_headers=True))
    limited_app.state.sim_cache = app.state.sim_cache
    limited = TestClient(limited_app)
    a = {"X-Forwarded-For": "203.0.113.1"}
    b = {"X-Forwarded-For": "203.0.113.2"}
    assert limited.post("/api/v1/tenants/demo/leads", json=_lead_body(), headers=a).status_code == 200
    assert limited.post("/api/v1/tenants/demo/leads", json=_lead_body(), headers=a).status_code == 429
    assert limited.post("/api/v1/tenants/demo/leads", json=_lead_body(), headers=b).status_code == 200


def test_forwarded_for_ignored_unless_trusted():
    limited = TestClient(create_app(Settings(leads_rate=RateLimit(1, 600))))
    limited.app.state.sim_cache = app.state.sim_cache
    first = limited.post(
        "/api/v1/tenants/demo/leads", json=_lead_body(), headers={"X-Forwarded-For": "198.51.100.1"}
    )
    second = limited.post(
        "/api/v1/tenants/demo/leads", json=_lead_body(), headers={"X-Forwarded-For": "198.51.100.2"}
    )
    assert (first.status_code, second.status_code) == (200, 429)


def test_rate_limiter_window_expires():
    now = [1000.0]
    limiter = RateLimiter(clock=lambda: now[0])
    rule = RateLimit(2, 10)
    assert limiter.hit("b", "ip", rule) is None
    now[0] += 4
    assert limiter.hit("b", "ip", rule) is None
    retry = limiter.hit("b", "ip", rule)
    assert retry == pytest.approx(6.0)
    now[0] += 6.5
    assert limiter.hit("b", "ip", rule) is None
    assert limiter.hit("b", "ip", rule, cost=5) == 10
    assert limiter.blocked("b", "ip", rule) is not None
    assert limiter.blocked("b", "other", rule) is None
    assert limiter.hit("b", "ip", RateLimit(0, 10)) is None
