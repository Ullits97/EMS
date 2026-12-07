"""Webhook payload + Danish email text for a new lead.

The payload is deliberately flat (one level, snake_case, stable keys) so it
maps 1:1 to fields in Zapier "Catch Hook" / Make "Custom webhook" without
any line-item or nested-path handling. See PAYLOAD.md / payload.schema.json.
Bump SCHEMA_VERSION on any breaking change; adding keys is non-breaking.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from ..leads import LeadContact, LeadSummary

SCHEMA_VERSION = 1
EVENT_LEAD_CREATED = "lead.created"


def build_payload(
    tenant_id: str,
    lead_id: int,
    contact: LeadContact,
    summary: LeadSummary,
    *,
    include_contact: bool = True,
    test: bool = False,
    delivery_id: str | None = None,
    sent_at: str | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "event": EVENT_LEAD_CREATED,
        "delivery_id": delivery_id or str(uuid.uuid4()),
        "sent_at": sent_at or datetime.now(timezone.utc).isoformat(),
        "test": test,
        "tenant_id": tenant_id,
        "lead_id": int(lead_id),
        "lead_created_at": summary.created_at,
        "contact_name": contact.name if include_contact else None,
        "contact_phone": contact.phone if include_contact else None,
        "contact_email": contact.email if include_contact else None,
        "annual_kwh": summary.annual_kwh,
        "battery_name": summary.battery_name,
        "pv_kwp": summary.pv_kwp,
        "annual_savings_dkk_low": summary.annual_savings_dkk_low,
        "annual_savings_dkk_high": summary.annual_savings_dkk_high,
        "npv_dkk": summary.npv_dkk,
        "payback_years_low": summary.payback_years_low,
        "payback_years_high": summary.payback_years_high,
    }
    payload["summary_da"] = summary_text_da(lead_id, contact if include_contact else None, summary)
    return payload


def _kr(value: float) -> str:
    # Danish thousands separator: 52.000
    return f"{value:,.0f}".replace(",", ".")


def _years(value: float) -> str:
    return f"{value:.1f}".replace(".", ",")


def summary_text_da(lead_id: int, contact: LeadContact | None, summary: LeadSummary) -> str:
    pv_line = f"{_years(summary.pv_kwp)} kWp" if summary.pv_kwp else "Ingen solceller"
    if summary.payback_years_low is not None and summary.payback_years_high is not None:
        payback = f"{_years(summary.payback_years_low)}-{_years(summary.payback_years_high)} år"
    else:
        payback = "tjener sig ikke hjem inden for batteriets levetid"
    lines = [f"Nyt lead fra batteriberegneren (nr. {int(lead_id)})", ""]
    if contact is not None:
        lines += [
            "Kontaktoplysninger",
            f"  Navn: {contact.name or '-'}",
            f"  Telefon: {contact.phone or '-'}",
            f"  Email: {contact.email or '-'}",
            "",
        ]
    lines += [
        "Beregning",
        f"  Årligt forbrug: {_kr(summary.annual_kwh)} kWh",
        f"  Solceller: {pv_line}",
        f"  Batteri: {summary.battery_name}",
        (
            f"  Forventet besparelse: {_kr(summary.annual_savings_dkk_low)}-"
            f"{_kr(summary.annual_savings_dkk_high)} kr. om året"
        ),
        f"  Nutidsværdi: {_kr(summary.npv_dkk)} kr.",
        f"  Tilbagebetalingstid: {payback}",
    ]
    return "\n".join(lines)


def email_subject_da(lead_id: int, test: bool = False) -> str:
    prefix = "[TEST] " if test else ""
    return f"{prefix}Nyt lead fra batteriberegneren (nr. {int(lead_id)})"


def email_body_da(lead_id: int, contact: LeadContact, summary: LeadSummary, test: bool = False) -> str:
    intro = "Hej,\n\nEn kunde har udfyldt kontaktformularen i batteriberegneren.\n\n"
    if test:
        intro = (
            "Hej,\n\nDette er en testmeddelelse sendt fra kommandolinjen. "
            "Oplysningerne nedenfor er fiktive.\n\n"
        )
    outro = (
        "\n\nKontakt gerne kunden hurtigst muligt. Tallene er estimater fra "
        "beregneren og ikke et bindende tilbud.\n\n"
        "Venlig hilsen\nBatteriberegneren\n"
    )
    return intro + summary_text_da(lead_id, contact, summary) + outro


def sample_lead() ->tuple[int, LeadContact, LeadSummary]:
    """Fictitious lead used by the test-notification CLI."""
    contact = LeadContact(name="Test Testesen", phone="+45 12 34 56 78", email="test@example.dk")
    summary = LeadSummary(
        id=0,
        created_at=datetime.now(timezone.utc).isoformat(),
        name=contact.name,
        phone=contact.phone,
        email=contact.email,
        annual_kwh=5500.0,
        battery_name="Standard 10 kWh",
        pv_kwp=6.0,
        annual_savings_dkk_low=3200.0,
        annual_savings_dkk_high=4100.0,
        npv_dkk=8500.0,
        payback_years_low=11.5,
        payback_years_high=14.0,
    )
    return 0, contact, summary
