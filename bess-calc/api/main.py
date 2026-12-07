"""FastAPI backend for the BESS calculator (SPEC §8).

Run from the bess-calc directory:
    uvicorn api.main:app --reload

Endpoints:
    POST /api/v1/simulate          (opt-in sensitivity block: include_sensitivity=true;
                                    strategy C: strategies=["optimal"], tenant optimal_dispatch)
    POST /api/v1/simulate/batch
    POST /api/v1/sensitivity
    GET  /api/v1/tenants/{tenant_id}/catalog
    POST /api/v1/tenants/{tenant_id}/leads
    GET  /api/v1/tenants/{tenant_id}/leads            (X-Leads-Key)
    PATCH /api/v1/tenants/{tenant_id}/leads/{lead_id} (X-Leads-Key)
    GET  /api/v1/tenants/{tenant_id}/leads.csv        (X-Leads-Key)
    GET  /admin   installer leads inbox (static HTML, uses the endpoints above)
    GET  /health
    GET  /api/v1/data-status   (data provenance: synthetic flag, spot years, config verification)
    GET  /api/v1/data-status   (data provenance: synthetic flag, spot years, config verification)
    GET  /api/v1/tenants/{tenant_id}/installer         (advanced mode status, opt-in)
    POST /api/v1/tenants/{tenant_id}/installer/verify  (installer key -> X-Installer-Token)
Plus a convenience static mount of the built widget + demo page when
widget/dist exists (demo mode only).

Configuration is env-based (see api/settings.py and api/SECURITY.md).
"""

from __future__ import annotations

import logging
import math
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated, Any

from besscalc import ENGINE_VERSION
from besscalc.data import DataError, data_dir, load_reference_meta
from besscalc.economics import run_simulation
from besscalc.models import (
    BatterySpec,
    SensitivityAnalysis,
    SimulationRequest,
    SimulationResult,
    StrategyName,  # optimal-dispatch hook
)
from besscalc.provenance import config_status, data_status
from besscalc.sensitivity import run_simulation_with_sensitivity
from besscalc.texts import DEFAULT_LANGUAGE, Language
from fastapi import (
    BackgroundTasks,
    Body,
    Depends,
    FastAPI,
    Header,
    Query,
    Request,
    Response,
)
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field, model_serializer, model_validator
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from . import tenant_config
from .capacity_tariff import catalog_fields as capacity_tariff_catalog_fields  # capacity-tariff hook
from .meter_data import (  # meter-data hook
    NOT_ENABLED_MESSAGE as METER_DATA_NOT_ENABLED,
    meter_data_allowed,
    meter_data_catalog_fields,
)
from .leads import (
    LeadSummary,
    LeadUpdate,
    create_lead,
    leads_to_csv,
    list_leads,
    update_lead,
)
from .financing_config import FinancingOffer, financing_offer  # financing hook
from .gdpr import GdprLeadCreate, GdprPublic, check_consent, gdpr_public, record_consent  # GDPR
from .gdpr_routes import build_gdpr_router  # GDPR
from .installer import TOKEN_HEADER, install_advanced_mode, require_installer  # advanced-mode hook
from .notifications import send_lead_notification
from .optimal import OPTIMAL_NOT_ENABLED, run_optimal, wants_optimal  # optimal-dispatch hook
from .observability import install_observability
from .ratelimit import RateLimiter, retry_after_header
from .settings import RateLimit, Settings
from .simcache import SimulationCache, cache_key, data_fingerprint
from .simgate import GateBusy, SimulationGate, GateSettings  # sim-gate hook
from .tenant_config import (
    Branding,
    PVProduct,
    TenantConfig,
    TenantConfigError,
    TenantNotFound,
    load_tenant_config,
    validate_all_tenants,
)

logger = logging.getLogger("bess-calc.api")

WIDGET_DIST = Path(__file__).parent.parent / "widget" / "dist"
DEMO_HTML = Path(__file__).parent.parent / "widget" / "embed" / "demo.html"
ADMIN_HTML = Path(__file__).parent / "static" / "admin.html"

REFERENCE_FILES = (
    "spot_dk1.parquet",
    "spot_dk2.parquet",
    "pv_profiles.parquet",
    "consumption_profiles.parquet",
)

LEADS_AUTH_FAILURE_RATE = RateLimit(10, 600)


# --- errors -----------------------------------------------------------------

ERROR_CODES = {
    400: "bad_request",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    413: "payload_too_large",
    422: "validation_error",
    429: "rate_limited",
    500: "internal_error",
    503: "data_unavailable",
}


class ApiError(StarletteHTTPException):
    def __init__(
        self, status_code: int, message: str, code: str | None = None, headers: dict | None = None
    ) -> None:
        super().__init__(status_code=status_code, detail=message, headers=headers)
        self.code = code or ERROR_CODES.get(status_code, "error")


class ErrorInfo(BaseModel):
    code: str = Field(examples=["rate_limited"])
    message: str = Field(examples=["For mange forespørgsler. Prøv igen om lidt."])


class ErrorResponse(BaseModel):
    """Every non-2xx response has this shape. `detail` mirrors FastAPI's
    default (a string, or the field-error list for 422) for older clients."""

    error: ErrorInfo
    detail: Any = None


def _error_body(status: int, message: str, code: str | None = None, detail: Any = None) -> dict:
    return {
        "error": {"code": code or ERROR_CODES.get(status, "error"), "message": message},
        "detail": message if detail is None else detail,
    }


def _strip_inputs(errors: list[dict]) -> list[dict]:
    """Drop echoed input values (may contain PII) and non-JSON ctx objects."""
    cleaned = []
    for err in errors:
        item = {k: v for k, v in err.items() if k not in {"input", "ctx", "url"}}
        if "ctx" in err:
            item["ctx"] = {k: str(v) for k, v in err["ctx"].items()}
        cleaned.append(item)
    return cleaned


GENERIC_MESSAGES = {
    404: "Ikke fundet",
    405: "Metoden er ikke tilladt",
    500: "Der opstod en intern fejl. Prøv igen senere.",
}


def _register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = getattr(exc, "code", None)
        if isinstance(exc, ApiError) or exc.status_code not in GENERIC_MESSAGES:
            message = exc.detail if isinstance(exc.detail, str) else "Fejl"
        else:
            message = GENERIC_MESSAGES[exc.status_code]
        return JSONResponse(
            _error_body(exc.status_code, message, code),
            status_code=exc.status_code,
            headers=getattr(exc, "headers", None),
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            _error_body(422, "Ugyldige inputdata", detail=_strip_inputs(list(exc.errors()))),
            status_code=422,
        )

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception) -> JSONResponse:
        logger.error("Unhandled %s on %s %s", type(exc).__name__, request.method, request.url.path)
        return JSONResponse(_error_body(500, GENERIC_MESSAGES[500]), status_code=500)


# --- middleware -------------------------------------------------------------


class BodySizeLimitMiddleware:
    """Reject request bodies above `max_bytes` with 413, whether or not the
    client sends Content-Length (chunked bodies are counted while read)."""

    def __init__(self, app: ASGIApp, max_bytes: int) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or self.max_bytes <= 0:
            await self.app(scope, receive, send)
            return

        declared = dict(scope.get("headers") or []).get(b"content-length")
        if declared is not None:
            try:
                too_large = int(declared) > self.max_bytes
            except ValueError:
                too_large = True
            if too_large:
                await self._reject(scope, receive, send)
                return

        chunks: list[bytes] = []
        total = 0
        while True:
            message = await receive()
            if message["type"] != "http.request":
                await self.app(scope, _replay([message]), send)
                return
            body = message.get("body", b"")
            total += len(body)
            if total > self.max_bytes:
                await self._reject(scope, receive, send)
                return
            chunks.append(body)
            if not message.get("more_body", False):
                break

        replay = {"type": "http.request", "body": b"".join(chunks), "more_body": False}
        await self.app(scope, _replay([replay], receive), send)

    async def _reject(self, scope: Scope, receive: Receive, send: Send) -> None:
        message = f"Forespørgslen er for stor (maks. {self.max_bytes // 1024} KB)"
        response = JSONResponse(_error_body(413, message), status_code=413)
        await response(scope, receive, send)


def _replay(messages: list[Message], fallback: Receive | None = None) -> Receive:
    pending = list(messages)

    async def receive() -> Message:
        if pending:
            return pending.pop(0)
        if fallback is not None:
            return await fallback()
        return {"type": "http.disconnect"}

    return receive


class SecurityHeadersMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                names = {k.lower() for k, _ in headers}
                if b"x-content-type-options" not in names:
                    headers.append((b"x-content-type-options", b"nosniff"))
                if b"referrer-policy" not in names:
                    headers.append((b"referrer-policy", b"no-referrer"))
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, send_with_headers)


def resolve_cors_origins(settings: Settings) -> list[str]:
    """Env list wins; else tenant `allowed_origins`; demo mode falls back to '*'."""
    if settings.cors_origins is not None:
        return settings.cors_origins
    origins = tenant_config.all_allowed_origins()
    if settings.demo_mode and not origins:
        return ["*"]
    return origins


# --- request/response models ------------------------------------------------

# Bounds well beyond any household installation; they exist to keep
# arithmetic finite and the stored/echoed payload sane.
_MAX_ABS_VALUE = 1e8
_UPPER_BOUNDS = {
    ("battery", "capacity_kwh"): 1000.0,
    ("battery", "power_kw"): 1000.0,
    ("pv", "kwp"): 1000.0,
    ("consumption", "annual_kwh"): 1_000_000.0,
}


def check_request_bounds(request: SimulationRequest) -> None:
    dumped = request.model_dump()

    def walk(value: Any, path: str) -> None:
        if isinstance(value, float):
            if not math.isfinite(value) or abs(value) > _MAX_ABS_VALUE:
                raise ValueError(f"{path}: tallet skal være endeligt og under {_MAX_ABS_VALUE:.0e}")
        elif isinstance(value, str) and len(value) > 120:
            raise ValueError(f"{path}: teksten er for lang (maks. 120 tegn)")
        elif isinstance(value, dict):
            for k, v in value.items():
                walk(v, f"{path}.{k}" if path else str(k))
        elif isinstance(value, list):
            for i, v in enumerate(value):
                walk(v, f"{path}[{i}]")

    walk(dumped, "")
    for (section, field), bound in _UPPER_BOUNDS.items():
        part = dumped.get(section)
        if part and part.get(field) is not None and part[field] > bound:
            raise ValueError(f"{section}.{field}: må højst være {bound:g}")


EXAMPLE_REQUEST = {
    "battery": {
        "name": "Standard 10 kWh",
        "capacity_kwh": 10,
        "power_kw": 5,
        "roundtrip_efficiency": 0.92,
        "depth_of_discharge": 0.9,
        "price_dkk_installed": 52000,
    },
    "pv": {"kwp": 6, "orientation": "S"},
    "consumption": {"annual_kwh": 5500, "profile": "base_ev"},
    "site": {"price_area": "DK1", "dso": "n1"},
    "scenario": {"tax_scenario": "low_2026_27"},
}


class ApiSimulationRequest(BaseModel):
    tenant_id: str = Field(default="demo", min_length=1, max_length=64)
    request: SimulationRequest
    include_sensitivity: bool = Field(
        default=False,
        description="Add the price sensitivity block (roughly doubles runtime)",
    )
    # Language of assumptions/disclaimer/sensitivity texts; numbers are unaffected.
    language: Language = DEFAULT_LANGUAGE
    strategies: list[StrategyName] | None = Field(  # optimal-dispatch hook
        default=None, description='Opt-in extras, e.g. ["optimal"] (tenant must enable it)'
    )

    @model_validator(mode="after")
    def _bounds(self) -> ApiSimulationRequest:
        check_request_bounds(self.request)
        return self


class BatchSimulationRequest(BaseModel):
    tenant_id: str = Field(default="demo", min_length=1, max_length=64)
    requests: list[SimulationRequest] = Field(min_length=1, max_length=100)
    language: Language = DEFAULT_LANGUAGE

    @model_validator(mode="after")
    def _bounds(self) -> BatchSimulationRequest:
        for item in self.requests:
            check_request_bounds(item)
        return self


class BatchSimulationResponse(BaseModel):
    results: list[SimulationResult] = Field(description="Same order as `requests`")


class TenantCatalog(BaseModel):
    tenant_id: str
    branding: Branding
    products: list[BatterySpec]
    pv_products: list[PVProduct] = []
    leads_enabled: bool = False
    # End-user UI language: the widget uses `default_language` unless the
    # embed div sets data-lang, and offers a toggle when `languages` has >1.
    default_language: Language = DEFAULT_LANGUAGE
    languages: list[Language] = [DEFAULT_LANGUAGE]
    # --- opt-in feature flags: each is serialized only when the tenant turned
    # it on (None/False is dropped), so the catalog of a tenant with every
    # feature off is byte-identical to the base response.
    analytics: bool | None = None  # observability hook
    gdpr: GdprPublic | None = None  # GDPR hook: consent checkbox settings
    financing: FinancingOffer | None = None  # financing hook: only when offered
    grid_services_offered: bool | None = None  # grid-services hook
    size_comparison: bool | None = None  # size-comparison hook
    capacity_tariff_scenarios: bool | None = None  # capacity-tariff hook
    capacity_tariff_design: str | None = None  # capacity-tariff hook
    meter_data_upload: bool | None = None  # meter-data hook
    reference_year: int | None = None  # meter-data hook (only with meter_data_upload)
    day_view: bool | None = None  # day-view hook
    flex_alternatives: bool | None = None  # flex-alternatives hook
    optimal_dispatch: bool | None = None  # optimal-dispatch hook

    @model_serializer(mode="wrap")
    def _omit_features_unless_on(self, handler):
        data = handler(self)
        for key in OPTIONAL_CATALOG_FEATURES:
            if not data.get(key):
                data.pop(key, None)
        return data


# Catalog keys omitted unless truthy (see TenantCatalog).
OPTIONAL_CATALOG_FEATURES: tuple[str, ...] = (
    "analytics",  # observability hook
    "gdpr",  # GDPR hook
    "financing",  # financing hook
    "grid_services_offered",  # grid-services hook
    "size_comparison",  # size-comparison hook
    "capacity_tariff_scenarios",  # capacity-tariff hook
    "capacity_tariff_design",  # capacity-tariff hook
    "meter_data_upload",  # meter-data hook
    "reference_year",  # meter-data hook
    "day_view",  # day-view hook
    "flex_alternatives",  # flex-alternatives hook
    "optimal_dispatch",  # optimal-dispatch hook
)


class LeadCreated(BaseModel):
    id: int


class DataStatus(BaseModel):
    synthetic: bool | None
    reference_year: int | None = None
    spot_source: str | None = None
    pv_source: str | None = None
    updated_at: str | None = None
    missing_files: list[str] = []
    # Tariff/tax provenance (config/*.yaml); full report at /api/v1/data-status.
    config_verified: int = 0
    config_unverified: int = 0
    config_expired: int = 0


class HealthResponse(BaseModel):
    status: str = Field(description="'ok', or 'degraded' when reference data is missing")
    engine_version: str
    data: DataStatus
    demo_mode: bool
    tenants: int
    cache: dict


SIMULATE_EXAMPLES = {
    "standard": {
        "summary": "10 kWh batteri + 6 kWp solceller, DK1",
        "value": {"tenant_id": "demo", "request": EXAMPLE_REQUEST},
    },
    "uden_solceller": {
        "summary": "Batteri uden solceller",
        "value": {"tenant_id": "demo", "request": {**EXAMPLE_REQUEST, "pv": None}},
    },
}

BATCH_EXAMPLES = {
    "anbefal_stoerrelse": {
        "summary": "Størrelses-sweep over kataloget i én forespørgsel",
        "value": {
            "tenant_id": "demo",
            "requests": [
                {**EXAMPLE_REQUEST, "battery": {**EXAMPLE_REQUEST["battery"], **b}}
                for b in (
                    {"name": "Kompakt 5 kWh", "capacity_kwh": 5, "power_kw": 3, "price_dkk_installed": 32000},
                    {"name": "Standard 10 kWh"},
                    {"name": "Stor 15 kWh", "capacity_kwh": 15, "power_kw": 7.5, "price_dkk_installed": 72000},
                )
            ],
        },
    }
}

LEAD_EXAMPLES = {
    "kontakt": {
        "summary": "Kunde beder om tilbud",
        "description": "`result` may be omitted; the server recomputes it from `request`.",
        "value": {
            "contact": {"name": "Jens Hansen", "phone": "+45 12 34 56 78", "email": "jens@example.dk"},
            "request": EXAMPLE_REQUEST,
        },
    }
}


def _responses(*codes: int) -> dict:
    return {code: {"model": ErrorResponse} for code in codes}


# --- app factory --------------------------------------------------------------


def client_ip(request: Request, settings: Settings) -> str:
    if settings.trust_proxy_headers:
        forwarded = request.headers.get("x-forwarded-for")
        if forwarded:
            return forwarded.split(",")[-1].strip()[:64]
    return request.client.host if request.client else "unknown"


def _rate_limited(bucket: str, rule_name: str):
    def dependency(request: Request) -> None:
        state = request.app.state
        rule: RateLimit = getattr(state.settings, rule_name)
        retry = state.limiter.hit(bucket, client_ip(request, state.settings), rule)
        if retry is not None:
            raise ApiError(
                429,
                "For mange forespørgsler. Vent venligst lidt og prøv igen.",
                headers={"Retry-After": retry_after_header(retry)},
            )

    return Depends(dependency)


def _tenant(tenant_id: str) -> TenantConfig:
    try:
        return load_tenant_config(tenant_id)
    except TenantNotFound:
        raise ApiError(404, "Ukendt tenant") from None
    except TenantConfigError:
        logger.error("Tenant config for %r is invalid", tenant_id[:64])
        raise ApiError(500, "Tenant-konfigurationen er ugyldig", code="tenant_config_error") from None


def require_leads_key(request: Request, tenant_id: str, x_leads_key: str | None) -> TenantConfig:
    """Single auth gate for every installer-facing leads endpoint: 404 on an
    unknown tenant, 429 while the caller's IP is locked out after too many
    failed attempts, 403 unless X-Leads-Key matches the tenant's key
    (env var / SHA-256 digest, compared in constant time by
    `LeadsConfig.check_key`). Keep all key handling in here so changes to
    key storage touch one place."""
    cfg = _tenant(tenant_id)
    state = request.app.state
    ip = client_ip(request, state.settings)
    retry = state.limiter.blocked("leads_auth", ip, LEADS_AUTH_FAILURE_RATE)
    if retry is not None:
        raise ApiError(
            429,
            "For mange mislykkede forsøg. Prøv igen senere.",
            headers={"Retry-After": retry_after_header(retry)},
        )
    if not (cfg.leads and cfg.leads.check_key(x_leads_key)):
        state.limiter.hit("leads_auth", ip, LEADS_AUTH_FAILURE_RATE)
        raise ApiError(403, "Manglende eller forkert X-Leads-Key")
    return cfg


LeadsKeyHeader = Annotated[str | None, Header(max_length=256)]


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        configs = validate_all_tenants(warn=True)
        logger.info("Loaded %d tenant config(s)", len(configs))
        yield

    app = FastAPI(
        title="BESS Calculator API",
        version=ENGINE_VERSION,
        lifespan=lifespan,
        description="Vejledende beregning af økonomien i et hjemmebatteri (DK). "
        "All errors use the `ErrorResponse` shape.",
    )
    app.state.settings = settings
    app.state.limiter = RateLimiter()
    app.state.sim_cache = SimulationCache(settings.sim_cache_size)
    app.state.sim_gate = SimulationGate(GateSettings.from_env())  # sim-gate hook (opt-in)

    _register_error_handlers(app)
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=settings.max_body_bytes)
    origins = resolve_cors_origins(settings)
    if origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_methods=["GET", "POST", "PATCH", "OPTIONS"],
            allow_headers=["Content-Type", "X-Leads-Key", TOKEN_HEADER],  # advanced-mode hook
            expose_headers=["Retry-After", "X-Cache"],
            max_age=600,
        )
    install_observability(app)  # observability hook (opt-in logs/metrics/analytics)
    install_advanced_mode(app, _tenant)  # advanced-mode hook: installer endpoints

    def _check_opt_ins(
        cfg: TenantConfig,
        requests: list[SimulationRequest],
        http: Request | None = None,
        tenant_id: str = "",
    ) -> None:
        """Per-tenant opt-ins: meter data (422) and installer-only inputs (403)."""
        if not all(meter_data_allowed(cfg, r) for r in requests):  # meter-data hook
            raise ApiError(422, METER_DATA_NOT_ENABLED)
        if http is not None:  # advanced-mode hook: X-Installer-Token required
            require_installer(cfg, tenant_id, http, requests)

    def simulate_one(
        request: SimulationRequest,
        sensitivity: bool = False,
        language: Language = DEFAULT_LANGUAGE,
        optimal: bool = False,  # optimal-dispatch hook
    ) -> tuple[SimulationResult, bool]:
        cache: SimulationCache = app.state.sim_cache
        key = cache_key(request, data_fingerprint()) + f"+{language}"
        if sensitivity:
            key += "+sensitivity"
        if optimal:  # optimal-dispatch hook
            key += "+optimal"
        cached = cache.get(key)
        if cached is not None:
            return cached, True
        gate: SimulationGate = app.state.sim_gate  # sim-gate hook: bounded concurrency + single-flight
        if gate.enabled and not gate.holding():  # sim-gate hook
            try:  # sim-gate hook
                return gate.run(key, lambda: simulate_one(request, sensitivity, language, optimal),
                                lambda: (hit, True) if (hit := cache.get(key)) is not None else None)
            except GateBusy as busy:  # sim-gate hook
                raise ApiError(503, "Beregneren er travl lige nu. Prøv igen om lidt.", code="busy",
                               headers={"Retry-After": retry_after_header(busy.retry_after_s)}) from None
        try:
            if optimal:  # optimal-dispatch hook: standard result (cached) + strategy C
                base, _ = simulate_one(request, sensitivity, language)
                result = run_optimal(request, base, language)
            elif sensitivity:
                result = run_simulation_with_sensitivity(request, language)
            else:
                result = run_simulation(request, language)
        except DataError as exc:
            logger.error("Reference data unavailable: %s", exc)
            raise ApiError(503, "Beregningsdata er ikke tilgængelige i øjeblikket") from None
        cache.put(key, result)
        return result, False

    @app.get("/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        meta = load_reference_meta()
        cfg = config_status()
        missing = [name for name in REFERENCE_FILES if not (data_dir() / name).exists()]
        try:
            tenant_count = len(validate_all_tenants())
        except TenantConfigError:
            tenant_count = -1
        return HealthResponse(
            status="degraded" if missing or tenant_count < 0 else "ok",
            engine_version=ENGINE_VERSION,
            data=DataStatus(
                # Unknown provenance is reported pessimistically as synthetic.
                synthetic=bool(meta.get("synthetic", True)),
                reference_year=meta.get("reference_year"),
                spot_source=meta.get("spot_source"),
                pv_source=meta.get("pv_source"),
                updated_at=meta.get("updated_at"),
                missing_files=missing,
                config_verified=cfg["verified"],
                config_unverified=cfg["unverified"],
                config_expired=cfg["expired"],
            ),
            demo_mode=settings.demo_mode,
            tenants=tenant_count,
            cache=app.state.sim_cache.stats(),
        )

    @app.get("/api/v1/data-status")
    def get_data_status() -> dict:
        """Data provenance: synthetic flag + sources from data/reference/meta.json,
        spot data years per price area, and tariff/tax verification counts."""
        return data_status()

    @app.get(
        "/api/v1/tenants/{tenant_id}/catalog",
        response_model=TenantCatalog,
        responses=_responses(404),
    )
    def get_catalog(tenant_id: str) -> TenantCatalog:
        cfg = _tenant(tenant_id)
        return TenantCatalog(
            tenant_id=tenant_id,
            branding=cfg.branding,
            products=cfg.products,
            pv_products=cfg.pv_products,
            leads_enabled=cfg.leads_enabled,
            analytics=cfg.analytics or None,  # observability hook
            gdpr=gdpr_public(cfg),  # GDPR hook
            financing=financing_offer(cfg),  # financing hook
            grid_services_offered=cfg.grid_services_offered or None,  # grid-services hook
            size_comparison=cfg.size_comparison or None,  # size-comparison hook
            **capacity_tariff_catalog_fields(cfg),  # capacity-tariff hook
            **meter_data_catalog_fields(cfg),  # meter-data hook
            day_view=cfg.day_view or None,  # day-view hook
            flex_alternatives=cfg.flex_alternatives or None,  # flex-alternatives hook
            optimal_dispatch=cfg.optimal_dispatch or None,  # optimal-dispatch hook
            default_language=cfg.default_language,
            languages=cfg.ui_languages,
        )

    @app.post(
        "/api/v1/simulate",
        response_model=SimulationResult,
        responses=_responses(404, 413, 422, 429, 503),
        dependencies=[_rate_limited("simulate", "simulate_rate")],
    )
    def simulate(
        body: Annotated[ApiSimulationRequest, Body(openapi_examples=SIMULATE_EXAMPLES)],
        response: Response,
        http: Request,
    ) -> SimulationResult:
        cfg = _tenant(body.tenant_id)
        _check_opt_ins(cfg, [body.request], http, body.tenant_id)
        optimal = wants_optimal(body.strategies)  # optimal-dispatch hook
        if optimal and not cfg.optimal_dispatch:
            raise ApiError(403, OPTIMAL_NOT_ENABLED)
        result, hit = simulate_one(
            body.request,
            sensitivity=body.include_sensitivity,
            language=body.language,
            optimal=optimal,
        )
        response.headers["X-Cache"] = "HIT" if hit else "MISS"
        return result

    @app.post(
        "/api/v1/sensitivity",
        response_model=SensitivityAnalysis,
        responses=_responses(404, 413, 422, 429, 503),
        dependencies=[_rate_limited("simulate", "simulate_rate")],
    )
    def sensitivity(
        body: ApiSimulationRequest, response: Response, http: Request
    ) -> SensitivityAnalysis:
        """Sensitivity block only, e.g. for lazy loading after /simulate.
        Shares the result cache with `/simulate?include_sensitivity`."""
        _check_opt_ins(_tenant(body.tenant_id), [body.request], http, body.tenant_id)
        result, hit = simulate_one(body.request, sensitivity=True, language=body.language)
        response.headers["X-Cache"] = "HIT" if hit else "MISS"
        return result.sensitivity

    @app.post(
        "/api/v1/simulate/batch",
        response_model=BatchSimulationResponse,
        responses=_responses(404, 413, 422, 429, 503),
    )
    def simulate_batch(
        body: Annotated[BatchSimulationRequest, Body(openapi_examples=BATCH_EXAMPLES)],
        request: Request,
        response: Response,
    ) -> BatchSimulationResponse:
        """Run several simulations in one round-trip (e.g. the widget's
        "anbefal størrelse" sweep). Counts as one rate-limit unit per item."""
        if len(body.requests) > settings.batch_max_items:
            raise ApiError(422, f"Højst {settings.batch_max_items} beregninger pr. batch")
        retry = app.state.limiter.hit(
            "simulate", client_ip(request, settings), settings.simulate_rate, cost=len(body.requests)
        )
        if retry is not None:
            raise ApiError(
                429,
                "For mange forespørgsler. Vent venligst lidt og prøv igen.",
                headers={"Retry-After": retry_after_header(retry)},
            )
        _check_opt_ins(_tenant(body.tenant_id), body.requests, request, body.tenant_id)
        runs = [simulate_one(item, language=body.language) for item in body.requests]
        response.headers["X-Cache"] = ",".join("HIT" if hit else "MISS" for _, hit in runs)
        return BatchSimulationResponse(results=[result for result, _ in runs])

    @app.post(
        "/api/v1/tenants/{tenant_id}/leads",
        response_model=LeadCreated,
        responses=_responses(403, 404, 413, 422, 429, 503),
        dependencies=[_rate_limited("leads", "leads_rate")],
    )
    def submit_lead(
        tenant_id: str,
        lead: Annotated[GdprLeadCreate, Body(openapi_examples=LEAD_EXAMPLES)],  # GDPR
        background: BackgroundTasks,
        http: Request,
    ) -> LeadCreated:
        cfg = _tenant(tenant_id)
        require_installer(cfg, tenant_id, http, [lead.request])  # advanced-mode hook
        if not cfg.leads_enabled:
            raise ApiError(403, "Denne installatør modtager ikke henvendelser via beregneren")
        if not lead.contact.has_any():
            raise ApiError(422, "Angiv mindst navn, telefon eller email")
        try:
            check_consent(cfg, lead)  # GDPR
        except ValueError as exc:
            raise ApiError(422, str(exc)) from None
        check_request_bounds(lead.request)
        result, _ = simulate_one(lead.request)
        lead_id, summary = create_lead(tenant_id, lead, result=result)
        record_consent(lead_id, lead)  # GDPR

        notify_email = cfg.leads.notify_email if cfg.leads else None
        if notify_email:
            background.add_task(send_lead_notification, notify_email, lead_id, lead.contact, summary)
        return LeadCreated(id=lead_id)

    @app.get(
        "/api/v1/tenants/{tenant_id}/leads",
        response_model=list[LeadSummary],
        responses=_responses(403, 404, 429),
    )
    def get_leads(
        tenant_id: str,
        request: Request,
        x_leads_key: LeadsKeyHeader = None,
        limit: Annotated[int, Query(ge=1, le=5000)] = 500,
    ) -> list[LeadSummary]:
        require_leads_key(request, tenant_id, x_leads_key)
        return list_leads(tenant_id, limit=limit)

    @app.patch(
        "/api/v1/tenants/{tenant_id}/leads/{lead_id}",
        response_model=LeadSummary,
        responses=_responses(403, 404, 422, 429),
    )
    def patch_lead(
        tenant_id: str,
        lead_id: int,
        update: LeadUpdate,
        request: Request,
        x_leads_key: LeadsKeyHeader = None,
    ) -> LeadSummary:
        require_leads_key(request, tenant_id, x_leads_key)
        updated = update_lead(tenant_id, lead_id, update)
        if updated is None:
            raise ApiError(404, f"Ukendt lead: {lead_id}")
        return updated

    @app.get(
        "/api/v1/tenants/{tenant_id}/leads.csv",
        response_class=Response,
        responses=_responses(403, 404, 429),
    )
    def export_leads_csv(
        tenant_id: str,
        request: Request,
        x_leads_key: LeadsKeyHeader = None,
        limit: Annotated[int, Query(ge=1, le=5000)] = 5000,
    ) -> Response:
        require_leads_key(request, tenant_id, x_leads_key)
        body = leads_to_csv(list_leads(tenant_id, limit=limit))
        filename = f"leads-{tenant_id}-{datetime.now(timezone.utc):%Y-%m-%d}.csv"
        return Response(
            content=body.encode("utf-8"),
            media_type="text/csv; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="{filename}"',
                "Cache-Control": "no-store",
            },
        )

    @app.get("/admin", include_in_schema=False)
    def admin_page() -> FileResponse:
        """Installer leads inbox. Static page; all data goes through the
        key-guarded endpoints above, so serving it is not itself sensitive."""
        return FileResponse(
            ADMIN_HTML,
            media_type="text/html; charset=utf-8",
            headers={
                "Cache-Control": "no-store",
                "X-Frame-Options": "DENY",
                "Referrer-Policy": "no-referrer",
                "X-Content-Type-Options": "nosniff",
            },
        )

    if settings.demo_mode:
        no_cache = {"Cache-Control": "no-store"}

        @app.get("/demo", include_in_schema=False)
        def demo_page() -> FileResponse:
            if not DEMO_HTML.exists():
                raise ApiError(404, "demo.html not built")
            return FileResponse(DEMO_HTML, headers=no_cache)

        @app.get("/widget.js", include_in_schema=False)
        def widget_bundle() -> FileResponse:
            bundle = WIDGET_DIST / "widget.js"
            if not bundle.exists():
                raise ApiError(404, "widget not built — run `npm run build` in widget/")
            return FileResponse(bundle, media_type="application/javascript", headers=no_cache)

    # GDPR hook: lead export / erasure (same X-Leads-Key guard)
    app.include_router(build_gdpr_router(require_leads_key))

    # embed-options hook (opt-in; iframe page, resizer, snippet generator)
    from .embed import router as embed_router

    app.include_router(embed_router)

    return app


app = create_app()
