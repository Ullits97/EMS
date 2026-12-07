"""Outbound email for new-lead notifications, stdlib smtplib only.

No third-party dependency: SMTP config comes from env vars
(SMTP_HOST/PORT/USER/PASSWORD/FROM, SMTP_SSL=1 for implicit TLS on 465).
If SMTP_HOST is unset, sending is skipped (logged) rather than failing the
request — keeps local dev/demo working without a real mail account configured.

Header safety: every header value is checked for CR/LF and must be a single
plain address; customer-supplied contact fields only ever go into the body
(and the already-validated email into Reply-To). Logs carry the lead id
only, never contact details.
"""

from __future__ import annotations

import logging
import os
import re
import smtplib
import ssl
from email.message import EmailMessage

from .leads import LeadContact, LeadSummary

logger = logging.getLogger("bess-calc.notifications")

_ADDRESS_RE = re.compile(r"^[A-Za-z0-9._%+'-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")


class HeaderInjectionError(ValueError):
    pass


def _safe_address(value: str, field: str) -> str:
    if any(ch in value for ch in "\r\n\0") or not _ADDRESS_RE.match(value):
        raise HeaderInjectionError(f"Unsafe value for email header {field}")
    return value


def build_message(
    notify_email: str, sender: str, lead_id: int, contact: LeadContact, summary: LeadSummary
) -> EmailMessage:
    msg = EmailMessage()
    msg["Subject"] = f"Nyt lead fra batteriberegneren (id {int(lead_id)})"
    msg["From"] = _safe_address(sender, "From")
    msg["To"] = _safe_address(notify_email, "To")
    if contact.email:
        try:
            msg["Reply-To"] = _safe_address(contact.email, "Reply-To")
        except HeaderInjectionError:
            pass
    msg.set_content(_format_body(lead_id, contact, summary))
    return msg


def _format_body(lead_id: int, contact: LeadContact, summary: LeadSummary) -> str:
    pv_line = f"{summary.pv_kwp:.1f} kWp" if summary.pv_kwp else "Ingen solceller"
    payback = (
        f"{summary.payback_years_low}-{summary.payback_years_high} år"
        if summary.payback_years_low is not None
        else "over batteriets levetid"
    )
    return (
        f"Nyt lead fra batteriberegneren (id {lead_id})\n\n"
        f"Navn: {contact.name or '-'}\n"
        f"Telefon: {contact.phone or '-'}\n"
        f"Email: {contact.email or '-'}\n\n"
        f"Forbrug: {summary.annual_kwh:.0f} kWh/år\n"
        f"Solceller: {pv_line}\n"
        f"Batteri: {summary.battery_name}\n"
        f"Besparelse: {summary.annual_savings_dkk_low:.0f}-{summary.annual_savings_dkk_high:.0f} kr./år\n"
        f"Nutidsværdi: {summary.npv_dkk:.0f} kr.\n"
        f"Tilbagebetalingstid: {payback}\n"
    )


def smtp_tls_context() -> ssl.SSLContext:
    """Certificate- and hostname-verifying context unless SMTP_TLS_VERIFY=0."""
    if os.environ.get("SMTP_TLS_VERIFY", "").strip().lower() in {"0", "false", "no", "off"}:
        logger.warning("SMTP_TLS_VERIFY=0: SMTP-serverens certifikat kontrolleres ikke")
        context = ssl.create_default_context()
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        return context
    return ssl.create_default_context()


def send_lead_notification(
    notify_email: str, lead_id: int, contact: LeadContact, summary: LeadSummary
) -> None:
    host = os.environ.get("SMTP_HOST")
    if not host:
        logger.warning("SMTP ikke konfigureret (SMTP_HOST mangler) — springer email over for lead %s", lead_id)
        return

    use_ssl = os.environ.get("SMTP_SSL", "").lower() in {"1", "true", "yes"}
    port = int(os.environ.get("SMTP_PORT", "465" if use_ssl else "587"))
    user = os.environ.get("SMTP_USER")
    password = os.environ.get("SMTP_PASSWORD")
    sender = os.environ.get("SMTP_FROM", user or "noreply@bess-calc.local")

    try:
        msg = build_message(notify_email, sender, lead_id, contact, summary)
    except HeaderInjectionError as exc:
        logger.error("Lead-notifikation for lead %s ikke sendt: %s", lead_id, exc)
        return

    # smtplib's default TLS context does not verify the server certificate,
    # so the SMTP password and the customer's contact data could be
    # intercepted by anyone on the path. Verify by default; SMTP_TLS_VERIFY=0
    # is an explicit escape hatch for a relay with a self-signed certificate.
    tls_context = smtp_tls_context()
    try:
        if use_ssl:
            smtp_cm = smtplib.SMTP_SSL(host, port, timeout=10, context=tls_context)
        else:
            smtp_cm = smtplib.SMTP(host, port, timeout=10)
        with smtp_cm as smtp:
            if not use_ssl:
                smtp.starttls(context=tls_context)
            if user and password:
                smtp.login(user, password)
            smtp.send_message(msg)
    except (smtplib.SMTPException, OSError) as exc:
        # No traceback: SMTP errors can echo recipient/sender addresses.
        logger.error(
            "Kunne ikke sende lead-notifikation for lead %s (%s)", lead_id, type(exc).__name__
        )
