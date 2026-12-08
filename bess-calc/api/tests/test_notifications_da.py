"""Lead e-mail body uses Danish number formatting."""

import re

from api.leads import LeadContact, LeadSummary
from api.notifications import _format_body


def _summary(**overrides) -> LeadSummary:
    data = dict(
        id=1,
        created_at="2026-01-01T00:00:00Z",
        name="Test",
        phone=None,
        email=None,
        annual_kwh=12500.0,
        battery_name="Standard 10 kWh",
        pv_kwp=6.5,
        annual_savings_dkk_low=3456.4,
        annual_savings_dkk_high=4567.8,
        npv_dkk=12345.6,
        payback_years_low=9.25,
        payback_years_high=11.5,
    )
    data.update(overrides)
    return LeadSummary(**data)


def test_body_uses_danish_numbers():
    body = _format_body(1, LeadContact(name="Test"), _summary())
    assert "12.500 kWh/år" in body
    assert "6,5 kWp" in body
    assert "3.456–4.568 kr./år" in body
    assert "12.346 kr." in body
    assert re.search(r"9,[23]–11,5 år", body)
    assert not re.search(r"\d\.\d(?!\d\d(?:\D|$))", body)


def test_body_payback_open_ended():
    body = _format_body(1, LeadContact(name="Test"), _summary(payback_years_high=None))
    assert "år eller mere" in body
    body = _format_body(1, LeadContact(name="Test"), _summary(payback_years_low=None))
    assert "over batteriets levetid" in body
