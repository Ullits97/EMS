"""Regression tests for the findings in docs/security-review.md (one block
per finding, numbered like the document)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "engine" / "src"))

import api.installer as installer  # noqa: E402
from api import tenant_config  # noqa: E402
from api.main import create_app  # noqa: E402
from api.settings import Settings  # noqa: E402

TENANT = "installerdemo"
INSTALLER_KEY = "installer-key-for-tests-0001"
SECRET = "hardening-test-secret-0123456789"

ADVANCED_BLOCK = """
advanced_mode:
  enabled: true
  key_env: "BESSCALC_HARDENING_INSTALLER_KEY"
"""


@pytest.fixture
def advanced_tenant(tmp_path, monkeypatch):
    """Scratch tenant dir: demo + `installerdemo` (demo with advanced mode on)."""
    demo = (tenant_config.TENANTS_DIR / "demo.yaml").read_text(encoding="utf-8")
    (tmp_path / "demo.yaml").write_text(demo, encoding="utf-8")
    (tmp_path / f"{TENANT}.yaml").write_text(demo + ADVANCED_BLOCK, encoding="utf-8")
    monkeypatch.setenv("BESSCALC_TENANTS_DIR", str(tmp_path))
    monkeypatch.setenv(installer.SECRET_ENV, SECRET)
    monkeypatch.setenv("BESSCALC_HARDENING_INSTALLER_KEY", INSTALLER_KEY)
    tenant_config.load_tenant_config.cache_clear()
    installer.limiter.reset()
    yield
    installer.limiter.reset()
    tenant_config.load_tenant_config.cache_clear()


def _verify(client: TestClient, key: str, ip: str | None = None):
    headers = {"X-Forwarded-For": ip} if ip else {}
    return client.post(
        f"/api/v1/tenants/{TENANT}/installer/verify", json={"key": key}, headers=headers
    )


# --- S1: installer verify lockout keyed on the real client IP -----------------


def test_s1_installer_lockout_uses_forwarded_client_ip(advanced_tenant):
    client = TestClient(create_app(Settings(trust_proxy_headers=True)))
    for _ in range(installer.MAX_FAILURES):
        assert _verify(client, "wrong-key-wrong-key", ip="203.0.113.9").status_code == 403
    assert _verify(client, INSTALLER_KEY, ip="203.0.113.9").status_code == 429
    # Another client behind the same proxy is not locked out.
    assert _verify(client, INSTALLER_KEY, ip="198.51.100.7").status_code == 200


def test_s1_installer_lookups_do_not_grow_failure_table(advanced_tenant):
    client = TestClient(create_app(Settings(trust_proxy_headers=True)))
    for i in range(20):
        assert _verify(client, INSTALLER_KEY, ip=f"192.0.2.{i}").status_code == 200
    assert len(installer.limiter) == 0
    _verify(client, "wrong-key-wrong-key", ip="192.0.2.200")
    assert len(installer.limiter) == 1


# --- S2: malformed X-Installer-Token must be a 403, never a 500 ---------------


ADVANCED_REQUEST = {
    "battery": {
        "name": "Standard 10 kWh",
        "capacity_kwh": 10,
        "power_kw": 5,
        "roundtrip_efficiency": 0.92,
        "depth_of_discharge": 0.9,
        "lifetime_years": 2,
        "price_dkk_installed": 52000,
    },
    "consumption": {"annual_kwh": 4500, "profile": "base"},
    "site": {"price_area": "DK2", "dso": "radius"},
    "advanced": {"battery": {"roundtrip_efficiency_pct": 88}},
}


@pytest.mark.parametrize(
    "token",
    ["abc.déf", "aé.b", "x" * 600 + ".y", "a.b.c", ".", "abc."],
)
def test_s2_malformed_installer_token_is_rejected_cleanly(advanced_tenant, token):
    assert installer.token_valid(token, TENANT) is False
    client = TestClient(create_app(Settings()), raise_server_exceptions=False)
    resp = client.post(
        "/api/v1/simulate",
        json={"tenant_id": TENANT, "request": ADVANCED_REQUEST},
        headers={"X-Installer-Token": token.encode("utf-8")},  # raw non-ASCII bytes
    )
    assert resp.status_code == 403


# --- S3: minimum length for the installer key and signing secret --------------


def test_s3_short_installer_key_disables_verify(advanced_tenant, monkeypatch):
    monkeypatch.setenv("BESSCALC_HARDENING_INSTALLER_KEY", "1234")
    client = TestClient(create_app(Settings()))
    status = client.get(f"/api/v1/tenants/{TENANT}/installer").json()
    assert status["available"] is False and status["message"] == installer.MSG_NO_KEY
    assert _verify(client, "1234").status_code == 503


def test_s3_short_secret_disables_tokens(advanced_tenant, monkeypatch):
    monkeypatch.setenv(installer.SECRET_ENV, "short")
    client = TestClient(create_app(Settings()))
    status = client.get(f"/api/v1/tenants/{TENANT}/installer").json()
    assert status["available"] is False and status["message"] == installer.MSG_WEAK_SECRET
    assert _verify(client, INSTALLER_KEY).status_code == 503
    with pytest.raises(Exception):
        installer.issue_token(TENANT)


# --- S4: rotating the installer key revokes outstanding tokens ----------------


def test_s4_key_rotation_revokes_tokens(advanced_tenant, monkeypatch):
    client = TestClient(create_app(Settings()))
    token = _verify(client, INSTALLER_KEY).json()["token"]
    body = {"tenant_id": TENANT, "request": ADVANCED_REQUEST}
    headers = {"X-Installer-Token": token}
    assert client.post("/api/v1/simulate", json=body, headers=headers).status_code == 200
    monkeypatch.setenv("BESSCALC_HARDENING_INSTALLER_KEY", "rotated-installer-key-0002")
    assert client.post("/api/v1/simulate", json=body, headers=headers).status_code == 403
    # A token signed without the key binding is not accepted either.
    unbound = installer.issue_token(TENANT).token
    resp = client.post("/api/v1/simulate", json=body, headers={"X-Installer-Token": unbound})
    assert resp.status_code == 403


# --- S5: Content-Security-Policy on the admin inbox ---------------------------


def test_s5_admin_page_has_strict_csp_matching_its_inline_script():
    import base64
    import hashlib
    import re

    resp = TestClient(create_app(Settings())).get("/admin")
    assert resp.status_code == 200
    csp = resp.headers["content-security-policy"]
    assert "default-src 'none'" in csp
    assert "frame-ancestors 'none'" in csp
    assert "connect-src 'self'" in csp
    assert "unsafe-inline" not in csp.split("script-src")[1].split(";")[0]
    scripts = re.findall(r"<script>(.*?)</script>", resp.text, re.S)
    assert scripts
    for body in scripts:
        digest = base64.b64encode(hashlib.sha256(body.encode()).digest()).decode()
        assert f"'sha256-{digest}'" in csp


# --- S6: a legacy lead row must not take the inbox down -----------------------

LEADS_KEY = "leads-key-for-hardening-tests"
PLAIN_REQUEST = {k: v for k, v in ADVANCED_REQUEST.items() if k != "advanced"}


@pytest.fixture
def leads_db(tmp_path, monkeypatch):
    monkeypatch.setenv("BESSCALC_LEADS_DB", str(tmp_path / "leads.db"))
    monkeypatch.setenv("BESSCALC_LEADS_KEY_DEMO", LEADS_KEY)
    tenant_config.load_tenant_config.cache_clear()
    yield tmp_path / "leads.db"
    tenant_config.load_tenant_config.cache_clear()


def test_s6_legacy_lead_row_does_not_break_inbox(leads_db):
    import json
    import sqlite3

    client = TestClient(create_app(Settings()), raise_server_exceptions=False)
    for name in ("Ny Kunde", "Gammel Kunde"):
        resp = client.post(
            "/api/v1/tenants/demo/leads",
            json={"contact": {"name": name}, "request": PLAIN_REQUEST},
        )
        assert resp.status_code == 200
    # Simulate a row written by an older engine (missing a now-required field).
    conn = sqlite3.connect(leads_db)
    (raw,) = conn.execute("SELECT result_json FROM leads WHERE name = 'Gammel Kunde'").fetchone()
    old = json.loads(raw)
    for strategy in old["strategies"].values():
        strategy.pop("degradation")
    conn.execute(
        "UPDATE leads SET result_json = ? WHERE name = 'Gammel Kunde'", (json.dumps(old),)
    )
    conn.commit()
    conn.close()

    headers = {"X-Leads-Key": LEADS_KEY}
    resp = client.get("/api/v1/tenants/demo/leads", headers=headers)
    assert resp.status_code == 200
    by_name = {lead["name"]: lead for lead in resp.json()}
    assert set(by_name) == {"Ny Kunde", "Gammel Kunde"}
    legacy, fresh = by_name["Gammel Kunde"], by_name["Ny Kunde"]
    for key in ("npv_dkk", "annual_savings_dkk_low", "battery_name", "annual_kwh", "price_area"):
        assert legacy[key] == fresh[key]
    assert client.get("/api/v1/tenants/demo/leads.csv", headers=headers).status_code == 200


# --- S7: CSV formula injection behind leading whitespace ----------------------


@pytest.mark.parametrize("text", [" =HYPERLINK(\"http://x\")", "\n=1+1", "\t @SUM(A1)", "  -2+3"])
def test_s7_csv_neutralises_formula_after_whitespace(text):
    from api.leads import csv_safe_text

    assert csv_safe_text(text).startswith("'")


# --- S8: expensive opt-ins cost more rate-limit units -------------------------


def _rate_client(limit: int) -> TestClient:
    from api.settings import RateLimit

    return TestClient(create_app(Settings(simulate_rate=RateLimit(limit, 60))))


def test_s8_plain_requests_still_cost_one_unit():
    client = _rate_client(3)
    body = {"tenant_id": "demo", "request": PLAIN_REQUEST}
    assert [client.post("/api/v1/simulate", json=body).status_code for _ in range(4)] == [
        200,
        200,
        200,
        429,
    ]


def test_s8_sensitivity_costs_extra_units():
    client = _rate_client(5)
    body = {"tenant_id": "demo", "request": PLAIN_REQUEST, "include_sensitivity": True}
    assert client.post("/api/v1/simulate", json=body).status_code == 200  # 3 units
    resp = client.post("/api/v1/simulate", json=body)  # 3 more > 5
    assert resp.status_code == 429 and resp.headers["Retry-After"]
    flex = {"tenant_id": "demo", "request": {**PLAIN_REQUEST, "include_flex_alternatives": True}}
    client2 = _rate_client(2)
    assert client2.post("/api/v1/simulate/batch", json={
        "tenant_id": "demo", "requests": [flex["request"]]}).status_code == 429


def test_s8_weighting_can_be_switched_off(monkeypatch):
    monkeypatch.setenv("BESSCALC_RATE_WEIGHTED", "0")
    client = _rate_client(2)
    body = {"tenant_id": "demo", "request": PLAIN_REQUEST, "include_sensitivity": True}
    assert [client.post("/api/v1/simulate", json=body).status_code for _ in range(2)] == [200, 200]


@pytest.mark.parametrize("text", ["Jens Hansen", "Standard 10 kWh", " normal note", ""])
def test_s7_csv_leaves_plain_text_alone(text):
    from api.leads import csv_safe_text

    assert csv_safe_text(text) == text


# --- S9: opt-in cap on concurrent simulations ---------------------------------


def test_s9_concurrency_cap_rejects_overflow_with_503():
    import asyncio

    from api.hardening import SimulationConcurrencyLimit

    async def scenario():
        release = asyncio.Event()

        async def slow_app(scope, receive, send):
            await release.wait()
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": b"ok"})

        limiter = SimulationConcurrencyLimit(slow_app, limit=1)

        async def call(path="/api/v1/simulate", method="POST"):
            sent = []

            async def receive():
                return {"type": "http.request", "body": b"", "more_body": False}

            async def send(message):
                sent.append(message)

            scope = {"type": "http", "method": method, "path": path, "headers": []}
            await limiter(scope, receive, send)
            return sent[0]["status"], dict(sent[0]["headers"])

        first = asyncio.create_task(call())
        await asyncio.sleep(0)
        status, headers = await call()
        assert status == 503 and headers[b"retry-after"] == b"2"
        other = asyncio.create_task(call("/health", "GET"))  # not limited
        await asyncio.sleep(0)
        release.set()
        assert (await first)[0] == 200 and (await other)[0] == 200
        assert limiter.active == 0
        assert (await call())[0] == 200

    asyncio.run(scenario())


def test_s9_concurrency_cap_is_off_by_default(monkeypatch):
    from api.hardening import max_concurrent_sims

    monkeypatch.delenv("BESSCALC_MAX_CONCURRENT_SIMS", raising=False)
    assert max_concurrent_sims() == 0
    monkeypatch.setenv("BESSCALC_MAX_CONCURRENT_SIMS", "4")
    assert max_concurrent_sims() == 4


# --- S10: analytics event limiter keyed on the real client IP -----------------


def test_s10_event_limiter_uses_forwarded_client_ip(tmp_path, monkeypatch):
    from api import observability

    demo = (tenant_config.TENANTS_DIR / "demo.yaml").read_text(encoding="utf-8")
    (tmp_path / "insight.yaml").write_text("analytics: true\n" + demo, encoding="utf-8")
    monkeypatch.setenv("BESSCALC_TENANTS_DIR", str(tmp_path))
    monkeypatch.setenv("BESSCALC_ANALYTICS_DB", str(tmp_path / "analytics.db"))
    monkeypatch.setattr(observability, "EVENTS_PER_CLIENT", observability.FixedWindowLimiter(2))
    tenant_config.load_tenant_config.cache_clear()
    client = TestClient(create_app(Settings(trust_proxy_headers=True)))
    url = "/api/v1/tenants/insight/events"

    def post(ip):
        return client.post(url, json={"event": "widget_loaded"}, headers={"X-Forwarded-For": ip})

    assert [post("203.0.113.1").status_code for _ in range(3)] == [204, 204, 429]
    assert post("203.0.113.2").status_code == 204  # other visitor, own bucket
    tenant_config.load_tenant_config.cache_clear()


# --- S11: Docker image writes all SQLite files to the app-owned volume --------


def test_s11_dockerfile_puts_every_sqlite_db_in_writable_var_dir():
    import re

    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "USER app" in dockerfile and "chown app /app/var" in dockerfile
    # Every DB path the API reads from the environment must be set to /app/var.
    env_dbs = set(re.findall(r'BESSCALC_[A-Z_]*_DB\b', (ROOT / "api" / "leads.py").read_text()))
    env_dbs |= set(re.findall(r'BESSCALC_[A-Z_]*_DB\b', (ROOT / "api" / "analytics.py").read_text()))
    assert env_dbs == {"BESSCALC_LEADS_DB", "BESSCALC_ANALYTICS_DB"}
    for name in env_dbs:
        assert re.search(rf"{name}=/app/var/\S+\.db", dockerfile), name


# --- S12: SMTP TLS verifies the server certificate ----------------------------


@pytest.mark.parametrize("use_ssl", [False, True])
def test_s12_smtp_tls_verifies_certificates(monkeypatch, use_ssl):
    import smtplib
    import ssl

    from api.leads import LeadContact
    from api.notifications import send_lead_notification
    from api.tests.test_security import _summary

    contexts = []

    class FakeSMTP:
        def __init__(self, host, port, timeout, context=None):
            if context is not None:
                contexts.append(context)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def starttls(self, context=None):
            contexts.append(context)

        def login(self, user, password):
            pass

        def send_message(self, msg):
            pass

    monkeypatch.setenv("SMTP_HOST", "smtp.invalid")
    monkeypatch.setenv("SMTP_SSL", "1" if use_ssl else "0")
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(smtplib, "SMTP_SSL", FakeSMTP)
    send_lead_notification("leads@x.dk", 5, LeadContact(email="kunde@x.dk"), _summary())
    assert len(contexts) == 1
    assert contexts[0].verify_mode == ssl.CERT_REQUIRED and contexts[0].check_hostname


def test_s12_smtp_tls_verify_escape_hatch(monkeypatch):
    import ssl

    from api.notifications import smtp_tls_context

    monkeypatch.setenv("SMTP_TLS_VERIFY", "0")
    assert smtp_tls_context().verify_mode == ssl.CERT_NONE
