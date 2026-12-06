"""Installer ("advanced mode") access control.

Opt-in per tenant via an `advanced_mode` block in `api/tenants/<id>.yaml`:

    advanced_mode:
      enabled: true
      key_sha256: "<hex sha256 of the installer key>"   # or:
      key_env: "BESSCALC_DEMO_INSTALLER_KEY"            # plaintext key read from env

Flow: the widget POSTs the key to /api/v1/tenants/{id}/installer/verify,
which compares it in constant time and returns a short-lived HMAC-signed
token (secret from env BESSCALC_INSTALLER_SECRET). /api/v1/simulate accepts
an `advanced` overrides block only with a valid token for the same tenant in
the X-Installer-Token header; otherwise 403. Nothing is persisted.

If BESSCALC_INSTALLER_SECRET is unset, installer mode is disabled (verify
answers 503 with a clear Danish message) — never a silent fallback secret.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import threading
import time
from collections import defaultdict, deque
from typing import Callable

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

SECRET_ENV = "BESSCALC_INSTALLER_SECRET"
TOKEN_TTL_SECONDS = 2 * 60 * 60
TOKEN_HEADER = "X-Installer-Token"

# Simple in-memory rate limit on failed verify attempts, per (tenant, client).
MAX_FAILURES = 5
FAILURE_WINDOW_SECONDS = 10 * 60

MSG_NOT_ENABLED = "Installatørtilstand er ikke aktiveret for denne forhandler."
MSG_NO_SECRET = (
    "Installatørtilstand er slået fra på serveren (miljøvariablen "
    f"{SECRET_ENV} er ikke sat)."
)
MSG_NO_KEY = "Installatørtilstand mangler en nøgle i serverens konfiguration."
MSG_WRONG_KEY = "Forkert installatørnøgle."
MSG_RATE_LIMIT = "For mange forkerte forsøg. Prøv igen om lidt."
MSG_TOKEN_REQUIRED = (
    "Avancerede parametre kræver installatøradgang (gyldig X-Installer-Token)."
)


class VerifyRequest(BaseModel):
    key: str = Field(min_length=1, max_length=256)


class VerifyResponse(BaseModel):
    token: str
    expires_at: int = Field(description="Unix time (seconds)")


class InstallerStatus(BaseModel):
    enabled: bool = Field(description="Tenant has advanced mode switched on")
    available: bool = Field(description="Server is configured so a key can be verified")
    message: str | None = None


def _secret() -> bytes | None:
    value = os.environ.get(SECRET_ENV, "")
    return value.encode("utf-8") if value else None


def _cfg(raw_tenant: dict) -> dict:
    return raw_tenant.get("advanced_mode") or {}


def _expected_digest(cfg: dict) -> str | None:
    """Hex sha256 of the configured key, from key_sha256 or key_env."""
    if cfg.get("key_sha256"):
        return str(cfg["key_sha256"]).strip().lower()
    env_name = cfg.get("key_env")
    if env_name and os.environ.get(env_name):
        return hashlib.sha256(os.environ[env_name].encode("utf-8")).hexdigest()
    return None


def status_for(raw_tenant: dict) -> InstallerStatus:
    cfg = _cfg(raw_tenant)
    if not cfg.get("enabled"):
        return InstallerStatus(enabled=False, available=False, message=MSG_NOT_ENABLED)
    if _secret() is None:
        return InstallerStatus(enabled=True, available=False, message=MSG_NO_SECRET)
    if _expected_digest(cfg) is None:
        return InstallerStatus(enabled=True, available=False, message=MSG_NO_KEY)
    return InstallerStatus(enabled=True, available=True)


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def issue_token(tenant_id: str, now: float | None = None) -> VerifyResponse:
    secret = _secret()
    if secret is None:
        raise HTTPException(status_code=503, detail=MSG_NO_SECRET)
    exp = int((now if now is not None else time.time()) + TOKEN_TTL_SECONDS)
    payload = _b64(json.dumps({"t": tenant_id, "exp": exp}, separators=(",", ":")).encode())
    sig = _b64(hmac.new(secret, payload.encode("ascii"), hashlib.sha256).digest())
    return VerifyResponse(token=f"{payload}.{sig}", expires_at=exp)


def token_valid(token: str | None, tenant_id: str, now: float | None = None) -> bool:
    secret = _secret()
    if not token or secret is None or token.count(".") != 1:
        return False
    payload, sig = token.split(".")
    expected = _b64(hmac.new(secret, payload.encode("ascii"), hashlib.sha256).digest())
    if not hmac.compare_digest(sig, expected):
        return False
    try:
        data = json.loads(_unb64(payload))
    except (ValueError, json.JSONDecodeError):
        return False
    current = now if now is not None else time.time()
    return data.get("t") == tenant_id and int(data.get("exp", 0)) > current


class _FailureLimiter:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._failures: dict[tuple[str, str], deque[float]] = defaultdict(deque)

    def _prune(self, key: tuple[str, str], now: float) -> deque[float]:
        q = self._failures[key]
        while q and now - q[0] > FAILURE_WINDOW_SECONDS:
            q.popleft()
        return q

    def blocked(self, key: tuple[str, str]) -> bool:
        with self._lock:
            return len(self._prune(key, time.time())) >= MAX_FAILURES

    def record_failure(self, key: tuple[str, str]) -> None:
        with self._lock:
            self._prune(key, time.time()).append(time.time())

    def reset(self) -> None:
        with self._lock:
            self._failures.clear()


limiter = _FailureLimiter()


SIMULATE_PATH = "/api/v1/simulate"


class AdvancedGuardMiddleware:
    """Pure ASGI middleware: rejects POST /api/v1/simulate bodies that carry a
    non-null `request.advanced` block without a valid installer token (403).

    Done as middleware so the shared /simulate handler stays untouched; the
    body is buffered and replayed unchanged to the app. Unparseable bodies
    pass through so FastAPI's own 422 handling applies.
    """

    def __init__(self, app, load_tenant_raw: Callable[[str], dict]):
        self.app = app
        self.load_tenant_raw = load_tenant_raw

    async def __call__(self, scope, receive, send):
        if (
            scope["type"] != "http"
            or scope.get("method") != "POST"
            or scope.get("path") != SIMULATE_PATH
        ):
            await self.app(scope, receive, send)
            return

        chunks: list[bytes] = []
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunks.append(message.get("body", b""))
            if not message.get("more_body", False):
                break
        body = b"".join(chunks)

        denial = self._check(scope, body)
        if denial is not None:
            payload = json.dumps({"detail": denial}).encode("utf-8")
            await send(
                {
                    "type": "http.response.start",
                    "status": 403,
                    "headers": [
                        (b"content-type", b"application/json"),
                        (b"content-length", str(len(payload)).encode()),
                    ],
                }
            )
            await send({"type": "http.response.body", "body": payload})
            return

        replayed = False

        async def replay():
            nonlocal replayed
            if not replayed:
                replayed = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        await self.app(scope, replay, send)

    def _check(self, scope, body: bytes) -> str | None:
        try:
            data = json.loads(body or b"null")
        except ValueError:
            return None
        if not isinstance(data, dict) or not isinstance(data.get("request"), dict):
            return None
        if data["request"].get("advanced") is None:
            return None
        tenant_id = data.get("tenant_id", "demo")
        if not isinstance(tenant_id, str):
            return None  # FastAPI answers 422
        try:
            raw = self.load_tenant_raw(tenant_id)
        except HTTPException:
            return None  # unknown tenant: the handler answers 404
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        token = headers.get(TOKEN_HEADER.lower())
        if not _cfg(raw).get("enabled") or not token_valid(token, tenant_id):
            return MSG_TOKEN_REQUIRED
        return None


def install_advanced_mode(app, load_tenant_raw: Callable[[str], dict]) -> None:
    """Hook called once from api/main.py: installer endpoints + the guard.

    The guard is appended as the innermost user middleware so CORS headers
    still wrap its 403 responses."""
    from starlette.middleware import Middleware

    app.include_router(build_router(load_tenant_raw))
    app.user_middleware.append(Middleware(AdvancedGuardMiddleware, load_tenant_raw=load_tenant_raw))


def build_router(load_tenant_raw: Callable[[str], dict]) -> APIRouter:
    router = APIRouter()

    @router.get("/api/v1/tenants/{tenant_id}/installer", response_model=InstallerStatus)
    def installer_status(tenant_id: str) -> InstallerStatus:
        return status_for(load_tenant_raw(tenant_id))

    @router.post("/api/v1/tenants/{tenant_id}/installer/verify", response_model=VerifyResponse)
    def installer_verify(tenant_id: str, body: VerifyRequest, request: Request) -> VerifyResponse:
        raw = load_tenant_raw(tenant_id)  # 404 on unknown tenant
        status = status_for(raw)
        if not status.enabled:
            raise HTTPException(status_code=403, detail=MSG_NOT_ENABLED)
        if not status.available:
            raise HTTPException(status_code=503, detail=status.message)
        client = request.client.host if request.client else "unknown"
        key = (tenant_id, client)
        if limiter.blocked(key):
            raise HTTPException(status_code=429, detail=MSG_RATE_LIMIT)
        given = hashlib.sha256(body.key.encode("utf-8")).hexdigest()
        expected = _expected_digest(_cfg(raw)) or ""
        if not hmac.compare_digest(given, expected):
            limiter.record_failure(key)
            raise HTTPException(status_code=403, detail=MSG_WRONG_KEY)
        return issue_token(tenant_id)

    return router
