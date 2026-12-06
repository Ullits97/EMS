"""Operator/installer insight without collecting personal data.

Wired into the app with a single call, `install_observability(app)`, which
adds one ASGI middleware and one router. Everything is opt-in; with no env
vars or tenant config set, responses are unchanged (the middleware is a
pass-through and the new endpoints answer 404).

Environment (read per request, so tests/operators can flip them live):
    BESSCALC_ACCESS_LOG=1     JSON access log lines on logger "bess-calc.access"
                              (stderr) + X-Request-ID response header.
    BESSCALC_LOG_IPS=1        also log the client IP (off by default).
    BESSCALC_METRICS=1        enable GET /metrics (Prometheus text format)
                              + X-Request-ID response header.
    BESSCALC_METRICS_TOKEN=…  if set, /metrics requires
                              `Authorization: Bearer <token>`.
    BESSCALC_ANALYTICS_DB=…   SQLite file for funnel counts (api/analytics.py).

Per tenant (api/tenants/<id>.yaml):
    analytics: true           accept anonymous widget funnel events and tell
                              the widget (catalog `analytics: true`) to send them.

Endpoints:
    GET  /metrics                                (BESSCALC_METRICS=1)
    POST /api/v1/tenants/{tenant_id}/events      (tenant analytics: true)
    GET  /api/v1/tenants/{tenant_id}/stats       (X-Leads-Key)

Never logged or stored: request/response bodies, query strings, raw paths
(only the route template), headers, cookies, IPs (unless opted in).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import sys
import threading
import time
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import PlainTextResponse
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import MutableHeaders
from starlette.routing import Match
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from . import analytics

access_logger = logging.getLogger("bess-calc.access")

REQUEST_ID_HEADER = "X-Request-ID"
_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")
SIMULATE_ROUTE = "/api/v1/simulate"
SIMULATE_BUCKETS = (0.05, 0.1, 0.25, 0.5, 1.0, 2.0, 5.0, 10.0, 30.0)
_PEEK_MAX_BYTES = 64 * 1024
_EVENT_BODY_MAX_BYTES = 1024
UNMATCHED_ROUTE = "<unmatched>"


def _env_on(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in {"1", "true", "yes", "on"}


def access_log_enabled() -> bool:
    return _env_on("BESSCALC_ACCESS_LOG")


def metrics_enabled() -> bool:
    return _env_on("BESSCALC_METRICS")


# --- tenant config adapter ---------------------------------------------------
# The only coupling to main.py's tenant loading. If tenant loading moves
# (e.g. a tenant_config module), adapt this one function.


def tenant_config(tenant_id: str) -> dict | None:
    """Raw tenant YAML dict, or None for an unknown/invalid tenant."""
    from . import main  # lazy: main imports this module

    try:
        raw = main._load_tenant_raw(tenant_id)
    except Exception:
        return None
    return raw if isinstance(raw, dict) else None


def analytics_enabled(raw: dict | None) -> bool:
    return bool(raw) and raw.get("analytics") is True


def require_leads_key(tenant_id: str, presented: str | None) -> dict:
    """Same guard as GET /leads: 404 unknown tenant, 403 unless X-Leads-Key
    equals the tenant's `leads.api_key` (constant-time compare)."""
    raw = tenant_config(tenant_id)
    if raw is None:
        raise HTTPException(status_code=404, detail=f"Ukendt tenant: {tenant_id}")
    expected = (raw.get("leads") or {}).get("api_key")
    if not expected or not presented or not hmac.compare_digest(
        str(expected).encode(), presented.encode()
    ):
        raise HTTPException(status_code=403, detail="Manglende eller forkert X-Leads-Key")
    return raw


# --- metrics -----------------------------------------------------------------


def _escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


def _labels(pairs: tuple[tuple[str, str], ...]) -> str:
    return "{" + ",".join(f'{k}="{_escape(v)}"' for k, v in pairs) + "}"


class Metrics:
    """Tiny thread-safe Prometheus text exposition (stdlib only)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.requests: dict[tuple[str, str, str, str], int] = {}
        self.sim_buckets: dict[str, list[int]] = {}
        self.sim_sum: dict[str, float] = {}
        self.sim_count: dict[str, int] = {}
        self.events: dict[tuple[str, str], int] = {}

    def reset(self) -> None:
        with self._lock:
            self.requests.clear()
            self.sim_buckets.clear()
            self.sim_sum.clear()
            self.sim_count.clear()
            self.events.clear()

    def observe_request(
        self, method: str, route: str, status: int, tenant: str, duration_s: float
    ) -> None:
        key = (method, route, str(status), tenant)
        with self._lock:
            self.requests[key] = self.requests.get(key, 0) + 1
            if route == SIMULATE_ROUTE and method == "POST":
                buckets = self.sim_buckets.setdefault(tenant, [0] * len(SIMULATE_BUCKETS))
                for i, bound in enumerate(SIMULATE_BUCKETS):
                    if duration_s <= bound:
                        buckets[i] += 1
                self.sim_sum[tenant] = self.sim_sum.get(tenant, 0.0) + duration_s
                self.sim_count[tenant] = self.sim_count.get(tenant, 0) + 1

    def observe_event(self, tenant: str, event: str) -> None:
        with self._lock:
            self.events[(tenant, event)] = self.events.get((tenant, event), 0) + 1

    def render(self) -> str:
        lines: list[str] = []
        with self._lock:
            lines += [
                "# HELP besscalc_http_requests_total HTTP requests by route template, status and tenant.",
                "# TYPE besscalc_http_requests_total counter",
            ]
            for (method, route, status, tenant), n in sorted(self.requests.items()):
                labels = (("method", method), ("route", route), ("status", status), ("tenant", tenant))
                lines.append(f"besscalc_http_requests_total{_labels(labels)} {n}")

            lines += [
                "# HELP besscalc_simulate_duration_seconds Wall time of POST /api/v1/simulate.",
                "# TYPE besscalc_simulate_duration_seconds histogram",
            ]
            for tenant in sorted(self.sim_count):
                for bound, n in zip(SIMULATE_BUCKETS, self.sim_buckets[tenant]):
                    labels = (("tenant", tenant), ("le", repr(float(bound))))
                    lines.append(f"besscalc_simulate_duration_seconds_bucket{_labels(labels)} {n}")
                inf = (("tenant", tenant), ("le", "+Inf"))
                lines.append(
                    f"besscalc_simulate_duration_seconds_bucket{_labels(inf)} {self.sim_count[tenant]}"
                )
                t = (("tenant", tenant),)
                lines.append(f"besscalc_simulate_duration_seconds_sum{_labels(t)} {self.sim_sum[tenant]:.6f}")
                lines.append(f"besscalc_simulate_duration_seconds_count{_labels(t)} {self.sim_count[tenant]}")

            lines += [
                "# HELP besscalc_analytics_events_total Accepted anonymous widget funnel events.",
                "# TYPE besscalc_analytics_events_total counter",
            ]
            for (tenant, event), n in sorted(self.events.items()):
                lines.append(
                    f"besscalc_analytics_events_total{_labels((('tenant', tenant), ('event', event)))} {n}"
                )
        return "\n".join(lines) + "\n"


METRICS = Metrics()


# --- middleware --------------------------------------------------------------


def _route_template(scope: Scope) -> tuple[str, dict]:
    """Route template + path params, read from the routed scope (FastAPI
    records the matched route there); falls back to matching top-level
    routes for requests that never reached the router (e.g. preflights)."""
    route = scope.get("route")
    if route is not None and getattr(route, "path", None):
        return route.path, scope.get("path_params") or {}
    app = scope.get("app")
    for route in getattr(app, "routes", ()):
        try:
            match, child = route.matches(scope)
        except Exception:
            continue
        if match == Match.FULL:
            return getattr(route, "path", UNMATCHED_ROUTE), child.get("path_params", {})
    return UNMATCHED_ROUTE, {}


def _tenant_label(candidate: object) -> str:
    """Known tenant id, "unknown" for anything else (bounded cardinality,
    never echoes arbitrary client input), "-" when there is none."""
    if candidate is None:
        return "-"
    if isinstance(candidate, str) and tenant_config(candidate) is not None:
        return candidate
    return "unknown"


def _incoming_request_id(scope: Scope) -> str:
    for name, value in scope.get("headers") or ():
        if name == b"x-request-id":
            text = value.decode("latin-1")
            if _REQUEST_ID_RE.match(text):
                return text
            break
    return uuid.uuid4().hex


def _ensure_log_handler() -> None:
    if not access_logger.handlers:
        handler = logging.StreamHandler(sys.stderr)
        handler.setFormatter(logging.Formatter("%(message)s"))
        access_logger.addHandler(handler)
        access_logger.setLevel(logging.INFO)
        access_logger.propagate = False


class ObservabilityMiddleware:
    """Request id + JSON access log + metrics. Pure ASGI; never reads
    bodies except the `tenant_id` field of POST /api/v1/simulate (peeked
    as the app reads it, not logged)."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        log_on, metrics_on = access_log_enabled(), metrics_enabled()
        if scope["type"] != "http" or not (log_on or metrics_on):
            await self.app(scope, receive, send)
            return

        start = time.perf_counter()
        method = scope.get("method", "")
        request_id = _incoming_request_id(scope)
        scope.setdefault("state", {})["request_id"] = request_id
        status = 500

        is_simulate = method == "POST" and scope.get("path", "").rstrip("/") == SIMULATE_ROUTE
        peek = bytearray() if is_simulate else None
        downstream_receive = receive
        if peek is not None:

            async def downstream_receive() -> Message:  # noqa: F811
                message = await receive()
                if message["type"] == "http.request" and len(peek) < _PEEK_MAX_BYTES:
                    peek.extend(message.get("body", b"")[: _PEEK_MAX_BYTES - len(peek)])
                return message

        async def send_wrapper(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                MutableHeaders(scope=message)[REQUEST_ID_HEADER] = request_id
            await send(message)

        try:
            await self.app(scope, downstream_receive, send_wrapper)
        finally:
            duration = time.perf_counter() - start
            route, path_params = _route_template(scope)
            if "tenant_id" in path_params:
                tenant = _tenant_label(path_params["tenant_id"])
            elif peek is not None and route == SIMULATE_ROUTE:
                tenant = _tenant_label(_simulate_tenant(bytes(peek)))
            else:
                tenant = "-"
            if metrics_on:
                METRICS.observe_request(method, route, status, tenant, duration)
            if log_on:
                record = {
                    "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
                    "type": "request",
                    "request_id": request_id,
                    "method": method,
                    "route": route,
                    "status": status,
                    "duration_ms": round(duration * 1000, 1),
                    "tenant": tenant,
                }
                if _env_on("BESSCALC_LOG_IPS") and scope.get("client"):
                    record["ip"] = scope["client"][0]
                _ensure_log_handler()
                access_logger.info(json.dumps(record, ensure_ascii=False))


def _simulate_tenant(body: bytes) -> str | None:
    try:
        payload = json.loads(body)
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    return payload.get("tenant_id", "demo")  # ApiSimulationRequest default


# --- rate limiting (in memory, nothing persisted) ----------------------------


class FixedWindowLimiter:
    def __init__(self, limit: int, window_s: float = 60.0) -> None:
        self.limit = limit
        self.window_s = window_s
        self._lock = threading.Lock()
        self._window = -1
        self._hits: dict[str, int] = {}

    def allow(self, key: str) -> bool:
        window = int(time.monotonic() // self.window_s)
        with self._lock:
            if window != self._window:
                self._window = window
                self._hits.clear()
            n = self._hits.get(key, 0)
            if n >= self.limit:
                return False
            self._hits[key] = n + 1
            return True

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


# A full funnel is 5 events, so these leave ample headroom for real use.
EVENTS_PER_CLIENT = FixedWindowLimiter(60)
EVENTS_PER_TENANT = FixedWindowLimiter(3000)
_CLIENT_SALT = secrets.token_bytes(16)  # per process; keys are never stored


def _client_key(request: Request) -> str:
    host = request.client.host if request.client else ""
    return hashlib.sha256(_CLIENT_SALT + host.encode()).hexdigest()[:16]


# --- routes ------------------------------------------------------------------

router = APIRouter()


@router.get("/metrics", include_in_schema=False)
def get_metrics(authorization: str | None = Header(default=None)) -> PlainTextResponse:
    if not metrics_enabled():
        raise HTTPException(status_code=404, detail="Not Found")
    token = os.environ.get("BESSCALC_METRICS_TOKEN")
    if token:
        presented = (authorization or "").removeprefix("Bearer ").strip()
        if not hmac.compare_digest(presented.encode(), token.encode()):
            raise HTTPException(status_code=401, detail="Manglende eller forkert token")
    return PlainTextResponse(METRICS.render(), media_type="text/plain; version=0.0.4; charset=utf-8")


@router.post("/api/v1/tenants/{tenant_id}/events", status_code=204, tags=["analytics"])
async def post_event(tenant_id: str, request: Request) -> Response:
    """Anonymous funnel event from the widget: body `{"event": "<name>"}`.
    Any content type is accepted (the widget sends text/plain to avoid a
    CORS preflight). Only the daily per-tenant count is stored."""
    raw = tenant_config(tenant_id)
    if raw is None:
        raise HTTPException(status_code=404, detail=f"Ukendt tenant: {tenant_id}")
    if not analytics_enabled(raw):
        raise HTTPException(status_code=404, detail="Analytics er ikke aktiveret for denne tenant")

    body = await request.body()
    if len(body) > _EVENT_BODY_MAX_BYTES:
        raise HTTPException(status_code=413, detail="For stor forespørgsel")
    try:
        payload = json.loads(body or b"{}")
    except (ValueError, UnicodeDecodeError):
        payload = None
    event = payload.get("event") if isinstance(payload, dict) else None
    if event not in analytics.EVENTS:
        raise HTTPException(status_code=422, detail="Ukendt hændelse")

    if not (EVENTS_PER_CLIENT.allow(_client_key(request)) and EVENTS_PER_TENANT.allow(tenant_id)):
        raise HTTPException(status_code=429, detail="For mange forespørgsler")

    await run_in_threadpool(analytics.record_event, tenant_id, event)
    if metrics_enabled():
        METRICS.observe_event(tenant_id, event)
    return Response(status_code=204)


@router.get("/api/v1/tenants/{tenant_id}/stats", tags=["analytics"])
def get_stats(tenant_id: str, x_leads_key: str | None = Header(default=None)) -> dict:
    """Funnel counts and conversion rates for the last 30 and 90 days
    (installer-facing; same X-Leads-Key as the leads list)."""
    raw = require_leads_key(tenant_id, x_leads_key)
    stats = analytics.tenant_stats(tenant_id)
    return {"analytics_enabled": analytics_enabled(raw), **stats}


def install_observability(app: FastAPI) -> None:
    app.add_middleware(ObservabilityMiddleware)
    app.include_router(router)
