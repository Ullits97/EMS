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

import os
import re
import sqlite3
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

from besscalc.models import SimulationRequest, SimulationResult
from pydantic import BaseModel, ConfigDict, Field, field_validator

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


def _summarize(
    lead_id: int, created_at: str, contact: LeadContact, request: SimulationRequest, result: SimulationResult
) -> LeadSummary:
    strategy = result.strategies["price_optimized"]
    return LeadSummary(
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


def list_leads(tenant_id: str, limit: int = 500) -> list[LeadSummary]:
    conn = _connect()
    try:
        rows = conn.execute(
            """
            SELECT id, created_at, name, phone, email, request_json, result_json
            FROM leads WHERE tenant_id = ? ORDER BY created_at DESC LIMIT ?
            """,
            (tenant_id, limit),
        ).fetchall()
    finally:
        conn.close()

    summaries = []
    for row in rows:
        lead_id, created_at, name, phone, email, request_json, result_json = row
        contact = LeadContact.model_construct(name=name, phone=phone, email=email)
        request = SimulationRequest.model_validate_json(request_json)
        result = SimulationResult.model_validate_json(result_json)
        summaries.append(_summarize(lead_id, created_at, contact, request, result))
    return summaries
