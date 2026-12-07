"""Customer quotes ("Send tilbud"): opt-in per tenant with `quotes: true`.

Flow:
    POST /api/v1/tenants/{tenant_id}/quotes          (X-Installer-Token)
         the installer's advanced tab saves a customer-view quote and gets an
         unguessable link /tilbud/{token}
    GET  /tilbud/{token}                              static customer page
    GET  /api/v1/quotes/{token}                       customer view (marks "åbnet")
    POST /api/v1/quotes/{token}/accept                {name, confirm: true}
    POST /api/v1/quotes/{token}/question              {name?, contact, message}
    GET  /api/v1/tenants/{tenant_id}/quotes          (X-Leads-Key) admin inbox

What is stored is *only* the customer view: price incl. VAT (plus the ex-VAT
price, discount and VAT it is made of), chosen products, a summary of the
calculation inputs/results, validity date and the installer's note. Every
request model uses extra="forbid", so cost prices, margin or any other
installer-internal field is rejected with 422 instead of being stored.

The link token is 256 bits from `secrets`; only its SHA-256 digest is stored,
so the link is shown once (at creation) and a leaked DB does not reveal
working links. A quote of a tenant that has `quotes` switched off answers
404, exactly like an unknown token.

Acceptance is a declaration of intent, not a signed contract (see TERMS_DA).
Rows live in the leads SQLite DB (BESSCALC_LEADS_DB) in their own tables.
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import sqlite3
import unicodedata
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Literal

from fastapi import APIRouter, Header, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator

from . import leads as leads_db
from .installer import TOKEN_HEADER, token_valid

QUOTE_HTML = Path(__file__).parent / "static" / "quote.html"
ADMIN_JS = Path(__file__).parent / "static" / "admin-quotes.js"

TOKEN_BYTES = 32
_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{32,64}$")
MAX_VALIDITY_DAYS = 365
NOTE_MAX_LEN = 2000
QUESTION_MAX_LEN = 2000

QuoteStatus = Literal["sent", "opened", "accepted", "expired"]
STATUS_LABELS_DA = {
    "sent": "Sendt",
    "opened": "Åbnet",
    "accepted": "Accepteret",
    "expired": "Udløbet",
}

DISCLAIMER_DA = (
    "Når du accepterer, giver du udtryk for, at du ønsker at gå videre med tilbuddet. "
    "Det er ikke en underskrevet kontrakt, medmindre installatøren skriver andet. "
    "Installatøren kontakter dig for at aftale de endelige vilkår og tidspunkt for installation."
)
TERMS_DA = (
    "Prisen er inklusive 25 % moms og gælder til og med den angivne dato.",
    "Besparelse og tilbagebetalingstid er vejledende beregninger baseret på historiske "
    "elpriser og dit oplyste forbrug – ikke en garanti.",
    "Tilbuddet forudsætter, at installationen kan udføres under normale forhold; "
    "eventuelle ekstraarbejder aftales skriftligt inden udførelse.",
)

MSG_NOT_ENABLED = "Tilbud er ikke aktiveret for denne forhandler."
MSG_TOKEN_REQUIRED = "Afsendelse af tilbud kræver installatøradgang (gyldig X-Installer-Token)."
MSG_NOT_FOUND = "Tilbuddet blev ikke fundet. Tjek linket, eller kontakt installatøren."
MSG_EXPIRED = (
    "Tilbuddet er udløbet og kan ikke længere accepteres. Kontakt installatøren for et nyt tilbud."
)
MSG_ALREADY = "Tilbuddet er allerede accepteret."
MSG_UNKNOWN_LEAD = "Ukendt lead-ID for denne forhandler."


def _today() -> date:
    """Today's date in Denmark (validity dates are Danish calendar days)."""
    try:
        from zoneinfo import ZoneInfo

        return datetime.now(ZoneInfo("Europe/Copenhagen")).date()
    except Exception:  # pragma: no cover - missing tz database
        return datetime.now(timezone.utc).date()


def _clean(value: str | None, multiline: bool = False) -> str | None:
    """Strip, NFC-normalise and reject control characters (newlines only
    when multiline)."""
    if value is None:
        return None
    value = unicodedata.normalize("NFC", value).replace("\r\n", "\n").strip()
    for ch in value:
        if multiline and ch == "\n":
            continue
        if unicodedata.category(ch).startswith("C"):
            raise ValueError("må ikke indeholde kontroltegn")
    return value or None


# --- request / response models --------------------------------------------------


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class QuoteProduct(_Strict):
    name: str = Field(min_length=1, max_length=120)
    detail: str | None = Field(default=None, max_length=200)

    @field_validator("name", "detail")
    @classmethod
    def _text(cls, value: str | None) -> str | None:
        return _clean(value)


class QuoteCalcInputs(_Strict):
    annual_kwh: float = Field(ge=0, le=1_000_000)
    battery_capacity_kwh: float = Field(gt=0, le=1_000)
    battery_power_kw: float = Field(gt=0, le=1_000)
    pv_kwp: float | None = Field(default=None, ge=0, le=1_000)
    price_area: Literal["DK1", "DK2"]
    strategy_label: str = Field(min_length=1, max_length=120)
    lifetime_years: int = Field(ge=1, le=40)

    @field_validator("strategy_label")
    @classmethod
    def _text(cls, value: str) -> str:
        return _clean(value) or "-"


class QuoteCalcResults(_Strict):
    annual_savings_dkk_low: float = Field(ge=-1e7, le=1e7)
    annual_savings_dkk_high: float = Field(ge=-1e7, le=1e7)
    payback_years_low: float | None = Field(default=None, ge=0, le=100)
    payback_years_high: float | None = Field(default=None, ge=0, le=100)
    npv_dkk: float = Field(ge=-1e8, le=1e8)


class QuoteCalculation(_Strict):
    inputs: QuoteCalcInputs
    results: QuoteCalcResults
    reference_year: int | None = Field(default=None, ge=2000, le=2100)


class QuotePrice(_Strict):
    """Customer prices in whole kroner; never cost price or margin."""

    excl_vat_dkk: float = Field(ge=0, le=10_000_000)
    discount_dkk: float = Field(default=0, ge=0, le=10_000_000)
    vat_dkk: float = Field(ge=0, le=2_500_000)
    incl_vat_dkk: float = Field(gt=0, le=12_500_000)


class QuoteCreate(_Strict):
    customer_name: str | None = Field(default=None, max_length=100)
    lead_id: int | None = Field(default=None, ge=1)
    valid_until: date
    note: str = Field(default="", max_length=NOTE_MAX_LEN)
    price: QuotePrice
    products: list[QuoteProduct] = Field(min_length=1, max_length=10)
    calculation: QuoteCalculation

    @field_validator("customer_name")
    @classmethod
    def _name(cls, value: str | None) -> str | None:
        return _clean(value)

    @field_validator("note")
    @classmethod
    def _note(cls, value: str) -> str:
        return _clean(value, multiline=True) or ""


class QuoteCreated(BaseModel):
    id: int
    token: str
    path: str = Field(description="Customer link path, relative to the API origin")
    valid_until: date


class AcceptRequest(_Strict):
    name: str = Field(min_length=1, max_length=100)
    confirm: Literal[True]

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        cleaned = _clean(value)
        if not cleaned:
            raise ValueError("Angiv dit navn")
        return cleaned


class QuestionRequest(_Strict):
    name: str | None = Field(default=None, max_length=100)
    contact: str = Field(min_length=3, max_length=254)
    message: str = Field(min_length=1, max_length=QUESTION_MAX_LEN)

    @field_validator("name", "contact")
    @classmethod
    def _line(cls, value: str | None) -> str | None:
        return _clean(value)

    @field_validator("message")
    @classmethod
    def _message(cls, value: str) -> str:
        cleaned = _clean(value, multiline=True)
        if not cleaned:
            raise ValueError("Skriv dit spørgsmål")
        return cleaned


class InstallerInfo(BaseModel):
    name: str
    logo_url: str = ""
    primary_color: str
    contact_phone: str | None = None
    contact_email: str | None = None


class QuoteAcceptance(BaseModel):
    name: str
    accepted_at: str


class QuoteView(BaseModel):
    """Everything the customer page shows — and nothing else."""

    status: QuoteStatus
    status_label: str
    can_accept: bool
    created_at: str
    valid_until: date
    customer_name: str | None
    installer: InstallerInfo
    price: QuotePrice
    products: list[QuoteProduct]
    calculation: QuoteCalculation
    note: str
    terms: list[str]
    disclaimer: str
    acceptance: QuoteAcceptance | None = None


class QuoteQuestionOut(BaseModel):
    created_at: str
    name: str | None
    contact: str
    message: str


class QuoteAdminSummary(BaseModel):
    id: int
    created_at: str
    valid_until: date
    status: QuoteStatus
    status_label: str
    customer_name: str | None
    price_incl_vat_dkk: float
    products: list[str]
    lead_id: int | None
    lead_name: str | None
    opened_at: str | None
    open_count: int
    accepted_at: str | None
    accepted_name: str | None
    questions: list[QuoteQuestionOut]


# --- persistence -----------------------------------------------------------------


def _connect() -> sqlite3.Connection:
    conn = leads_db._connect()  # same DB file; also guarantees the leads table
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS quotes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            tenant_id TEXT NOT NULL,
            token_sha256 TEXT NOT NULL UNIQUE,
            lead_id INTEGER,
            created_at TEXT NOT NULL,
            valid_until TEXT NOT NULL,
            quote_json TEXT NOT NULL,
            opened_at TEXT,
            open_count INTEGER NOT NULL DEFAULT 0,
            accepted_at TEXT,
            accepted_name TEXT
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS quote_questions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            quote_id INTEGER NOT NULL,
            created_at TEXT NOT NULL,
            name TEXT,
            contact TEXT NOT NULL,
            message TEXT NOT NULL
        )
        """
    )
    return conn


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def status_of(
    valid_until: date, opened_at: str | None, accepted_at: str | None, today: date | None = None
) -> str:
    """accepted wins; otherwise expired after the validity day; else opened/sent."""
    if accepted_at:
        return "accepted"
    if (today or _today()) > valid_until:
        return "expired"
    return "opened" if opened_at else "sent"


def lead_exists(tenant_id: str, lead_id: int) -> bool:
    conn = _connect()
    try:
        row = conn.execute(
            "SELECT 1 FROM leads WHERE id = ? AND tenant_id = ?", (lead_id, tenant_id)
        ).fetchone()
    finally:
        conn.close()
    return row is not None


def create_quote(tenant_id: str, body: QuoteCreate) -> QuoteCreated:
    token = secrets.token_urlsafe(TOKEN_BYTES)
    data = body.model_dump(mode="json", exclude={"lead_id", "valid_until"})
    conn = _connect()
    try:
        cur = conn.execute(
            """
            INSERT INTO quotes (tenant_id, token_sha256, lead_id, created_at, valid_until, quote_json)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                tenant_id,
                _digest(token),
                body.lead_id,
                _now(),
                body.valid_until.isoformat(),
                json.dumps(data, ensure_ascii=False),
            ),
        )
        conn.commit()
        quote_id = cur.lastrowid
    finally:
        conn.close()
    return QuoteCreated(
        id=quote_id, token=token, path=f"/tilbud/{token}", valid_until=body.valid_until
    )


_ROW_COLUMNS = "id, tenant_id, lead_id, created_at, valid_until, quote_json, opened_at, open_count, accepted_at, accepted_name"


def _find(conn: sqlite3.Connection, token: str) -> dict[str, Any] | None:
    if not _TOKEN_RE.match(token or ""):
        return None
    row = conn.execute(
        f"SELECT {_ROW_COLUMNS} FROM quotes WHERE token_sha256 = ?", (_digest(token),)
    ).fetchone()
    if row is None:
        return None
    return dict(zip([c.strip() for c in _ROW_COLUMNS.split(",")], row))


def _view(row: dict[str, Any], tenant) -> QuoteView:
    data = json.loads(row["quote_json"])
    valid_until = date.fromisoformat(row["valid_until"])
    status = status_of(valid_until, row["opened_at"], row["accepted_at"])
    b = tenant.branding
    terms = [*TERMS_DA, *(getattr(tenant, "quote_terms", None) or [])]
    return QuoteView(
        status=status,
        status_label=STATUS_LABELS_DA[status],
        can_accept=status in ("sent", "opened"),
        created_at=row["created_at"],
        valid_until=valid_until,
        customer_name=data.get("customer_name"),
        installer=InstallerInfo(
            name=b.name,
            logo_url=b.logo_url,
            primary_color=b.primary_color,
            contact_phone=b.contact_phone,
            contact_email=b.contact_email,
        ),
        price=QuotePrice.model_validate(data["price"]),
        products=[QuoteProduct.model_validate(p) for p in data["products"]],
        calculation=QuoteCalculation.model_validate(data["calculation"]),
        note=data.get("note") or "",
        terms=terms,
        disclaimer=DISCLAIMER_DA,
        acceptance=(
            QuoteAcceptance(name=row["accepted_name"], accepted_at=row["accepted_at"])
            if row["accepted_at"]
            else None
        ),
    )


def list_quotes(tenant_id: str, limit: int = 500) -> list[QuoteAdminSummary]:
    conn = _connect()
    try:
        rows = conn.execute(
            """
            SELECT q.id, q.created_at, q.valid_until, q.quote_json, q.lead_id, l.name,
                   q.opened_at, q.open_count, q.accepted_at, q.accepted_name
            FROM quotes q LEFT JOIN leads l ON l.id = q.lead_id AND l.tenant_id = q.tenant_id
            WHERE q.tenant_id = ? ORDER BY q.created_at DESC LIMIT ?
            """,
            (tenant_id, limit),
        ).fetchall()
        ids = [r[0] for r in rows]
        questions: dict[int, list[QuoteQuestionOut]] = {i: [] for i in ids}
        if ids:
            marks = ",".join("?" for _ in ids)
            for qid, created_at, name, contact, message in conn.execute(
                f"SELECT quote_id, created_at, name, contact, message FROM quote_questions "
                f"WHERE quote_id IN ({marks}) ORDER BY created_at",
                ids,
            ):
                questions[qid].append(
                    QuoteQuestionOut(
                        created_at=created_at, name=name, contact=contact, message=message
                    )
                )
    finally:
        conn.close()
    out = []
    for (
        qid,
        created_at,
        valid_until,
        quote_json,
        lead_id,
        lead_name,
        opened_at,
        open_count,
        accepted_at,
        accepted_name,
    ) in rows:
        data = json.loads(quote_json)
        until = date.fromisoformat(valid_until)
        status = status_of(until, opened_at, accepted_at)
        out.append(
            QuoteAdminSummary(
                id=qid,
                created_at=created_at,
                valid_until=until,
                status=status,
                status_label=STATUS_LABELS_DA[status],
                customer_name=data.get("customer_name"),
                price_incl_vat_dkk=data["price"]["incl_vat_dkk"],
                products=[p["name"] for p in data["products"]],
                lead_id=lead_id,
                lead_name=lead_name,
                opened_at=opened_at,
                open_count=open_count or 0,
                accepted_at=accepted_at,
                accepted_name=accepted_name,
                questions=questions.get(qid, []),
            )
        )
    return out


# --- routes ------------------------------------------------------------------------


def install_quotes(app, load_tenant: Callable[[str], Any], require_leads_key: Callable) -> None:
    """Hook called once from api.main.create_app (quotes hook)."""
    app.include_router(build_router(load_tenant, require_leads_key))


def _enabled(tenant) -> bool:
    return bool(getattr(tenant, "quotes", False))


def build_router(load_tenant: Callable[[str], Any], require_leads_key: Callable) -> APIRouter:
    from .main import ApiError, _rate_limited  # local: main imports this module

    router = APIRouter(tags=["quotes"])
    no_store = {"Cache-Control": "no-store", "X-Robots-Tag": "noindex, nofollow"}

    def _load_public(conn: sqlite3.Connection, token: str):
        row = _find(conn, token)
        if row is None:
            raise ApiError(404, MSG_NOT_FOUND)
        try:
            tenant = load_tenant(row["tenant_id"])
        except ApiError:
            raise ApiError(404, MSG_NOT_FOUND) from None
        if not _enabled(tenant):
            raise ApiError(404, MSG_NOT_FOUND)
        return row, tenant

    @router.post("/api/v1/tenants/{tenant_id}/quotes", response_model=QuoteCreated, status_code=201)
    def create(tenant_id: str, body: QuoteCreate, http: Request) -> QuoteCreated:
        tenant = load_tenant(tenant_id)
        if not _enabled(tenant):
            raise ApiError(403, MSG_NOT_ENABLED)
        advanced = getattr(tenant, "advanced_mode", None)
        if not (
            advanced and advanced.enabled and token_valid(http.headers.get(TOKEN_HEADER), tenant_id)
        ):
            raise ApiError(403, MSG_TOKEN_REQUIRED)
        today = _today()
        if not today <= body.valid_until <= today + timedelta(days=MAX_VALIDITY_DAYS):
            raise ApiError(
                422, f"Gyldighedsdatoen skal ligge mellem i dag og {MAX_VALIDITY_DAYS} dage frem"
            )
        p = body.price
        if abs(p.excl_vat_dkk + p.vat_dkk - p.incl_vat_dkk) > 2:
            raise ApiError(422, "Prisen inkl. moms skal være prisen ekskl. moms plus moms")
        if body.lead_id is not None and not lead_exists(tenant_id, body.lead_id):
            raise ApiError(422, MSG_UNKNOWN_LEAD)
        return create_quote(tenant_id, body)

    @router.get("/api/v1/tenants/{tenant_id}/quotes", response_model=list[QuoteAdminSummary])
    def admin_list(
        tenant_id: str,
        request: Request,
        x_leads_key: str | None = Header(default=None, max_length=256),
    ) -> list[QuoteAdminSummary]:
        tenant = require_leads_key(request, tenant_id, x_leads_key)
        if not _enabled(tenant):
            return []
        return list_quotes(tenant_id)

    @router.get("/api/v1/quotes/{token}", response_model=QuoteView)
    def public_view(token: str):
        from fastapi.responses import JSONResponse

        conn = _connect()
        try:
            row, tenant = _load_public(conn, token)
            if not row["accepted_at"]:
                now = _now()
                conn.execute(
                    "UPDATE quotes SET opened_at = COALESCE(opened_at, ?), open_count = open_count + 1 "
                    "WHERE id = ?",
                    (now, row["id"]),
                )
                conn.commit()
                row["opened_at"] = row["opened_at"] or now
        finally:
            conn.close()
        view = _view(row, tenant)
        return JSONResponse(view.model_dump(mode="json"), headers=no_store)

    @router.post(
        "/api/v1/quotes/{token}/accept",
        response_model=QuoteView,
        dependencies=[_rate_limited("quotes", "leads_rate")],
    )
    def accept(token: str, body: AcceptRequest) -> QuoteView:
        conn = _connect()
        try:
            row, tenant = _load_public(conn, token)
            status = status_of(
                date.fromisoformat(row["valid_until"]), row["opened_at"], row["accepted_at"]
            )
            if status == "accepted":
                raise ApiError(409, MSG_ALREADY)
            if status == "expired":
                raise ApiError(410, MSG_EXPIRED)
            now = _now()
            cur = conn.execute(
                "UPDATE quotes SET accepted_at = ?, accepted_name = ?, opened_at = COALESCE(opened_at, ?) "
                "WHERE id = ? AND accepted_at IS NULL",
                (now, body.name, now, row["id"]),
            )
            conn.commit()
            if cur.rowcount == 0:  # lost a race with another acceptance
                raise ApiError(409, MSG_ALREADY)
            row.update(accepted_at=now, accepted_name=body.name, opened_at=row["opened_at"] or now)
        finally:
            conn.close()
        return _view(row, tenant)

    @router.post(
        "/api/v1/quotes/{token}/question",
        status_code=201,
        dependencies=[_rate_limited("quotes", "leads_rate")],
    )
    def question(token: str, body: QuestionRequest) -> dict:
        conn = _connect()
        try:
            row, _ = _load_public(conn, token)
            conn.execute(
                "INSERT INTO quote_questions (quote_id, created_at, name, contact, message) "
                "VALUES (?, ?, ?, ?, ?)",
                (row["id"], _now(), body.name, body.contact, body.message),
            )
            conn.commit()
        finally:
            conn.close()
        return {"ok": True}

    @router.get("/tilbud/{token}", include_in_schema=False)
    def quote_page(token: str) -> FileResponse:
        """Static customer page; data comes from GET /api/v1/quotes/{token}."""
        return FileResponse(
            QUOTE_HTML,
            media_type="text/html; charset=utf-8",
            headers={
                **no_store,
                "X-Frame-Options": "DENY",
                "Referrer-Policy": "no-referrer",
                "X-Content-Type-Options": "nosniff",
            },
        )

    @router.get("/admin/quotes.js", include_in_schema=False)
    def admin_script() -> FileResponse:
        """Script behind the admin inbox's "Tilbud" section (static, no data)."""
        return FileResponse(
            ADMIN_JS, media_type="application/javascript", headers={"Cache-Control": "no-store"}
        )

    return router
