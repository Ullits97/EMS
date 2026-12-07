"""GDPR feature tests: consent enforcement + storage, catalog projection,
data-subject export/erase endpoints, retention purge (function + CLI) and
the additive DB migration. DB isolated per test; tenants come from a tmp
dir so demo.yaml stays untouched."""

import json
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import api.main as main  # noqa: E402
from api import gdpr, tenant_config  # noqa: E402
from api.leads import LeadContact, LeadCreate, create_lead  # noqa: E402
from tools import purge_leads  # noqa: E402

client = TestClient(main.app)

KEY = "gdpr-test-key-0123456789"  # min. 16 chars (combined's LeadsConfig)
KEY_ENV = "BESSCALC_LEADS_KEY_GDPR_TEST"
SIM_BODY = {
    "tenant_id": "demo",
    "request": {
        "battery": {
            "name": "Standard 10 kWh",
            "capacity_kwh": 10,
            "power_kw": 5,
            "roundtrip_efficiency": 0.92,
            "depth_of_discharge": 0.9,
            "price_dkk_installed": 52000,
        },
        "consumption": {"annual_kwh": 5000, "profile": "base"},
        "site": {"price_area": "DK1", "dso": "n1"},
    },
}


@pytest.fixture(scope="module")
def sim_result() -> dict:
    resp = client.post("/api/v1/simulate", json=SIM_BODY)
    assert resp.status_code == 200
    return resp.json()


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("BESSCALC_LEADS_DB", str(tmp_path / "leads.db"))
    monkeypatch.delenv("SMTP_HOST", raising=False)

    monkeypatch.setenv(KEY_ENV, KEY)
    demo = yaml.safe_load((tenant_config.TENANTS_DIR / "demo.yaml").read_text(encoding="utf-8"))
    tenants = tmp_path / "tenants"
    tenants.mkdir()

    def write(name: str, extra: dict) -> None:
        cfg = {**demo, **extra}
        cfg["leads"] = {"api_key_env": KEY_ENV}
        (tenants / f"{name}.yaml").write_text(yaml.safe_dump(cfg), encoding="utf-8")

    write("plain", {})
    write("strict", {
        "privacy_policy_url": "https://example.dk/privatliv",
        "gdpr": {"require_consent": True, "retention_days": 365},
    })
    write("other", {"gdpr": {"retention_days": 30}})
    monkeypatch.setenv("BESSCALC_TENANTS_DIR", str(tenants))
    tenant_config.load_tenant_config.cache_clear()
    main.app.state.limiter.reset()
    yield tenants
    tenant_config.load_tenant_config.cache_clear()
    main.app.state.limiter.reset()


def _lead(sim_result: dict, consent: dict | None = None, **contact) -> dict:
    body = {
        "contact": contact or {"name": "Jens Hansen", "email": "jens@example.dk"},
        "request": sim_result["input_echo"],
        "result": sim_result,
    }
    if consent is not None:
        body["consent"] = consent
    return body


def _row(lead_id: int) -> dict:
    conn = gdpr.connect()
    conn.row_factory = sqlite3.Row
    try:
        return dict(conn.execute("SELECT * FROM leads WHERE id = ?", (lead_id,)).fetchone())
    finally:
        conn.close()


# --- catalog -------------------------------------------------------------------


def test_catalog_without_gdpr_config_has_no_gdpr_key():
    body = client.get("/api/v1/tenants/plain/catalog").json()
    assert "gdpr" not in body


def test_demo_catalog_unchanged(monkeypatch):
    monkeypatch.setenv("BESSCALC_TENANTS_DIR", str(tenant_config.TENANTS_DIR))
    tenant_config.load_tenant_config.cache_clear()
    body = client.get("/api/v1/tenants/demo/catalog").json()
    assert "gdpr" not in body and "leads_enabled" in body


def test_catalog_exposes_public_gdpr_only():
    g = client.get("/api/v1/tenants/strict/catalog").json()["gdpr"]
    assert g == {
        "consent_required": True,
        "privacy_policy_url": "https://example.dk/privatliv",
        "consent_text_version": gdpr.CONSENT_TEXT_VERSION,
    }
    other = client.get("/api/v1/tenants/other/catalog").json()["gdpr"]
    assert other["consent_required"] is False and other["privacy_policy_url"] is None


# --- consent on submit -----------------------------------------------------------


def test_no_consent_ok_when_not_required(sim_result):
    resp = client.post("/api/v1/tenants/plain/leads", json=_lead(sim_result))
    assert resp.status_code == 200
    row = _row(resp.json()["id"])
    assert row["consent_at"] is None and row["consent_text_version"] is None


@pytest.mark.parametrize("consent", [None, {"given": False}, {}])
def test_required_consent_missing_is_422(sim_result, consent):
    resp = client.post("/api/v1/tenants/strict/leads", json=_lead(sim_result, consent))
    assert resp.status_code == 422
    assert "Samtykke" in resp.json()["detail"]


def test_required_consent_given_stores_timestamp_and_version(sim_result):
    before = datetime.now(timezone.utc)
    resp = client.post(
        "/api/v1/tenants/strict/leads",
        json=_lead(sim_result, {"given": True, "text_version": "da-2026-12-v1"}),
    )
    assert resp.status_code == 200
    row = _row(resp.json()["id"])
    assert row["consent_text_version"] == "da-2026-12-v1"
    assert datetime.fromisoformat(row["consent_at"]) >= before


def test_consent_stored_even_when_not_required(sim_result):
    resp = client.post("/api/v1/tenants/plain/leads", json=_lead(sim_result, {"given": True}))
    assert _row(resp.json()["id"])["consent_text_version"] == gdpr.CONSENT_TEXT_VERSION


def test_bad_consent_version_rejected(sim_result):
    resp = client.post(
        "/api/v1/tenants/plain/leads",
        json=_lead(sim_result, {"given": True, "text_version": "<script>"}),
    )
    assert resp.status_code == 422


# --- export / erase ---------------------------------------------------------------


def _create(sim_result, tenant="strict") -> int:
    resp = client.post(
        f"/api/v1/tenants/{tenant}/leads", json=_lead(sim_result, {"given": True})
    )
    assert resp.status_code == 200
    return resp.json()["id"]


@pytest.mark.parametrize("method,suffix", [("get", "/export"), ("delete", "")])
def test_rights_endpoints_require_key(sim_result, method, suffix):
    lead_id = _create(sim_result)
    url = f"/api/v1/tenants/strict/leads/{lead_id}{suffix}"
    assert getattr(client, method)(url).status_code == 403
    assert getattr(client, method)(url, headers={"X-Leads-Key": "nope"}).status_code == 403
    assert getattr(client, method)(
        f"/api/v1/tenants/ghost/leads/{lead_id}{suffix}", headers={"X-Leads-Key": KEY}
    ).status_code == 404


def test_export_returns_all_data(sim_result):
    lead_id = _create(sim_result)
    resp = client.get(f"/api/v1/tenants/strict/leads/{lead_id}/export", headers={"X-Leads-Key": KEY})
    assert resp.status_code == 200
    data = resp.json()
    assert data["id"] == lead_id and data["tenant_id"] == "strict"
    assert data["contact"] == {"name": "Jens Hansen", "phone": None, "email": "jens@example.dk"}
    assert data["consent"]["text_version"] == gdpr.CONSENT_TEXT_VERSION
    assert data["consent"]["consent_at"]
    assert data["request"]["battery"]["name"] == "Standard 10 kWh"
    assert "strategies" in data["result"]
    assert data["anonymised_at"] is None


def test_export_is_tenant_scoped(sim_result):
    lead_id = _create(sim_result, tenant="strict")
    resp = client.get(f"/api/v1/tenants/other/leads/{lead_id}/export", headers={"X-Leads-Key": KEY})
    assert resp.status_code == 404
    resp = client.delete(f"/api/v1/tenants/other/leads/{lead_id}", headers={"X-Leads-Key": KEY})
    assert resp.status_code == 404
    assert _row(lead_id)["name"] == "Jens Hansen"


def test_delete_removes_lead(sim_result):
    lead_id = _create(sim_result)
    url = f"/api/v1/tenants/strict/leads/{lead_id}"
    resp = client.delete(url, headers={"X-Leads-Key": KEY})
    assert resp.status_code == 200 and resp.json()["mode"] == "delete"
    assert client.get(url + "/export", headers={"X-Leads-Key": KEY}).status_code == 404
    assert client.delete(url, headers={"X-Leads-Key": KEY}).status_code == 404
    listed = client.get("/api/v1/tenants/strict/leads", headers={"X-Leads-Key": KEY}).json()
    assert all(lead["id"] != lead_id for lead in listed)


def test_anonymise_keeps_numbers(sim_result):
    lead_id = _create(sim_result)
    resp = client.delete(
        f"/api/v1/tenants/strict/leads/{lead_id}?mode=anonymise", headers={"X-Leads-Key": KEY}
    )
    assert resp.status_code == 200
    data = client.get(
        f"/api/v1/tenants/strict/leads/{lead_id}/export", headers={"X-Leads-Key": KEY}
    ).json()
    assert data["contact"] == {"name": None, "phone": None, "email": None}
    assert data["anonymised_at"]
    listed = client.get("/api/v1/tenants/strict/leads", headers={"X-Leads-Key": KEY}).json()
    lead = next(lead for lead in listed if lead["id"] == lead_id)
    assert lead["npv_dkk"] == pytest.approx(sim_result["strategies"]["price_optimized"]["npv_dkk"])


def test_bad_erase_mode_422(sim_result):
    lead_id = _create(sim_result)
    resp = client.delete(
        f"/api/v1/tenants/strict/leads/{lead_id}?mode=shred", headers={"X-Leads-Key": KEY}
    )
    assert resp.status_code == 422


# --- retention ------------------------------------------------------------------


def _backdate(lead_id: int, days: int) -> None:
    ts = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    conn = gdpr.connect()
    try:
        conn.execute("UPDATE leads SET created_at = ? WHERE id = ?", (ts, lead_id))
        conn.commit()
    finally:
        conn.close()


def test_purge_anonymises_only_expired_and_is_idempotent(sim_result):
    old, new = _create(sim_result), _create(sim_result)
    other_tenant_old = _create(sim_result, tenant="other")
    _backdate(old, 400)
    _backdate(other_tenant_old, 400)

    dry = gdpr.purge_expired_leads("strict", 365, dry_run=True)
    assert dry.affected_ids == [old]
    assert _row(old)["name"] == "Jens Hansen"  # dry run changed nothing

    report = gdpr.purge_expired_leads("strict", 365)
    assert report.affected_ids == [old]
    row = _row(old)
    assert row["name"] is None and row["email"] is None and row["anonymised_at"]
    assert json.loads(row["result_json"])["strategies"]  # numbers kept
    assert _row(new)["name"] == "Jens Hansen"
    assert _row(other_tenant_old)["name"] == "Jens Hansen"  # other tenant untouched

    assert gdpr.purge_expired_leads("strict", 365).affected_ids == []  # idempotent


def test_purge_delete_mode(sim_result):
    old = _create(sim_result)
    _backdate(old, 400)
    assert gdpr.purge_expired_leads("strict", 365, mode="delete").affected_ids == [old]
    assert gdpr.export_lead("strict", old) is None
    assert gdpr.purge_expired_leads("strict", 365, mode="delete").affected_ids == []


def test_purge_rejects_bad_retention():
    with pytest.raises(ValueError):
        gdpr.purge_expired_leads("strict", 0)


def test_purge_cli(sim_result, isolated, capsys):
    old_strict, old_other, recent_other = (
        _create(sim_result),
        _create(sim_result, tenant="other"),
        _create(sim_result, tenant="other"),
    )
    _backdate(old_strict, 400)
    _backdate(old_other, 40)
    _backdate(recent_other, 10)

    assert purge_leads.main(["--tenants-dir", str(isolated), "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "plain: no gdpr.retention_days, skipped" in out
    assert "strict: would anonymise 1 lead(s)" in out
    assert "other: would anonymise 1 lead(s)" in out
    assert _row(old_other)["name"] == "Jens Hansen"

    purge_leads.main(["--tenants-dir", str(isolated)])
    assert _row(old_strict)["name"] is None
    assert _row(old_other)["name"] is None
    assert _row(recent_other)["name"] == "Jens Hansen"
    capsys.readouterr()

    purge_leads.main(["--tenants-dir", str(isolated)])
    assert "total: 0" in capsys.readouterr().out

    # explicit override for a tenant without a policy
    plain_old = _create(sim_result, tenant="plain")
    _backdate(plain_old, 5)
    purge_leads.main(
        ["--tenants-dir", str(isolated), "--tenant", "plain", "--retention-days", "2", "--delete"]
    )
    assert gdpr.export_lead("plain", plain_old) is None


# --- migration ------------------------------------------------------------------


def test_migration_on_legacy_db(tmp_path, monkeypatch, sim_result):
    db = tmp_path / "legacy.db"
    monkeypatch.setenv("BESSCALC_LEADS_DB", str(db))
    conn = sqlite3.connect(db)
    conn.execute(
        """CREATE TABLE leads (id INTEGER PRIMARY KEY AUTOINCREMENT, tenant_id TEXT NOT NULL,
        created_at TEXT NOT NULL, name TEXT, phone TEXT, email TEXT,
        request_json TEXT NOT NULL, result_json TEXT NOT NULL)"""
    )
    conn.execute(
        "INSERT INTO leads (tenant_id, created_at, name, phone, email, request_json, result_json)"
        " VALUES ('strict', '2020-01-01T00:00:00+00:00', 'Gammel', NULL, NULL, ?, ?)",
        (json.dumps(sim_result["input_echo"]), json.dumps(sim_result)),
    )
    conn.commit()
    conn.close()

    for _ in range(2):  # idempotent
        gdpr.connect().close()
    cols = {r[1] for r in sqlite3.connect(db).execute("PRAGMA table_info(leads)")}
    assert {"consent_at", "consent_text_version", "anonymised_at"} <= cols

    data = gdpr.export_lead("strict", 1)
    assert data["contact"]["name"] == "Gammel" and data["consent"]["consent_at"] is None
    assert gdpr.purge_expired_leads("strict", 365).affected_ids == [1]


def test_anonymise_clears_note_column_when_present(sim_result):
    lead_id, _ = create_lead(
        "strict",
        LeadCreate(
            contact=LeadContact(name="X"),
            request=sim_result["input_echo"],
            result=sim_result,
        ),
    )
    conn = gdpr.connect()  # combined's leads schema already has `note`
    conn.execute("UPDATE leads SET note = 'ring efter kl. 16' WHERE id = ?", (lead_id,))
    conn.commit()
    conn.close()
    assert gdpr.erase_lead("strict", lead_id, "anonymise")
    row = _row(lead_id)
    assert row["note"] == "" and row["name"] is None
