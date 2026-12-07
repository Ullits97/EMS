"""Optional per-tenant tax-deduction feature (opt-in, default off).

Tenant YAML (api/tenants/<id>.yaml):

    tax_deduction: true              # flag; default false
    tax_deduction_settings:          # optional
      labour_share_battery: 0.15     # labour share of the installed battery price
      labour_share_pv: 0.25          # labour share of the installed PV price
      subsidies:                     # generic subsidy/discount lines (battery)
        - label_da: "Kampagnerabat"
          amount_dkk: 2000
        - label_da: "Tilskud fra forsyning"
          pct_of_battery_price: 5

With the flag off (or absent) any `tax_deduction` block a client sends is
dropped, so the result is byte-identical to a request without it, and the
catalog has no `tax_deduction` field. With the flag on, the client chooses
only `haandvaerkerfradrag`, `adults` (and `install_year`); labour shares and
subsidies always come from the tenant's settings.
"""

from __future__ import annotations

from besscalc.models import SimulationRequest
from besscalc.tax_deduction import load_tax_deduction_config, parameters_for_year
from besscalc.tax_deduction_models import MAX_ADULTS, SubsidyLine, TaxDeductionSpec
from pydantic import BaseModel, Field


class TaxDeductionSettings(BaseModel):
    labour_share_battery: float | None = Field(default=None, ge=0, le=1)
    labour_share_pv: float | None = Field(default=None, ge=0, le=1)
    subsidies: list[SubsidyLine] = Field(default_factory=list, max_length=5)


class TaxDeductionOffer(BaseModel):
    """Public catalog projection (only present when the tenant flag is on)."""

    enabled: bool = True
    max_adults: int = MAX_ADULTS
    labour_share_battery: float
    labour_share_pv: float
    cap_per_person_dkk: float
    tax_value_rate: float
    parameters_verified: bool
    battery_requires_pv: bool
    subsidies: list[SubsidyLine]


def tax_deduction_enabled(raw_tenant: dict) -> bool:
    return raw_tenant.get("tax_deduction") is True


def _settings(raw_tenant: dict) -> TaxDeductionSettings:
    return TaxDeductionSettings(**(raw_tenant.get("tax_deduction_settings") or {}))


def tax_deduction_offer(raw_tenant: dict, year: int | None = None) -> TaxDeductionOffer | None:
    if not tax_deduction_enabled(raw_tenant):
        return None
    from besscalc.data import load_defaults

    settings = _settings(raw_tenant)
    shares = load_tax_deduction_config()["haandvaerkerfradrag"].get("labour_share_default", {})
    params = parameters_for_year(year or int(load_defaults()["start_year"]))
    return TaxDeductionOffer(
        labour_share_battery=(
            settings.labour_share_battery
            if settings.labour_share_battery is not None
            else float(shares.get("battery", 0.0))
        ),
        labour_share_pv=(
            settings.labour_share_pv
            if settings.labour_share_pv is not None
            else float(shares.get("pv", 0.0))
        ),
        cap_per_person_dkk=params.cap_per_person_dkk,
        tax_value_rate=params.tax_value_rate,
        parameters_verified=params.verified and params.eligibility_verified,
        battery_requires_pv=params.battery_requires_pv,
        subsidies=settings.subsidies,
    )


def apply_tenant_tax_deduction(raw_tenant: dict, request: SimulationRequest) -> SimulationRequest:
    """Gate the request's tax_deduction block on the tenant flag and inject
    the tenant's labour shares and subsidies."""
    if request.tax_deduction is None:
        return request
    if not tax_deduction_enabled(raw_tenant):
        return request.model_copy(update={"tax_deduction": None})
    settings = _settings(raw_tenant)
    client = request.tax_deduction
    spec = TaxDeductionSpec(
        haandvaerkerfradrag=client.haandvaerkerfradrag,
        adults=client.adults,
        install_year=client.install_year,
        labour_share_battery=settings.labour_share_battery,
        labour_share_pv=settings.labour_share_pv,
        subsidies=settings.subsidies,
    )
    return request.model_copy(update={"tax_deduction": spec})
