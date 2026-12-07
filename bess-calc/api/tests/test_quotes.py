"""Customer quotes ("Send tilbud"): creation, customer view, accept, admin."""

from __future__ import annotations

import sqlite3
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "engine" / "src"))

import api.installer as installer  # noqa: E402
import api.quotes as quotes  # noqa: E402
from api import tenant_config  # noqa: E402
from api.main import app  # noqa: E402

client = TestClient(app)

INSTALLER_KEY = "quote-installer-test-key"
SECRET = "quote-test-secret-0123456789"
LEADS_KEY = "test-demo-leads-key-0123456789"
TENANT = "quotedemo"
NOQUOTES = "advnoquotes"

ADVANCED = """
advanced_mode:
  enabled: true
  key_env: "BESSCALC_DEMO_INSTALLER_KEY"
"""
QUOTES_ON = """
quotes: true
quote_terms:
  - "Betaling: 30 % ved bestilling, resten ved aflevering."
"""


def body(**overrides) -> dict:
    data = {
        "customer_name": "Jens Hansen",
        "valid_until": (quotes._today() + timedelta(days=30)).isoformat(),
        "note": "Hej Jens\nVi kan installere i uge 12.",
        "price": {
            "excl_vat_dkk": 80000,
            "discount_dkk": 2000,
            "vat_dkk": 20000,
            "incl_vat_dkk": 100000,
        },
        "products": [
            {"name": "Standard 10 kWh", "detail": "10 kWh / 5 kW batteri inkl. installation"},
            {"name": "Solcelleanlæg", "detail": "6 kWp"},
        ],
        "calculation": {
            "inputs": {
                "annual_kwh": 4500,
                "battery_capacity_kwh": 10,
                "battery_power_kw": 5,
                "pv_kwp": 6,
                "price_area": "DK2",
                "strategy_label": "Prisoptimeret",
                "lifetime_years": 15,
            },
            "results": {
                "annual_savings_dkk_low": 3100,
                "annual_savings_dkk_high": 3900,
                "payback_years_low": 11.2,
                "payback_years_high": 13.5,
                "npv_dkk": 4200,
            },
            "reference_year": 2024,
        },
    }
    data.update(overrides)
    return data


@pytest.fixture(autouse=True)
def configured(tmp_path, monkeypatch):
    demo = (tenant_config.tenants_dir() / "demo.yaml").read_text(encoding="utf-8")
    tenants = tmp_path / "tenants"
    tenants.mkdir()
    (tenants / "demo.yaml").write_text(demo, encoding="utf-8")
    (tenants / f"{TENANT}.yaml").write_text(demo + ADVANCED + QUOTES_ON, encoding="utf-8")
    (tenants / f"{NOQUOTES}.yaml").write_text(demo + ADVANCED, encoding="utf-8")
    monkeypatch.setenv("BESSCALC_TENANTS_DIR", str(tenants))
    monkeypatch.setenv("BESSCALC_LEADS_DB", str(tmp_path / "leads.db"))
    monkeypatch.setenv(installer.SECRET_ENV, SECRET)
    monkeypatch.setenv("BESSCALC_DEMO_INSTALLER_KEY", INSTALLER_KEY)
    monkeypatch.setenv("BESSCALC_LEADS_KEY_DEMO", LEADS_KEY)
    tenant_config.load_tenant_config.cache_clear()
    installer.limiter.reset()
    yield tmp_path
    tenant_config.load_tenant_config.cache_clear()


def auth(tenant: str = TENANT) -> dict:
    resp = client.post(f"/api/v1/tenants/{tenant}/installer/verify", json={"key": INSTALLER_KEY})
    assert resp.status_code == 200, resp.text
    return {"X-Installer-Token": resp.json()["token"]}


def create(payload: dict | None = None, tenant: str = TENANT) -> dict:
    resp = client.post(
        f"/api/v1/tenants/{tenant}/quotes", json=payload or body(), headers=auth(tenant)
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def admin(tenant: str = TENANT) -> list[dict]:
    resp = client.get(f"/api/v1/tenants/{tenant}/quotes", headers={"X-Leads-Key": LEADS_KEY})
    assert resp.status_code == 200, resp.text
    return resp.json()


def insert_lead(db: Path, tenant: str, name: str) -> int:
    from api import leads

    leads._connect().close()  # create schema
    conn = sqlite3.connect(db)
    cur = conn.execute(
        "INSERT INTO leads (tenant_id, created_at, name, request_json, result_json) VALUES (?, ?, ?, '{}', '{}')",
        (tenant, "2026-01-01T00:00:00+00:00", name),
    )
    conn.commit()
    conn.close()
    return cur.lastrowid


# --- opt-in / auth -------------------------------------------------------------------


def test_catalog_flag_only_when_on():
    assert "quotes" not in client.get("/api/v1/tenants/demo/catalog").json()
    assert "quotes" not in client.get(f"/api/v1/tenants/{NOQUOTES}/catalog").json()
    assert client.get(f"/api/v1/tenants/{TENANT}/catalog").json()["quotes"] is True


def test_create_requires_installer_token():
    resp = client.post(f"/api/v1/tenants/{TENANT}/quotes", json=body())
    assert resp.status_code == 403
    resp = client.post(
        f"/api/v1/tenants/{TENANT}/quotes", json=body(), headers={"X-Installer-Token": "x.y"}
    )
    assert resp.status_code == 403


def test_create_forbidden_when_tenant_has_quotes_off():
    resp = client.post(f"/api/v1/tenants/{NOQUOTES}/quotes", json=body(), headers=auth(NOQUOTES))
    assert resp.status_code == 403
    assert "ikke aktiveret" in resp.json()["detail"]


def test_token_for_other_tenant_rejected():
    resp = client.post(f"/api/v1/tenants/{TENANT}/quotes", json=body(), headers=auth(NOQUOTES))
    assert resp.status_code == 403


# --- never accept/store installer-internal figures -------------------------------------


@pytest.mark.parametrize(
    "mutate",
    [
        lambda b: b.update(margin_dkk=20000),
        lambda b: b.update(cost_total_dkk=60000),
        lambda b: b["price"].update(cost_dkk=60000),
        lambda b: b["price"].update(margin_pct=25),
        lambda b: b["products"][0].update(cost_dkk=30000),
        lambda b: b["calculation"]["inputs"].update(purchase_price_dkk=1),
    ],
)
def test_internal_fields_are_rejected(mutate):
    payload = body()
    mutate(payload)
    resp = client.post(f"/api/v1/tenants/{TENANT}/quotes", json=payload, headers=auth())
    assert resp.status_code == 422


@pytest.mark.parametrize(
    "overrides",
    [
        {"valid_until": (quotes._today() - timedelta(days=2)).isoformat()},
        {"valid_until": (quotes._today() + timedelta(days=400)).isoformat()},
        {"price": {"excl_vat_dkk": 80000, "vat_dkk": 20000, "incl_vat_dkk": 90000}},
        {"products": []},
        {"customer_name": "Jens\u0007"},
        {"lead_id": 999},
    ],
)
def test_invalid_quotes_422(overrides):
    resp = client.post(f"/api/v1/tenants/{TENANT}/quotes", json=body(**overrides), headers=auth())
    assert resp.status_code == 422, resp.text


def test_lead_of_other_tenant_cannot_be_linked(configured):
    other = insert_lead(configured / "leads.db", "demo", "Fremmed")
    resp = client.post(f"/api/v1/tenants/{TENANT}/quotes", json=body(lead_id=other), headers=auth())
    assert resp.status_code == 422


# --- full flow ------------------------------------------------------------------------


def test_full_flow_sent_opened_accepted(configured):
    lead_id = insert_lead(configured / "leads.db", TENANT, "Jens Hansen")
    created = create(body(lead_id=lead_id))
    token = created["token"]
    assert created["path"] == f"/tilbud/{token}"
    assert len(token) >= 40

    rows = admin()
    assert rows[0]["status"] == "sent" and rows[0]["status_label"] == "Sendt"
    assert rows[0]["lead_id"] == lead_id and rows[0]["lead_name"] == "Jens Hansen"
    assert rows[0]["price_incl_vat_dkk"] == 100000

    page = client.get(created["path"])
    assert page.status_code == 200
    assert page.headers["content-type"].startswith("text/html")
    assert page.headers["cache-control"] == "no-store"
    assert page.headers["x-frame-options"] == "DENY"
    assert page.headers["referrer-policy"] == "no-referrer"
    assert "Accepter tilbud" in page.text and "Stil et spørgsmål" in page.text

    view = client.get(f"/api/v1/quotes/{token}")
    assert view.status_code == 200
    assert view.headers["cache-control"] == "no-store"
    data = view.json()
    assert data["status"] == "opened" and data["can_accept"] is True
    assert data["price"]["incl_vat_dkk"] == 100000
    assert data["note"].startswith("Hej Jens\n")
    assert data["installer"]["name"] == "Demo Energi ApS"
    assert "Betaling: 30 % ved bestilling, resten ved aflevering." in data["terms"]
    assert "ikke en underskrevet kontrakt" in data["disclaimer"]
    assert "lead_id" not in data and "tenant_id" not in data
    text = view.text.lower()
    for word in ("cost", "margin", "avance", "kostpris", "dækningsgrad"):
        assert word not in text
    assert admin()[0]["status"] == "opened"

    assert client.post(f"/api/v1/quotes/{token}/accept", json={"name": "Jens"}).status_code == 422
    assert (
        client.post(
            f"/api/v1/quotes/{token}/accept", json={"name": "Jens", "confirm": False}
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/api/v1/quotes/{token}/accept", json={"name": "  ", "confirm": True}
        ).status_code
        == 422
    )
    accepted = client.post(
        f"/api/v1/quotes/{token}/accept", json={"name": "Jens Hansen", "confirm": True}
    )
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["status"] == "accepted"
    assert accepted.json()["acceptance"]["name"] == "Jens Hansen"
    again = client.post(f"/api/v1/quotes/{token}/accept", json={"name": "X", "confirm": True})
    assert again.status_code == 409

    row = admin()[0]
    assert row["status"] == "accepted" and row["accepted_name"] == "Jens Hansen"
    # Opening an accepted quote keeps it accepted.
    assert client.get(f"/api/v1/quotes/{token}").json()["status"] == "accepted"


def test_token_is_not_stored_in_plain_text(configured):
    token = create()["token"]
    conn = sqlite3.connect(configured / "leads.db")
    dump = "\n".join(conn.iterdump())
    conn.close()
    assert token not in dump


def test_expired_quote_cannot_be_accepted(monkeypatch):
    created = create(body(valid_until=quotes._today().isoformat()))
    token = created["token"]
    tomorrow = quotes._today() + timedelta(days=1)
    monkeypatch.setattr(quotes, "_today", lambda: tomorrow)
    view = client.get(f"/api/v1/quotes/{token}").json()
    assert view["status"] == "expired" and view["can_accept"] is False
    assert view["status_label"] == "Udløbet"
    resp = client.post(f"/api/v1/quotes/{token}/accept", json={"name": "Jens", "confirm": True})
    assert resp.status_code == 410
    assert "udløbet" in resp.json()["detail"]
    assert admin()[0]["status"] == "expired"


def test_valid_until_day_is_inclusive():
    token = create(body(valid_until=quotes._today().isoformat()))["token"]
    resp = client.post(f"/api/v1/quotes/{token}/accept", json={"name": "Jens", "confirm": True})
    assert resp.status_code == 200


def test_question_is_stored_for_admin():
    token = create()["token"]
    resp = client.post(
        f"/api/v1/quotes/{token}/question",
        json={
            "name": "Jens",
            "contact": "jens@example.dk",
            "message": "Kan I også montere en lader?\nMvh",
        },
    )
    assert resp.status_code == 201
    assert (
        client.post(
            f"/api/v1/quotes/{token}/question", json={"contact": "x@y.dk", "message": ""}
        ).status_code
        == 422
    )
    q = admin()[0]["questions"]
    assert len(q) == 1 and q[0]["message"].startswith("Kan I også")
    # Asking a question does not change the status.
    assert admin()[0]["status"] == "sent"


def test_unknown_and_malformed_tokens_404():
    assert client.get("/api/v1/quotes/" + "A" * 43).status_code == 404
    assert client.get("/api/v1/quotes/short").status_code == 404
    assert (
        client.post(
            "/api/v1/quotes/" + "A" * 43 + "/accept", json={"name": "a", "confirm": True}
        ).status_code
        == 404
    )


def test_quotes_vanish_when_tenant_turns_feature_off(configured):
    token = create()["token"]
    path = configured / "tenants" / f"{TENANT}.yaml"
    path.write_text(
        path.read_text(encoding="utf-8").replace("quotes: true", "quotes: false"), encoding="utf-8"
    )
    tenant_config.load_tenant_config.cache_clear()
    assert client.get(f"/api/v1/quotes/{token}").status_code == 404


def test_admin_list_requires_leads_key():
    create()
    assert client.get(f"/api/v1/tenants/{TENANT}/quotes").status_code == 403
    assert (
        client.get(
            f"/api/v1/tenants/{TENANT}/quotes", headers={"X-Leads-Key": "wrong-key-000000000"}
        ).status_code
        == 403
    )
    assert admin("demo") == []  # tenant with quotes off: nothing listed


def test_admin_list_is_tenant_scoped():
    create()
    assert admin("demo") == []
    assert [r["customer_name"] for r in admin()] == ["Jens Hansen"]


def test_status_helper():
    today = date(2026, 6, 1)
    assert quotes.status_of(today, None, None, today) == "sent"
    assert quotes.status_of(today, "x", None, today) == "opened"
    assert quotes.status_of(today, "x", None, today + timedelta(days=1)) == "expired"
    assert quotes.status_of(today, "x", "y", today + timedelta(days=9)) == "accepted"


def test_admin_assets_served():
    js = client.get("/admin/quotes.js")
    assert js.status_code == 200
    assert "quotes-section" in js.text
    page = client.get("/admin")
    assert 'id="quotes-section"' in page.text and "/admin/quotes.js" in page.text
