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
import re
import sqlite3
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal, get_args

from besscalc.models import SimulationRequest, SimulationResult
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

_DEFAULT_DB_PATH = Path(__file__).parent.parent / "data" / "leads.db"


def _db_path() -> Path:
    override = os.environ.get("BESSCALC_LEADS_DB")
    return Path(override) if override else _DEFAULT_DB_PATH


def _connect() -> sqlite3.Connection:
    path = _db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.touch(mode=0o600)
    conn = sqlite3.connect(path, check_same_thread=False, timeout=10)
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


_PHONE_RE = re.compile(r"^\+?[0-9][0-9 ()./-]{5,29}$")
_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+'-]{1,64}@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}$")


def _clean_text(value: str | None) -> str | None:
    """Strip, normalise and reject control characters (incl. CR/LF)."""
    if value is None:
        return None
    value = unicodedata.normalize("NFC", value).strip()
    if any(unicodedata.category(ch).startswith("C") for ch in value):
        raise ValueError("må ikke indeholde kontroltegn eller linjeskift")
    return value or None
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
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, max_length=100, examples=["Jens Hansen"])
    phone: str | None = Field(default=None, max_length=30, examples=["+45 12 34 56 78"])
    email: str | None = Field(default=None, max_length=254, examples=["jens@example.dk"])

    @field_validator("name")
    @classmethod
    def _valid_name(cls, value: str | None) -> str | None:
        return _clean_text(value)

    @field_validator("phone")
    @classmethod
    def _valid_phone(cls, value: str | None) -> str | None:
        value = _clean_text(value)
        if value is not None and not _PHONE_RE.match(value):
            raise ValueError("ugyldigt telefonnummer")
        return value

    @field_validator("email")
    @classmethod
    def _valid_email(cls, value: str | None) -> str | None:
        value = _clean_text(value)
        if value is not None and not _EMAIL_RE.match(value):
            raise ValueError("ugyldig emailadresse")
        return value

    def has_any(self) -> bool:
        return bool(self.name or self.phone or self.email)


class LeadCreate(BaseModel):
    """`result` is accepted for backwards compatibility but ignored: the API
    recomputes it from `request` so stored figures cannot be forged."""

    contact: LeadContact
    request: SimulationRequest
    result: SimulationResult | None = None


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


def create_lead(
    tenant_id: str, payload: LeadCreate, result: SimulationResult | None = None
) -> tuple[int, LeadSummary]:
    """Insert a lead row. Raises ValueError if no contact info was provided.

    `result` is the server-computed result to store; falls back to the
    client-supplied one only for direct (non-HTTP) callers."""
    result = result or payload.result
    if result is None:
        raise ValueError("A simulation result is required")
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
                result.model_dump_json(),
            ),
        )
        conn.commit()
        lead_id = cur.lastrowid
    finally:
        conn.close()

    summary = _summarize(lead_id, created_at, payload.contact, payload.request, result)
    return lead_id, summary


_SELECT_COLUMNS = (
    "id, created_at, name, phone, email, request_json, result_json, status, note, updated_at"
)


def _row_to_summary(row: tuple) -> LeadSummary:
    lead_id, created_at, name, phone, email, request_json, result_json, status, note, updated_at = row
    # Stored rows were validated on insert; don't re-run (possibly stricter)
    # contact validators on read so older rows keep loading.
    contact = LeadContact.model_construct(name=name, phone=phone, email=email)
    try:
        request = SimulationRequest.model_validate_json(request_json)
        result = SimulationResult.model_validate_json(result_json)
    except ValueError:
        # Rows stored by an older engine version may not satisfy today's
        # (stricter) models; one such row must not take the whole inbox,
        # CSV export and GDPR tooling down with a 500.
        return _summarize_raw(row)  # security hook: tolerant legacy rows
    return _summarize(lead_id, created_at, contact, request, result, status, note, updated_at)


def _summarize_raw(row: tuple) -> LeadSummary:
    """Best-effort summary straight from the stored JSON (legacy rows)."""
    import json

    lead_id, created_at, name, phone, email, request_json, result_json, status, note, updated_at = row

    def load(text: str) -> dict:
        try:
            value = json.loads(text)
        except ValueError:
            return {}
        return value if isinstance(value, dict) else {}

    def section(data: dict, key: str) -> dict:
        value = data.get(key)
        return value if isinstance(value, dict) else {}

    def num(data: dict, key: str, default: float | None = 0.0) -> float | None:
        value = data.get(key)
        return float(value) if isinstance(value, (int, float)) else default

    request, result = load(request_json), load(result_json)
    battery, pv = section(request, "battery"), section(request, "pv")
    consumption, site = section(request, "consumption"), section(request, "site")
    strategy = section(section(result, "strategies"), "price_optimized")
    return LeadSummary(
        id=lead_id,
        created_at=created_at,
        name=name,
        phone=phone,
        email=email,
        annual_kwh=num(consumption, "annual_kwh"),
        battery_name=str(battery.get("name") or ""),
        pv_kwp=num(pv, "kwp", None),
        annual_savings_dkk_low=num(strategy, "annual_savings_dkk_low"),
        annual_savings_dkk_high=num(strategy, "annual_savings_dkk_high"),
        npv_dkk=num(strategy, "npv_dkk"),
        payback_years_low=num(strategy, "payback_years_low", None),
        payback_years_high=num(strategy, "payback_years_high", None),
        status=status if status in LEAD_STATUSES else "new",
        note=note or "",
        updated_at=updated_at,
        battery_capacity_kwh=num(battery, "capacity_kwh", None),
        battery_price_dkk=num(battery, "price_dkk_installed", None),
        price_area=site.get("price_area") if isinstance(site.get("price_area"), str) else None,
        consumption_profile=(
            consumption.get("profile") if isinstance(consumption.get("profile"), str) else None
        ),
    )


def list_leads(tenant_id: str, limit: int = 500) -> list[LeadSummary]:
    conn = _connect()
    try:
        rows = conn.execute(
            f"SELECT {_SELECT_COLUMNS} FROM leads WHERE tenant_id = ? ORDER BY created_at DESC LIMIT ?",
            (tenant_id, limit),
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
    # Also catch a formula hidden behind leading whitespace/line breaks
    # (" =cmd", "\n=cmd"), which some spreadsheet importers trim.
    if text.startswith(_FORMULA_PREFIXES) or text.lstrip().startswith(_FORMULA_PREFIXES):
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
