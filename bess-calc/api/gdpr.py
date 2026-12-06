"""GDPR support for lead capture (opt-in per tenant).

Everything here is inert unless a tenant YAML has a `gdpr:` block and/or a
top-level `privacy_policy_url`:

    privacy_policy_url: "https://installer.dk/privatlivspolitik"
    gdpr:
      require_consent: true   # POST /leads -> 422 without consent (default false)
      retention_days: 365     # tools/purge_leads.py anonymises older leads

Roles: the installer (tenant) is the data controller, the calculator
operator is a data processor. See docs/gdpr.md.

Storage: three nullable columns are added to the existing `leads` table on
first use (ALTER TABLE ... ADD COLUMN only if missing, so DBs created by
older versions keep working): consent_at, consent_text_version,
anonymised_at. Rows written before this module existed simply have NULLs.
"""

from __future__ import annotations

import hmac
import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from . import leads as _leads

# Version tag of the Danish consent wording shown by the widget
# (widget/src/components/ConsentCheckbox.tsx). Bump both together whenever the
# wording changes, so each stored consent can be traced to the exact text.
CONSENT_TEXT_VERSION = "da-2026-12-v1"

_VERSION_RE = re.compile(r"^[A-Za-z0-9._-]{1,32}$")

# Contact fields cleared on anonymisation. `note` only exists on DBs that
# have the installer-notes migration; it is handled if present.
_PII_COLUMNS_NULLABLE = ("name", "phone", "email")
_PII_COLUMNS_EMPTY_STRING = ("note",)

_MIGRATION_COLUMNS: tuple[tuple[str, str], ...] = (
    ("consent_at", "TEXT"),
    ("consent_text_version", "TEXT"),
    ("anonymised_at", "TEXT"),
)


# --- tenant config -------------------------------------------------------------


class GdprConfig(BaseModel):
    """Internal per-tenant GDPR settings (`gdpr:` block in the tenant YAML)."""

    require_consent: bool = False
    retention_days: int | None = Field(default=None, ge=1)


class GdprPublic(BaseModel):
    """Public projection exposed in GET /catalog (only when configured), used
    by the widget to show the consent checkbox."""

    consent_required: bool
    privacy_policy_url: str | None = None
    consent_text_version: str = CONSENT_TEXT_VERSION


def gdpr_config(raw_tenant: dict) -> GdprConfig:
    return GdprConfig(**(raw_tenant.get("gdpr") or {}))


def gdpr_public(raw_tenant: dict) -> GdprPublic | None:
    """None (and hence omitted from the catalog) unless the tenant opted in."""
    if "gdpr" not in raw_tenant and not raw_tenant.get("privacy_policy_url"):
        return None
    return GdprPublic(
        consent_required=gdpr_config(raw_tenant).require_consent,
        privacy_policy_url=raw_tenant.get("privacy_policy_url") or None,
    )


# --- consent on lead submission -----------------------------------------------


class LeadConsent(BaseModel):
    given: bool = False
    text_version: str = Field(default=CONSENT_TEXT_VERSION, max_length=32)

    @field_validator("text_version")
    @classmethod
    def _valid_version(cls, value: str) -> str:
        if not _VERSION_RE.match(value):
            raise ValueError("ugyldig version af samtykketekst")
        return value


class GdprLeadCreate(_leads.LeadCreate):
    """LeadCreate plus an optional consent object. Old clients that don't
    send `consent` keep working for tenants without require_consent."""

    consent: LeadConsent | None = None


def check_consent(raw_tenant: dict, lead: GdprLeadCreate) -> None:
    """Raise ValueError if the tenant requires consent and none was given."""
    if gdpr_config(raw_tenant).require_consent and not (lead.consent and lead.consent.given):
        raise ValueError("Samtykke til behandling af personoplysninger er påkrævet")


def record_consent(lead_id: int, lead: GdprLeadCreate) -> None:
    """Store the (server-side) consent timestamp + text version on the lead.
    No-op when no consent was given."""
    if not (lead.consent and lead.consent.given):
        return
    now = datetime.now(timezone.utc).isoformat()
    conn = connect()
    try:
        conn.execute(
            "UPDATE leads SET consent_at = ?, consent_text_version = ? WHERE id = ?",
            (now, lead.consent.text_version, lead_id),
        )
        conn.commit()
    finally:
        conn.close()


# --- DB ----------------------------------------------------------------------


def _columns(conn: sqlite3.Connection) -> set[str]:
    return {row[1] for row in conn.execute("PRAGMA table_info(leads)")}


def migrate(conn: sqlite3.Connection) -> None:
    """Add the GDPR columns if missing. Idempotent and safe on existing DBs."""
    existing = _columns(conn)
    added = False
    for name, ddl in _MIGRATION_COLUMNS:
        if name not in existing:
            try:
                conn.execute(f"ALTER TABLE leads ADD COLUMN {name} {ddl}")
                added = True
            except sqlite3.OperationalError as exc:  # concurrent migration
                if "duplicate column" not in str(exc).lower():
                    raise
    if added:
        conn.commit()


def connect() -> sqlite3.Connection:
    conn = _leads._connect()
    migrate(conn)
    return conn


# --- data subject rights -----------------------------------------------------


def export_lead(tenant_id: str, lead_id: int) -> dict[str, Any] | None:
    """Everything stored about one lead (GDPR art. 15/20), or None if the lead
    doesn't exist for this tenant."""
    conn = connect()
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute(
            "SELECT * FROM leads WHERE id = ? AND tenant_id = ?", (lead_id, tenant_id)
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        return None
    data = dict(row)
    request_json = data.pop("request_json")
    result_json = data.pop("result_json")
    contact = {key: data.pop(key, None) for key in ("name", "phone", "email")}
    consent = {
        "consent_at": data.pop("consent_at", None),
        "text_version": data.pop("consent_text_version", None),
    }
    return {
        "id": data.pop("id"),
        "tenant_id": data.pop("tenant_id"),
        "created_at": data.pop("created_at"),
        "anonymised_at": data.pop("anonymised_at", None),
        "contact": contact,
        "consent": consent,
        "request": json.loads(request_json),
        "result": json.loads(result_json),
        # Any further columns (e.g. installer status/note) are passed through.
        "other": data,
    }


def _anonymise_sql(conn: sqlite3.Connection) -> str:
    cols = _columns(conn)
    sets = [f"{c} = NULL" for c in _PII_COLUMNS_NULLABLE if c in cols]
    sets += [f"{c} = ''" for c in _PII_COLUMNS_EMPTY_STRING if c in cols]
    sets.append("anonymised_at = ?")
    return ", ".join(sets)  # column names are fixed literals


def erase_lead(
    tenant_id: str, lead_id: int, mode: Literal["delete", "anonymise"] = "delete"
) -> bool:
    """Delete the row, or anonymise it (clear contact fields, keep the
    simulation numbers for aggregate statistics). False if not found."""
    conn = connect()
    try:
        if mode == "delete":
            cur = conn.execute(
                "DELETE FROM leads WHERE id = ? AND tenant_id = ?", (lead_id, tenant_id)
            )
        else:
            now = datetime.now(timezone.utc).isoformat()
            cur = conn.execute(
                f"UPDATE leads SET {_anonymise_sql(conn)} WHERE id = ? AND tenant_id = ?",
                (now, lead_id, tenant_id),
            )
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


# --- retention -----------------------------------------------------------------


class PurgeReport(BaseModel):
    tenant_id: str
    retention_days: int
    cutoff: str
    mode: Literal["delete", "anonymise"]
    dry_run: bool
    affected_ids: list[int]


def purge_expired_leads(
    tenant_id: str,
    retention_days: int,
    *,
    mode: Literal["delete", "anonymise"] = "anonymise",
    dry_run: bool = False,
    now: datetime | None = None,
) -> PurgeReport:
    """Anonymise (default) or delete a tenant's leads created more than
    `retention_days` ago. Idempotent: already-anonymised rows are skipped."""
    if retention_days < 1:
        raise ValueError("retention_days must be >= 1")
    now = now or datetime.now(timezone.utc)
    cutoff = (now - timedelta(days=retention_days)).isoformat()
    # created_at is stored as UTC ISO-8601 with a fixed format, so string
    # comparison orders correctly.
    where = "tenant_id = ? AND created_at < ?"
    if mode == "anonymise":
        where += " AND anonymised_at IS NULL"
    conn = connect()
    try:
        ids = [
            row[0]
            for row in conn.execute(
                f"SELECT id FROM leads WHERE {where} ORDER BY id", (tenant_id, cutoff)
            )
        ]
        if ids and not dry_run:
            if mode == "delete":
                conn.execute(f"DELETE FROM leads WHERE {where}", (tenant_id, cutoff))
            else:
                conn.execute(
                    f"UPDATE leads SET {_anonymise_sql(conn)} WHERE {where}",
                    (now.isoformat(), tenant_id, cutoff),
                )
            conn.commit()
    finally:
        conn.close()
    return PurgeReport(
        tenant_id=tenant_id,
        retention_days=retention_days,
        cutoff=cutoff,
        mode=mode,
        dry_run=dry_run,
        affected_ids=ids,
    )


# --- auth helper -------------------------------------------------------------


def leads_key_ok(raw_tenant: dict, provided: str | None) -> bool:
    """Same rule as GET /leads: the tenant must have a `leads.api_key` and the
    X-Leads-Key header must match it (constant-time compare)."""
    expected = (raw_tenant.get("leads") or {}).get("api_key")
    if not expected or provided is None:
        return False
    return hmac.compare_digest(str(expected).encode(), provided.encode())
