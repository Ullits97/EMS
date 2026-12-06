"""Lead capture: SQLite persistence for opt-in customer contact requests.

First persistence layer in the project (deliberate PoC-stage exception to
SPEC.md §13's "no database" MVP non-goal) — a lead is only ever created when
a customer explicitly submits contact info from the widget's result screen,
never as a side effect of `/simulate`.

DB path is overridable via BESSCALC_LEADS_DB (mirrors the existing
BESSCALC_DATA_DIR convention in besscalc/data.py), read at call time (not
import time) so tests can isolate a temp DB per run.
"""

from __future__ import annotations

import csv
import io
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal, get_args

from besscalc.models import SimulationRequest, SimulationResult
from pydantic import BaseModel, ConfigDict, Field, model_validator

_DEFAULT_DB_PATH = Path(__file__).parent.parent / "data" / "leads.db"


def _db_path() -> Path:
    override = os.environ.get("BESSCALC_LEADS_DB")
    return Path(override) if override else _DEFAULT_DB_PATH


def _connect() -> sqlite3.Connection:
    path = _db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS leads (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            tenant_id TEXT NOT NULL,
            created_at TEXT NOT NULL,
            name TEXT,
            phone TEXT,
            email TEXT,
            request_json TEXT NOT NULL,
            result_json TEXT NOT NULL
        )
        """
    )
    _migrate(conn)
    return conn


LeadStatus = Literal["new", "contacted", "offer_sent", "won", "lost"]
LEAD_STATUSES: tuple[str, ...] = get_args(LeadStatus)
NOTE_MAX_LEN = 4000

# Columns added after the original schema. Each entry is applied with
# ALTER TABLE ... ADD COLUMN only if missing, so DBs created by older
# versions keep working (existing rows get the DEFAULT). Append-only: never
# reorder or remove entries.
_MIGRATION_COLUMNS: tuple[tuple[str, str], ...] = (
    ("status", "TEXT NOT NULL DEFAULT 'new'"),
    ("note", "TEXT NOT NULL DEFAULT ''"),
    ("updated_at", "TEXT"),
)


def _migrate(conn: sqlite3.Connection) -> None:
    existing = {row[1] for row in conn.execute("PRAGMA table_info(leads)")}
    added = False
    for name, ddl in _MIGRATION_COLUMNS:
        if name not in existing:
            try:
                conn.execute(f"ALTER TABLE leads ADD COLUMN {name} {ddl}")
                added = True
            except sqlite3.OperationalError as exc:
                # Another process migrated concurrently — harmless.
                if "duplicate column" not in str(exc).lower():
                    raise
    if added:
        conn.commit()


class LeadContact(BaseModel):
    name: str | None = None
    phone: str | None = None
    email: str | None = None

    def has_any(self) -> bool:
        return bool(self.name or self.phone or self.email)


class LeadCreate(BaseModel):
    contact: LeadContact
    request: SimulationRequest
    result: SimulationResult


class LeadSummary(BaseModel):
    id: int
    created_at: str
    name: str | None
    phone: str | None
    email: str | None
    annual_kwh: float
    battery_name: str
    pv_kwp: float | None
    annual_savings_dkk_low: float
    annual_savings_dkk_high: float
    npv_dkk: float
    payback_years_low: float | None
    payback_years_high: float | None
    # Installer workflow (added by migration; defaults for older rows).
    status: LeadStatus = "new"
    note: str = ""
    updated_at: str | None = None
    # Extra context for the admin detail panel.
    battery_capacity_kwh: float | None = None
    battery_price_dkk: float | None = None
    price_area: str | None = None
    consumption_profile: str | None = None


class LeadUpdate(BaseModel):
    """PATCH body: any subset of status/note, at least one present."""

    model_config = ConfigDict(extra="forbid")

    status: LeadStatus | None = None
    note: str | None = Field(default=None, max_length=NOTE_MAX_LEN)

    @model_validator(mode="after")
    def _at_least_one(self) -> "LeadUpdate":
        if self.status is None and self.note is None:
            raise ValueError("Angiv mindst ét af felterne status eller note")
        return self


def _summarize(
    lead_id: int,
    created_at: str,
    contact: LeadContact,
    request: SimulationRequest,
    result: SimulationResult,
    status: str = "new",
    note: str = "",
    updated_at: str | None = None,
) -> LeadSummary:
    strategy = result.strategies["price_optimized"]
    return LeadSummary(
        status=status if status in LEAD_STATUSES else "new",
        note=note or "",
        updated_at=updated_at,
        battery_capacity_kwh=request.battery.capacity_kwh,
        battery_price_dkk=request.battery.price_dkk_installed,
        price_area=request.site.price_area,
        consumption_profile=request.consumption.profile,
        id=lead_id,
        created_at=created_at,
        name=contact.name,
        phone=contact.phone,
        email=contact.email,
        annual_kwh=request.consumption.annual_kwh,
        battery_name=request.battery.name,
        pv_kwp=request.pv.kwp if request.pv else None,
        annual_savings_dkk_low=strategy.annual_savings_dkk_low,
        annual_savings_dkk_high=strategy.annual_savings_dkk_high,
        npv_dkk=strategy.npv_dkk,
        payback_years_low=strategy.payback_years_low,
        payback_years_high=strategy.payback_years_high,
    )


def create_lead(tenant_id: str, payload: LeadCreate) -> tuple[int, LeadSummary]:
    """Insert a lead row. Raises ValueError if no contact info was provided."""
    if not payload.contact.has_any():
        raise ValueError("At least one of name/phone/email is required")

    created_at = datetime.now(timezone.utc).isoformat()
    conn = _connect()
    try:
        cur = conn.execute(
            """
            INSERT INTO leads (tenant_id, created_at, name, phone, email, request_json, result_json)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                tenant_id,
                created_at,
                payload.contact.name,
                payload.contact.phone,
                payload.contact.email,
                payload.request.model_dump_json(),
                payload.result.model_dump_json(),
            ),
        )
        conn.commit()
        lead_id = cur.lastrowid
    finally:
        conn.close()

    summary = _summarize(lead_id, created_at, payload.contact, payload.request, payload.result)
    return lead_id, summary


_SELECT_COLUMNS = (
    "id, created_at, name, phone, email, request_json, result_json, status, note, updated_at"
)


def _row_to_summary(row: tuple) -> LeadSummary:
    lead_id, created_at, name, phone, email, request_json, result_json, status, note, updated_at = row
    contact = LeadContact(name=name, phone=phone, email=email)
    request = SimulationRequest.model_validate_json(request_json)
    result = SimulationResult.model_validate_json(result_json)
    return _summarize(lead_id, created_at, contact, request, result, status, note, updated_at)


def list_leads(tenant_id: str) -> list[LeadSummary]:
    conn = _connect()
    try:
        rows = conn.execute(
            f"SELECT {_SELECT_COLUMNS} FROM leads WHERE tenant_id = ? ORDER BY created_at DESC",
            (tenant_id,),
        ).fetchall()
    finally:
        conn.close()
    return [_row_to_summary(row) for row in rows]


def update_lead(tenant_id: str, lead_id: int, update: LeadUpdate) -> LeadSummary | None:
    """Apply a status/note change. Returns None if the lead doesn't exist
    *for this tenant* (a tenant can never touch another tenant's lead)."""
    fields: dict[str, str] = {}
    if update.status is not None:
        fields["status"] = update.status
    if update.note is not None:
        fields["note"] = update.note
    fields["updated_at"] = datetime.now(timezone.utc).isoformat()

    assignments = ", ".join(f"{col} = ?" for col in fields)  # column names are fixed literals
    conn = _connect()
    try:
        cur = conn.execute(
            f"UPDATE leads SET {assignments} WHERE id = ? AND tenant_id = ?",
            (*fields.values(), lead_id, tenant_id),
        )
        conn.commit()
        if cur.rowcount == 0:
            return None
        row = conn.execute(
            f"SELECT {_SELECT_COLUMNS} FROM leads WHERE id = ? AND tenant_id = ?",
            (lead_id, tenant_id),
        ).fetchone()
    finally:
        conn.close()
    return _row_to_summary(row)


# --- CSV export ----------------------------------------------------------------

STATUS_LABELS_DA = {
    "new": "Ny",
    "contacted": "Kontaktet",
    "offer_sent": "Tilbud sendt",
    "won": "Vundet",
    "lost": "Tabt",
}

_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def csv_safe_text(value: str | None) -> str:
    """Neutralise spreadsheet formula injection (OWASP): a text cell that
    starts with = + - @ (or tab/CR) is prefixed with a single quote so Excel
    treats it as literal text. Applied to every free-text/user-supplied cell;
    numbers we format ourselves are left numeric."""
    if value is None:
        return ""
    text = str(value)
    if text.startswith(_FORMULA_PREFIXES):
        return "'" + text
    return text


def _num_da(value: float | None, decimals: int = 0) -> str:
    """Danish-Excel number: comma decimal separator, no thousands separator."""
    if value is None:
        return ""
    return f"{value:.{decimals}f}".replace(".", ",")


CSV_HEADER = (
    "ID",
    "Oprettet (UTC)",
    "Navn",
    "Telefon",
    "E-mail",
    "Forbrug (kWh/år)",
    "Solceller (kWp)",
    "Batteri",
    "Besparelse lav (kr./år)",
    "Besparelse høj (kr./år)",
    "Tilbagebetaling lav (år)",
    "Tilbagebetaling høj (år)",
    "Nutidsværdi (kr.)",
    "Status",
    "Note",
)


def leads_to_csv(leads: list[LeadSummary]) -> str:
    """Excel-friendly CSV for Danish locale: UTF-8 BOM, ';' separator,
    ',' decimal separator, CRLF line endings."""
    buf = io.StringIO()
    buf.write("\ufeff")
    writer = csv.writer(buf, delimiter=";", lineterminator="\r\n", quoting=csv.QUOTE_MINIMAL)
    writer.writerow(CSV_HEADER)
    for lead in leads:
        writer.writerow(
            (
                lead.id,
                lead.created_at,
                csv_safe_text(lead.name),
                csv_safe_text(lead.phone),
                csv_safe_text(lead.email),
                _num_da(lead.annual_kwh),
                _num_da(lead.pv_kwp, 1),
                csv_safe_text(lead.battery_name),
                _num_da(lead.annual_savings_dkk_low),
                _num_da(lead.annual_savings_dkk_high),
                _num_da(lead.payback_years_low, 1),
                _num_da(lead.payback_years_high, 1),
                _num_da(lead.npv_dkk),
                STATUS_LABELS_DA.get(lead.status, lead.status),
                csv_safe_text(lead.note),
            )
        )
    return buf.getvalue()
