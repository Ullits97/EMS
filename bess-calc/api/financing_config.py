"""Optional per-tenant financing defaults (tenant YAML `financing:` block).

Public-safe: the whole block is exposed via GET /catalog as `financing`
when `offered: true`; omitted from the catalog response otherwise (so
tenants without the block get byte-identical catalog output).

Example (api/tenants/<id>.yaml):

    financing:
      offered: true
      default_interest_rate_pct: 6.95   # fixed debitorrente, % p.a.
      terms_years: [5, 10, 15]
      default_term_years: 10
      default_down_payment_pct: 0       # % of the financed price
      establishment_fee_dkk: 1500       # stiftelsesomkostninger, added to the loan
      partner_name: "Eksempel Finans A/S"
      partner_text_da: "Finansiering formidles af ..."
      partner_text_en: "Financing is arranged by ..."   # optional, English UI
"""

from __future__ import annotations

from besscalc.financing import MAX_ESTABLISHMENT_FEE_DKK, MAX_INTEREST_RATE, MAX_TERM_YEARS
from pydantic import BaseModel, ConfigDict, Field, model_validator


class FinancingOffer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    offered: bool = False
    default_interest_rate_pct: float = Field(default=7.0, ge=0, le=MAX_INTEREST_RATE * 100)
    terms_years: list[int] = Field(default_factory=lambda: [5, 10, 15], min_length=1)
    default_term_years: int | None = None
    default_down_payment_pct: float = Field(default=0.0, ge=0, lt=100)
    establishment_fee_dkk: float = Field(default=0.0, ge=0, le=MAX_ESTABLISHMENT_FEE_DKK)
    partner_name: str | None = Field(default=None, max_length=120)
    partner_text_da: str | None = Field(default=None, max_length=600)
    partner_text_en: str | None = Field(default=None, max_length=600)

    @model_validator(mode="after")
    def _check_terms(self) -> FinancingOffer:
        if any(t < 1 or t > MAX_TERM_YEARS for t in self.terms_years):
            raise ValueError(f"terms_years must be within 1..{MAX_TERM_YEARS}")
        self.terms_years = sorted(set(self.terms_years))
        if self.default_term_years is None:
            self.default_term_years = self.terms_years[len(self.terms_years) // 2]
        elif self.default_term_years not in self.terms_years:
            raise ValueError("default_term_years must be one of terms_years")
        return self


def financing_offer(tenant) -> FinancingOffer | None:
    """Financing offer of a TenantConfig (or raw YAML dict), or None when the
    tenant doesn't offer financing."""
    if isinstance(tenant, dict):
        block = tenant.get("financing")
        offer = FinancingOffer(**block) if block else None
    else:
        offer = tenant.financing
    return offer if offer is not None and offer.offered else None
