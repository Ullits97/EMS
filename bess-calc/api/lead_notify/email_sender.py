"""Danish lead-notification email over SMTP (stdlib smtplib).

SMTP settings come only from env vars, never from tenant config:
    SMTP_HOST (required to send), SMTP_PORT (default 587, or 465 with SMTP_SSL=1),
    SMTP_USER / SMTP_PASSWORD (optional login), SMTP_FROM (sender address),
    SMTP_SSL=1 (implicit TLS), SMTP_STARTTLS=0 (disable STARTTLS, e.g. local relay),
    SMTP_TIMEOUT_S (default 10).
Customer-supplied fields only ever go into the body; the (validated) customer
email is used as Reply-To so the installer can answer directly.
"""

from __future__ import annotations

import logging
import os
import re
import smtplib
import time
from dataclasses import dataclass
from email.message import EmailMessage
from typing import Callable

from ..leads import LeadContact, LeadSummary
from .payload import email_body_da, email_subject_da

logger = logging.getLogger("bess-calc.lead_notify.email")

_ADDRESS_RE = re.compile(r"^[A-Za-z0-9._%+'-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")


@dataclass
class SmtpSettings:
    host: str
    port: int
    user: str | None
    password: str | None
    sender: str
    use_ssl: bool
    starttls: bool
    timeout_s: float

    @classmethod
    def from_env(cls) -> "SmtpSettings | None":
        host = os.environ.get("SMTP_HOST")
        if not host:
            return None
        use_ssl = os.environ.get("SMTP_SSL", "0") == "1"
        user = os.environ.get("SMTP_USER") or None
        return cls(
            host=host,
            port=int(os.environ.get("SMTP_PORT", "465" if use_ssl else "587")),
            user=user,
            password=os.environ.get("SMTP_PASSWORD") or None,
            sender=os.environ.get("SMTP_FROM") or user or "noreply@bess-calc.local",
            use_ssl=use_ssl,
            starttls=not use_ssl and os.environ.get("SMTP_STARTTLS", "1") != "0",
            timeout_s=float(os.environ.get("SMTP_TIMEOUT_S", "10")),
        )


@dataclass
class EmailResult:
    ok: bool
    attempts: int
    error: str | None = None


def _safe_address(value: str) -> str:
    if any(ch in value for ch in "\r\n\0") or not _ADDRESS_RE.match(value):
        raise ValueError("unsafe email address")
    return value


def build_message(
    sender: str, recipients: list[str], lead_id: int, contact: LeadContact, summary: LeadSummary,
    test: bool = False,
) -> EmailMessage:
    msg = EmailMessage()
    msg["Subject"] = email_subject_da(lead_id, test=test)
    msg["From"] = _safe_address(sender)
    msg["To"] = ", ".join(_safe_address(r) for r in recipients)
    if contact.email:
        try:
            msg["Reply-To"] = _safe_address(contact.email)
        except ValueError:
            pass
    msg.set_content(email_body_da(lead_id, contact, summary, test=test))
    return msg


def _send_once(settings: SmtpSettings, msg: EmailMessage) -> None:
    smtp_cls = smtplib.SMTP_SSL if settings.use_ssl else smtplib.SMTP
    with smtp_cls(settings.host, settings.port, timeout=settings.timeout_s) as smtp:
        if settings.starttls:
            smtp.starttls()
        if settings.user and settings.password:
            smtp.login(settings.user, settings.password)
        smtp.send_message(msg)


def send(
    recipients: list[str],
    lead_id: int,
    contact: LeadContact,
    summary: LeadSummary,
    *,
    max_attempts: int = 3,
    backoff_s: float = 2.0,
    test: bool = False,
    settings: SmtpSettings | None = None,
    sleep: Callable[[float], None] | None = None,
) -> EmailResult:
    sleep = sleep or time.sleep
    settings = settings or SmtpSettings.from_env()
    if settings is None:
        msg = "SMTP_HOST is not set; email not sent"
        logger.warning("Lead email: %s (lead %s)", msg, lead_id)
        return EmailResult(ok=False, attempts=0, error=msg)
    if not recipients:
        msg = "no recipients configured; email not sent"
        logger.error("Lead email: %s (lead %s)", msg, lead_id)
        return EmailResult(ok=False, attempts=0, error=msg)
    try:
        message = build_message(settings.sender, recipients, lead_id, contact, summary, test=test)
    except ValueError as exc:
        logger.error("Lead email: invalid address for lead %s: %s", lead_id, exc)
        return EmailResult(ok=False, attempts=0, error=str(exc))

    error: str | None = None
    for attempt in range(1, max_attempts + 1):
        try:
            _send_once(settings, message)
        except smtplib.SMTPAuthenticationError as exc:
            error = f"authentication failed: {exc.smtp_code}"
            break  # retrying will not help
        except (smtplib.SMTPException, OSError) as exc:
            error = f"{type(exc).__name__}: {exc}"
            if attempt < max_attempts:
                delay = min(backoff_s * (2 ** (attempt - 1)), 60.0)
                logger.warning(
                    "Lead email attempt %d/%d failed for lead %s (%s); retrying in %.1fs",
                    attempt, max_attempts, lead_id, error, delay,
                )
                sleep(delay)
            continue
        logger.info("Lead email sent for lead %s (attempt %d)", lead_id, attempt)
        return EmailResult(ok=True, attempts=attempt)

    logger.error("Lead email failed for lead %s: %s", lead_id, error)
    return EmailResult(ok=False, attempts=attempt, error=error)
