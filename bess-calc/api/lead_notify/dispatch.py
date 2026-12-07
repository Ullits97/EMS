"""Glue between the lead endpoint and the senders.

`schedule_lead_notifications` is the only thing api/main.py calls. It returns
False (and does nothing) when the tenant has no notify config, so the legacy
`leads.notify_email` path in main.py stays exactly as before. When it returns
True it has queued `notify_new_lead` as a FastAPI background task — that runs
after the response is sent and never raises.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from ..leads import LeadContact, LeadSummary
from . import email_sender, webhook
from .config import NotifyConfig, NotifyConfigError, email_recipients, load_notify_config
from .payload import build_payload

logger = logging.getLogger("bess-calc.lead_notify")


@dataclass
class NotifyReport:
    webhook: webhook.DeliveryResult | None = None
    email: email_sender.EmailResult | None = None
    errors: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        results = [r for r in (self.webhook, self.email) if r is not None]
        return bool(results) and all(r.ok for r in results) and not self.errors


def notify_new_lead(
    tenant_id: str,
    lead_id: int,
    contact: LeadContact,
    summary: LeadSummary,
    *,
    cfg: NotifyConfig | None = None,
    test: bool = False,
    channels: tuple[str, ...] = ("webhook", "email"),
) -> NotifyReport:
    report = NotifyReport()
    try:
        cfg = cfg or load_notify_config(tenant_id)
        if cfg is None:
            report.errors.append(f"no lead-notification config for tenant {tenant_id!r}")
            return report
        if cfg.webhook is not None and "webhook" in channels:
            payload = build_payload(
                tenant_id, lead_id, contact, summary, include_contact=cfg.include_contact, test=test
            )
            report.webhook = webhook.deliver(cfg.webhook, payload)
        if cfg.email is not None and "email" in channels:
            report.email = email_sender.send(
                email_recipients(tenant_id, cfg),
                lead_id,
                contact,
                summary,
                max_attempts=cfg.email.max_attempts,
                backoff_s=cfg.email.backoff_s,
                test=test,
            )
    except Exception as exc:  # background task: never propagate
        logger.exception("Lead notification failed for tenant %s lead %s", tenant_id, lead_id)
        report.errors.append(f"{type(exc).__name__}: {exc}")
    return report


def schedule_lead_notifications(
    background, tenant_id: str, lead_id: int, contact: LeadContact, summary: LeadSummary
) -> bool:
    """Queue notifications if the tenant opted in. Returns True if queued."""
    try:
        cfg = load_notify_config(tenant_id)
    except NotifyConfigError as exc:
        logger.error("Invalid lead-notification config, falling back to legacy email: %s", exc)
        return False
    if cfg is None:
        return False
    background.add_task(_run_background, tenant_id, lead_id, contact, summary, cfg)
    return True


def _run_background(
    tenant_id: str, lead_id: int, contact: LeadContact, summary: LeadSummary, cfg: NotifyConfig
) -> None:
    notify_new_lead(tenant_id, lead_id, contact, summary, cfg=cfg)
