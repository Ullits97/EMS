"""Pydantic models for the optional tax-deduction feature.

Kept free of imports from `models.py` so `models.py` can reference these
types without an import cycle. Logic lives in `tax_deduction.py`.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

MAX_ADULTS = 6
MAX_SUBSIDY_LINES = 5


class SubsidyLine(BaseModel):
    """Generic subsidy/discount line, applied to the battery investment.

    Configured by the tenant (installer), e.g. a campaign discount or a
    municipal/utility subsidy. Fixed amount, percentage of the battery price,
    or both (summed).
    """

    label_da: str = Field(min_length=1, max_length=120)
    amount_dkk: float = Field(default=0.0, ge=0, le=1_000_000)
    pct_of_battery_price: float = Field(default=0.0, ge=0, le=100)


class TaxDeductionSpec(BaseModel):
    """Request block. Only honoured by the API when the tenant has
    `tax_deduction: true`; the API overwrites labour shares and subsidies
    with the tenant's own settings (clients cannot set them)."""

    haandvaerkerfradrag: bool = Field(
        default=False, description="Include håndværkerfradrag (user ticked the checkbox)"
    )
    adults: int = Field(
        default=1, ge=1, le=MAX_ADULTS, description="Adults in household (cap is per person)"
    )
    install_year: int | None = Field(
        default=None, ge=2000, le=2100,
        description="Year the labour is paid; selects dated parameters (default: start_year)",
    )
    labour_share_battery: float | None = Field(
        default=None, ge=0, le=1, description="Labour share of battery price; None = default"
    )
    labour_share_pv: float | None = Field(
        default=None, ge=0, le=1, description="Labour share of PV price; None = default"
    )
    subsidies: list[SubsidyLine] = Field(default_factory=list, max_length=MAX_SUBSIDY_LINES)


class DeductionParameters(BaseModel):
    """The dated håndværkerfradrag parameters actually used."""

    valid_from: str
    cap_per_person_dkk: float
    tax_value_rate: float
    source: str
    verified: bool
    battery_requires_pv: bool
    eligibility_verified: bool


class InvestmentAdjustment(BaseModel):
    """Gross -> net investment for one business case."""

    gross_dkk: float
    labour_dkk: float = Field(description="Labour cost counted for håndværkerfradrag")
    deductible_dkk: float = Field(description="Labour after the household cap")
    deduction_value_dkk: float = Field(description="Cash value: deductible x tax value rate")
    subsidy_dkk: float
    net_dkk: float


class GrossFigures(BaseModel):
    """Payback/NPV computed on the gross price (before deduction/subsidy)."""

    payback_years_low: float | None
    payback_years_high: float | None
    npv_dkk: float
    npv_dkk_high: float


class AppliedSubsidy(BaseModel):
    label_da: str
    amount_dkk: float


class TaxDeductionResult(BaseModel):
    haandvaerkerfradrag: bool
    adults: int
    install_year: int
    parameters: DeductionParameters
    labour_share_battery: float
    labour_share_pv: float
    battery_eligible: bool = Field(
        description="Battery labour counted (False e.g. when battery requires PV and none given)"
    )
    subsidies: list[AppliedSubsidy]
    battery: InvestmentAdjustment
    pv: InvestmentAdjustment | None = None
    package: InvestmentAdjustment | None = None
    gross_strategies: dict[str, GrossFigures] = Field(
        description="Strategy payback/NPV without deduction/subsidy, for comparison"
    )
    gross_package: GrossFigures | None = None
    gross_pv: GrossFigures | None = None
    notes_da: list[str]
    disclaimer_da: str
