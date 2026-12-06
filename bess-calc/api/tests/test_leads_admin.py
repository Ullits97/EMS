"""Installer leads inbox: PATCH status/note, CSV export, schema migration
of pre-existing DBs, and the /admin page. Same isolation as test_leads.py."""

import csv
import io
import json
import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from api import leads as leads_mod  # noqa: E402
from api.main import app  # noqa: E402
from api.tests.test_leads import DEMO_LEADS_KEY, VALID_BODY  # noqa: E402

client = TestClient(app)
AUTH = {"X-Leads-Key": DEMO_LEADS_KEY}


@pytest.fixture(autouse=True)
def isolated_env(tmp_path, monkeypatch):
    monkeypatch.setenv("BESSCALC_LEADS_DB", str(tmp_path / "leads.db"))
    monkeypatch.delenv("SMTP_HOST", raising=False)
    monkeypatch.setenv("BESSCALC_LEADS_KEY_DEMO", DEMO_LEADS_KEY)


@pytest.fixture(scope="module")
def sim_result() -> dict:
    resp = client.post("/api/v1/simulate", json=VALID_BODY)
    assert resp.status_code == 200
    return resp.json()


def _create(sim_result, **contact) -> int:
    body = {"contact": contact or {"name": "Jens"}, "request": sim_result["input_echo"], "result": sim_result}
    resp = client.post("/api/v1/tenants/demo/leads", json=body)
    assert resp.status_code == 200
    return resp.json()["id"]


def _create_for_other_tenant(sim_result, name: str) -> int:
    payload = leads_mod.LeadCreate.model_validate(
        {"contact": {"name": name}, "request": sim_result["input_echo"], "result": sim_result}
    )
    lead_id, _ = leads_mod.create_lead("other-tenant", payload)
    return lead_id


# --- auth ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "method,path,body",
    [
        ("PATCH", "/api/v1/tenants/demo/leads/1", {"status": "won"}),
        ("GET", "/api/v1/tenants/demo/leads.csv", None),
    ],
)
@pytest.mark.parametrize("headers", [{}, {"X-Leads-Key": "wrong"}])
def test_new_endpoints_require_key(method, path, body, headers):
    resp = client.request(method, path, json=body, headers=headers)
    assert resp.status_code == 403


def test_new_endpoints_unknown_tenant_404():
    assert client.patch("/api/v1/tenants/ghost/leads/1", json={"status": "won"}, headers=AUTH).status_code == 404
    assert client.get("/api/v1/tenants/ghost/leads.csv", headers=AUTH).status_code == 404


# --- PATCH ------------------------------------------------------------------------


def test_new_lead_defaults_to_status_new(sim_result):
    _create(sim_result)
    lead = client.get("/api/v1/tenants/demo/leads", headers=AUTH).json()[0]
    assert lead["status"] == "new"
    assert lead["note"] == ""
    assert lead["updated_at"] is None


def test_patch_updates_status_and_note(sim_result):
    lead_id = _create(sim_result)
    resp = client.patch(
        f"/api/v1/tenants/demo/leads/{lead_id}",
        json={"status": "offer_sent", "note": "Ringet op, sender tilbud fredag"},
        headers=AUTH,
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "offer_sent"
    assert data["note"] == "Ringet op, sender tilbud fredag"
    assert data["updated_at"]

    # Partial update keeps the other field.
    resp = client.patch(f"/api/v1/tenants/demo/leads/{lead_id}", json={"status": "won"}, headers=AUTH)
    assert resp.status_code == 200
    assert resp.json()["note"] == "Ringet op, sender tilbud fredag"
    listed = client.get("/api/v1/tenants/demo/leads", headers=AUTH).json()
    assert listed[0]["status"] == "won"


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"status": "maybe"},
        {"status": None, "note": None},
        {"note": "x" * (leads_mod.NOTE_MAX_LEN + 1)},
        {"status": "won", "name": "hacker"},  # unknown field
        {"note": 123},
    ],
)
def test_patch_validation_422(sim_result, body):
    lead_id = _create(sim_result)
    resp = client.patch(f"/api/v1/tenants/demo/leads/{lead_id}", json=body, headers=AUTH)
    assert resp.status_code == 422


def test_patch_unknown_lead_404(sim_result):
    _create(sim_result)
    resp = client.patch("/api/v1/tenants/demo/leads/99999", json={"status": "won"}, headers=AUTH)
    assert resp.status_code == 404
    resp = client.patch("/api/v1/tenants/demo/leads/abc", json={"status": "won"}, headers=AUTH)
    assert resp.status_code == 422


def test_patch_cannot_touch_other_tenants_lead(sim_result):
    other_id = _create_for_other_tenant(sim_result, "Anden")
    resp = client.patch(f"/api/v1/tenants/demo/leads/{other_id}", json={"status": "lost"}, headers=AUTH)
    assert resp.status_code == 404


# --- migration --------------------------------------------------------------------


def test_migration_upgrades_legacy_db(tmp_path, monkeypatch, sim_result):
    """A DB created with the original (pre-status) schema keeps its rows and
    gains status/note/updated_at with defaults."""
    db = tmp_path / "legacy.db"
    monkeypatch.setenv("BESSCALC_LEADS_DB", str(db))
    conn = sqlite3.connect(db)
    conn.execute(
        """CREATE TABLE leads (
            id INTEGER PRIMARY KEY AUTOINCREMENT, tenant_id TEXT NOT NULL,
            created_at TEXT NOT NULL, name TEXT, phone TEXT, email TEXT,
            request_json TEXT NOT NULL, result_json TEXT NOT NULL)"""
    )
    conn.execute(
        "INSERT INTO leads (tenant_id, created_at, name, phone, email, request_json, result_json)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            "demo",
            "2026-01-02T10:00:00+00:00",
            "Gammel Lead",
            None,
            None,
            json.dumps(sim_result["input_echo"]),
            json.dumps(sim_result),
        ),
    )
    conn.commit()
    conn.close()

    listed = client.get("/api/v1/tenants/demo/leads", headers=AUTH).json()
    assert [lead["name"] for lead in listed] == ["Gammel Lead"]
    assert listed[0]["status"] == "new" and listed[0]["note"] == ""

    conn = sqlite3.connect(db)
    cols = {row[1] for row in conn.execute("PRAGMA table_info(leads)")}
    conn.close()
    assert {"status", "note", "updated_at"} <= cols

    resp = client.patch(
        f"/api/v1/tenants/demo/leads/{listed[0]['id']}", json={"status": "contacted"}, headers=AUTH
    )
    assert resp.status_code == 200
    # Idempotent: reconnecting doesn't fail or re-add columns.
    leads_mod._connect().close()
    leads_mod._connect().close()


# --- CSV ---------------------------------------------------------------------------


def _parse_csv(resp):
    raw = resp.content
    assert raw.startswith(b"\xef\xbb\xbf"), "UTF-8 BOM required for Excel"
    return list(csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""), delimiter=";"))


def test_csv_export_format(sim_result):
    lead_id = _create(sim_result, name="Søren Ærø", phone="12345678", email="s@example.dk")
    client.patch(
        f"/api/v1/tenants/demo/leads/{lead_id}", json={"status": "offer_sent", "note": "a; b\nc"}, headers=AUTH
    )
    resp = client.get("/api/v1/tenants/demo/leads.csv", headers=AUTH)
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/csv")
    assert "attachment" in resp.headers["content-disposition"]
    assert b"\r\n" in resp.content
    rows = _parse_csv(resp)
    header, row = rows[0], rows[1]
    assert header == list(leads_mod.CSV_HEADER)
    rec = dict(zip(header, row))
    assert rec["Navn"] == "Søren Ærø"
    assert rec["Status"] == "Tilbud sendt"
    assert rec["Note"] == "a; b\nc"  # separator + newline survive quoting
    assert rec["Forbrug (kWh/år)"] == "5500"
    assert rec["Solceller (kWp)"] == "6,0"  # Danish decimal comma


@pytest.mark.parametrize(
    "evil", ['=HYPERLINK("http://x")', "+45 1234", "-2+3", "@SUM(A1)", "\tfoo", "\r=1"]
)
def test_csv_formula_injection_escaped(sim_result, evil):
    # The public POST endpoint rejects most of these values outright (contact
    # validation from the API hardening), so insert directly to prove the
    # CSV export escapes whatever is in the DB (e.g. legacy rows).
    payload = leads_mod.LeadCreate.model_construct(
        contact=leads_mod.LeadContact.model_construct(name=evil, phone=None, email=evil),
        request=leads_mod.SimulationRequest.model_validate(sim_result["input_echo"]),
        result=leads_mod.SimulationResult.model_validate(sim_result),
    )
    lead_id, _ = leads_mod.create_lead("demo", payload)
    client.patch(f"/api/v1/tenants/demo/leads/{lead_id}", json={"note": evil}, headers=AUTH)
    rows = _parse_csv(client.get("/api/v1/tenants/demo/leads.csv", headers=AUTH))
    rec = dict(zip(rows[0], rows[1]))
    for col in ("Navn", "E-mail", "Note"):
        assert rec[col] == "'" + evil


def test_csv_safe_text_leaves_normal_text():
    assert leads_mod.csv_safe_text("Jens") == "Jens"
    assert leads_mod.csv_safe_text(None) == ""
    assert leads_mod.csv_safe_text("a=b") == "a=b"


def test_csv_negative_npv_stays_numeric():
    lead = SimpleNamespace(
        id=1, created_at="x", name="n", phone=None, email=None, annual_kwh=4000.0, pv_kwp=None,
        battery_name="B", annual_savings_dkk_low=1.0, annual_savings_dkk_high=2.0,
        payback_years_low=None, payback_years_high=None, npv_dkk=-1234.4, status="new", note="",
    )
    text = leads_mod.leads_to_csv([lead]).lstrip("﻿")
    rows = list(csv.reader(io.StringIO(text, newline=""), delimiter=";"))
    assert dict(zip(rows[0], rows[1]))["Nutidsværdi (kr.)"] == "-1234"


def test_csv_tenant_isolation(sim_result):
    _create_for_other_tenant(sim_result, "Anden Tenant")
    _create(sim_result, name="Min Lead")
    rows = _parse_csv(client.get("/api/v1/tenants/demo/leads.csv", headers=AUTH))
    assert [r[2] for r in rows[1:]] == ["Min Lead"]


# --- admin page ---------------------------------------------------------------------


def test_admin_page_served():
    resp = client.get("/admin")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/html")
    assert resp.headers["x-frame-options"] == "DENY"
    assert "Leads-indbakke" in resp.text
    assert "localStorage" not in resp.text  # key must live in sessionStorage only
