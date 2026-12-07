"""Installer ("advanced mode") access control.

Opt-in per tenant via an `advanced_mode` block in `api/tenants/<id>.yaml`
(TenantConfig.advanced_mode, never exposed via GET /catalog):

    advanced_mode:
      enabled: true
      key_sha256: "<hex sha256 of the installer key>"   # or:
      key_env: "BESSCALC_DEMO_INSTALLER_KEY"            # plaintext key read from env

Flow: the widget POSTs the key to /api/v1/tenants/{id}/installer/verify,
which compares it in constant time and returns a short-lived HMAC-signed
token (secret from env BESSCALC_INSTALLER_SECRET). Simulation endpoints
(/simulate, /sensitivity, /simulate/batch, lead submission) accept requests
that use installer-only inputs (an `advanced` block, or the physics fields it
resolves to, see besscalc.advanced.advanced_requested) only with a valid
token for the same tenant in the X-Installer-Token header; otherwise 403.
Nothing is persisted.

If BESSCALC_INSTALLER_SECRET is unset, installer mode is disabled (verify
answers 503 with a clear Danish message) — never a silent fallback secret.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import threading
import time
from collections import defaultdict, deque
from typing import Callable, Iterable

from besscalc.advanced import advanced_requested
from besscalc.models import SimulationRequest
from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator
from starlette.exceptions import HTTPException

SECRET_ENV = "BESSCALC_INSTALLER_SECRET"
TOKEN_TTL_SECONDS = 2 * 60 * 60
TOKEN_HEADER = "X-Installer-Token"

# Simple in-memory rate limit on failed verify attempts, per (tenant, client).
MAX_FAILURES = 5
FAILURE_WINDOW_SECONDS = 10 * 60

MSG_NOT_ENABLED = "Installatørtilstand er ikke aktiveret for denne forhandler."
MSG_NO_SECRET = (
    f"Installatørtilstand er slået fra på serveren (miljøvariablen {SECRET_ENV} er ikke sat)."
)
MIN_SECRET_LENGTH = 16
MIN_KEY_LENGTH = 16
MSG_WEAK_SECRET = (
    f"Installatørtilstand er slået fra på serveren ({SECRET_ENV} er kortere end "
    f"{MIN_SECRET_LENGTH} tegn)."
)
MSG_NO_KEY = "Installatørtilstand mangler en nøgle i serverens konfiguration."
MSG_WRONG_KEY = "Forkert installatørnøgle."
MSG_RATE_LIMIT = "For mange forkerte forsøg. Prøv igen om lidt."
MSG_TOKEN_REQUIRED = "Avancerede parametre kræver installatøradgang (gyldig X-Installer-Token)."

_ENV_NAME_RE = re.compile(r"^[A-Z][A-Z0-9_]{0,127}$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$")
MAX_TOKEN_LENGTH = 512


class AdvancedModeConfig(BaseModel):
    """advanced-mode hook: internal tenant settings (`advanced_mode:` block)."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    key_sha256: str | None = None
    key_env: str | None = None

    @field_validator("key_sha256")
    @classmethod
    def _digest(cls, value: str | None) -> str | None:
        if value is not None and not _SHA256_RE.match(value.strip().lower()):
            raise ValueError("key_sha256 must be a 64-char hex SHA-256 digest")
        return value.strip().lower() if value else value

    @field_validator("key_env")
    @classmethod
    def _env_name(cls, value: str | None) -> str | None:
        if value is not None and not _ENV_NAME_RE.match(value):
            raise ValueError("key_env must be an UPPER_SNAKE_CASE environment variable name")
        return value

    def expected_digest(self) -> str | None:
        """Hex sha256 of the configured key, from key_sha256 or key_env."""
        if self.key_sha256:
            return self.key_sha256
        # Same rule as the leads key: env keys shorter than 16 chars disable
        # access (verify is only rate-limited per IP, so short keys are guessable).
        if self.key_env and len(os.environ.get(self.key_env, "")) >= MIN_KEY_LENGTH:
            return hashlib.sha256(os.environ[self.key_env].encode("utf-8")).hexdigest()
        return None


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
    """Signing secret, or None when unset or too short to resist guessing
    (a guessed secret lets anyone mint tokens for every tenant)."""
    value = os.environ.get(SECRET_ENV, "")
    return value.encode("utf-8") if len(value) >= MIN_SECRET_LENGTH else None


def _cfg(tenant) -> AdvancedModeConfig:
    return getattr(tenant, "advanced_mode", None) or AdvancedModeConfig()


def status_for(tenant) -> InstallerStatus:
    cfg = _cfg(tenant)
    if not cfg.enabled:
        return InstallerStatus(enabled=False, available=False, message=MSG_NOT_ENABLED)
    if _secret() is None:
        message = MSG_WEAK_SECRET if os.environ.get(SECRET_ENV) else MSG_NO_SECRET
        return InstallerStatus(enabled=True, available=False, message=message)
    if cfg.expected_digest() is None:
        return InstallerStatus(enabled=True, available=False, message=MSG_NO_KEY)
    return InstallerStatus(enabled=True, available=True)


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _sign(secret: bytes, payload: str, key_digest: str) -> str:
    # The signature also covers the tenant's current key digest, so rotating
    # the installer key revokes every token issued for the old key.
    message = payload if not key_digest else f"{payload}|{key_digest}"
    return _b64(hmac.new(secret, message.encode("ascii"), hashlib.sha256).digest())


def issue_token(tenant_id: str, now: float | None = None, key_digest: str = "") -> VerifyResponse:
    secret = _secret()
    if secret is None:
        raise HTTPException(status_code=503, detail=MSG_NO_SECRET)
    exp = int((now if now is not None else time.time()) + TOKEN_TTL_SECONDS)
    payload = _b64(json.dumps({"t": tenant_id, "exp": exp}, separators=(",", ":")).encode())
    sig = _sign(secret, payload, key_digest)
    return VerifyResponse(token=f"{payload}.{sig}", expires_at=exp)


def token_valid(
    token: str | None, tenant_id: str, now: float | None = None, key_digest: str = ""
) -> bool:
    secret = _secret()
    if not token or secret is None or token.count(".") != 1:
        return False
    # Untrusted header: non-ASCII made encode()/compare_digest() raise (500).
    if len(token) > MAX_TOKEN_LENGTH or not _TOKEN_RE.match(token):
        return False
    payload, sig = token.split(".")
    if not hmac.compare_digest(sig, _sign(secret, payload, key_digest)):
        return False
    try:
        data = json.loads(_unb64(payload))
    except (ValueError, json.JSONDecodeError):
        return False
    if not isinstance(data, dict):
        return False
    current = now if now is not None else time.time()
    return data.get("t") == tenant_id and int(data.get("exp", 0)) > current


_MAX_TRACKED_FAILURE_KEYS = 50_000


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
            # Lookup only: never create an entry for a client without failures
            # (every verify call used to add one, growing memory without bound).
            if key not in self._failures:
                return False
            q = self._prune(key, time.time())
            if not q:
                del self._failures[key]
                return False
            return len(q) >= MAX_FAILURES

    def record_failure(self, key: tuple[str, str]) -> None:
        with self._lock:
            now = time.time()
            if key not in self._failures and len(self._failures) >= _MAX_TRACKED_FAILURE_KEYS:
                self._evict(now)
            self._prune(key, now).append(now)

    def _evict(self, now: float) -> None:
        stale = [k for k, q in self._failures.items() if not q or now - q[-1] > FAILURE_WINDOW_SECONDS]
        for k in stale:
            del self._failures[k]
        if len(self._failures) >= _MAX_TRACKED_FAILURE_KEYS:
            self._failures.clear()

    def __len__(self) -> int:
        return len(self._failures)

    def reset(self) -> None:
        with self._lock:
            self._failures.clear()


limiter = _FailureLimiter()


def require_installer(
    tenant, tenant_id: str, http: Request, requests: Iterable[SimulationRequest]
) -> None:
    """403 unless every installer-only request carries a valid token for an
    advanced-mode tenant. Plain requests need nothing (and are untouched)."""
    if not any(advanced_requested(r) for r in requests):
        return
    token = http.headers.get(TOKEN_HEADER)
    cfg = _cfg(tenant)
    digest = cfg.expected_digest() or ""
    if not cfg.enabled or not digest or not token_valid(token, tenant_id, key_digest=digest):
        raise _forbidden(MSG_TOKEN_REQUIRED)


def _forbidden(message: str) -> HTTPException:
    from .main import ApiError  # local: main imports this module

    return ApiError(403, message)


def install_advanced_mode(app, load_tenant: Callable[[str], object]) -> None:
    """Hook called once from api.main.create_app with its tenant loader
    (404/500 ApiErrors for unknown/invalid tenants): the installer endpoints.
    The token check itself runs in the simulation handlers (require_installer)."""
    app.include_router(build_router(load_tenant))


def build_router(load_tenant: Callable[[str], object]) -> APIRouter:
    from .main import ApiError  # local: main imports this module

    router = APIRouter()

    @router.get("/api/v1/tenants/{tenant_id}/installer", response_model=InstallerStatus)
    def installer_status(tenant_id: str) -> InstallerStatus:
        return status_for(load_tenant(tenant_id))

    @router.post("/api/v1/tenants/{tenant_id}/installer/verify", response_model=VerifyResponse)
    def installer_verify(tenant_id: str, body: VerifyRequest, request: Request) -> VerifyResponse:
        tenant = load_tenant(tenant_id)  # 404 on unknown tenant
        status = status_for(tenant)
        if not status.enabled:
            raise ApiError(403, MSG_NOT_ENABLED)
        if not status.available:
            raise ApiError(503, status.message or MSG_NO_KEY, code="installer_unavailable")
        from .main import client_ip  # local: main imports this module

        # Same client identity as every other limiter (honours
        # BESSCALC_TRUST_PROXY_HEADERS), so behind a reverse proxy one
        # attacker cannot lock every installer of the tenant out.
        key = (tenant_id, client_ip(request, request.app.state.settings))
        if limiter.blocked(key):
            raise ApiError(429, MSG_RATE_LIMIT)
        given = hashlib.sha256(body.key.encode("utf-8")).hexdigest()
        expected = _cfg(tenant).expected_digest() or ""
        if not hmac.compare_digest(given, expected):
            limiter.record_failure(key)
            raise ApiError(403, MSG_WRONG_KEY)
        try:
            return issue_token(tenant_id, key_digest=expected)
        except HTTPException as exc:
            raise ApiError(exc.status_code, str(exc.detail)) from None

    return router
