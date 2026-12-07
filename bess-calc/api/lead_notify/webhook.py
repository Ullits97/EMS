"""Signed webhook delivery (stdlib urllib only — no new dependency).

Signature scheme (documented for receivers in PAYLOAD.md):

    X-BessCalc-Timestamp: <unix seconds>
    X-BessCalc-Signature: sha256=<hex HMAC-SHA256(secret, f"{timestamp}.{raw_body}")>

Retries: network errors, timeouts, HTTP 408/425/429 and 5xx are retried with
exponential backoff (backoff_s * 2**(attempt-1), capped at 60 s; a numeric
Retry-After header up to 60 s is honoured). Other 4xx are permanent failures.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable

from .config import WebhookConfig

logger = logging.getLogger("bess-calc.lead_notify.webhook")

SIGNATURE_HEADER = "X-BessCalc-Signature"
TIMESTAMP_HEADER = "X-BessCalc-Timestamp"
EVENT_HEADER = "X-BessCalc-Event"
DELIVERY_HEADER = "X-BessCalc-Delivery"
USER_AGENT = "bess-calc-lead-notify/1"

MAX_BACKOFF_S = 60.0
_RETRYABLE_STATUS = {408, 425, 429}


@dataclass
class DeliveryResult:
    ok: bool
    attempts: int
    status: int | None = None
    error: str | None = None


def encode_body(payload: dict[str, Any]) -> bytes:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def sign(secret: str, timestamp: int, body: bytes) -> str:
    mac = hmac.new(secret.encode("utf-8"), f"{timestamp}.".encode("ascii") + body, hashlib.sha256)
    return "sha256=" + mac.hexdigest()


def verify(secret: str, timestamp: str, body: bytes, signature: str, tolerance_s: int = 300,
           now: float | None = None) -> bool:
    """Reference receiver-side check (also used by tests)."""
    try:
        ts = int(timestamp)
    except (TypeError, ValueError):
        return False
    if abs((now if now is not None else time.time()) - ts) > tolerance_s:
        return False
    return hmac.compare_digest(sign(secret, ts, body), signature)


def build_headers(payload: dict[str, Any], body: bytes, secret: str, timestamp: int) -> dict[str, str]:
    return {
        "Content-Type": "application/json; charset=utf-8",
        "User-Agent": USER_AGENT,
        EVENT_HEADER: str(payload.get("event", "")),
        DELIVERY_HEADER: str(payload.get("delivery_id", "")),
        TIMESTAMP_HEADER: str(timestamp),
        SIGNATURE_HEADER: sign(secret, timestamp, body),
    }


def _post(url: str, body: bytes, headers: dict[str, str], timeout: float) -> tuple[int, dict[str, str]]:
    """One POST. Returns (status, headers); raises OSError on network errors."""
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 (scheme validated)
            return resp.status, dict(resp.headers)
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers or {})


def _retry_after(headers: dict[str, str]) -> float | None:
    for key, value in headers.items():
        if key.lower() == "retry-after":
            try:
                return min(max(float(value), 0.0), MAX_BACKOFF_S)
            except ValueError:
                return None
    return None


def deliver(
    cfg: WebhookConfig,
    payload: dict[str, Any],
    *,
    post: Callable[[str, bytes, dict[str, str], float], tuple[int, dict[str, str]]] | None = None,
    sleep: Callable[[float], None] | None = None,
    clock: Callable[[], float] | None = None,
) -> DeliveryResult:
    # Resolved at call time so tests can patch the module attributes.
    post = post or _post
    sleep = sleep or time.sleep
    clock = clock or time.time
    secret = cfg.secret()
    if not secret:
        msg = f"signing secret env var {cfg.secret_env} is not set; webhook not sent"
        logger.error("Lead webhook: %s", msg)
        return DeliveryResult(ok=False, attempts=0, error=msg)

    body = encode_body(payload)
    lead_ref = payload.get("lead_id")
    last_status: int | None = None
    last_error: str | None = None

    for attempt in range(1, cfg.max_attempts + 1):
        timestamp = int(clock())
        headers = build_headers(payload, body, secret, timestamp)
        delay: float | None = None
        try:
            status, resp_headers = post(cfg.url, body, headers, cfg.timeout_s)
        except Exception as exc:  # network error / timeout
            last_status, last_error = None, f"{type(exc).__name__}: {exc}"
            retryable = True
        else:
            last_status = status
            if 200 <= status < 300:
                logger.info("Lead webhook delivered (lead %s, attempt %d, HTTP %d)", lead_ref, attempt, status)
                return DeliveryResult(ok=True, attempts=attempt, status=status)
            last_error = f"HTTP {status}"
            retryable = status in _RETRYABLE_STATUS or status >= 500
            delay = _retry_after(resp_headers)

        if not retryable or attempt == cfg.max_attempts:
            break
        if delay is None:
            delay = min(cfg.backoff_s * (2 ** (attempt - 1)), MAX_BACKOFF_S)
        logger.warning(
            "Lead webhook attempt %d/%d failed for lead %s (%s); retrying in %.1fs",
            attempt, cfg.max_attempts, lead_ref, last_error, delay,
        )
        sleep(delay)

    logger.error("Lead webhook failed for lead %s after %d attempt(s): %s", lead_ref, attempt, last_error)
    return DeliveryResult(ok=False, attempts=attempt, status=last_status, error=last_error)
