"""Pydantic models for the optional "Netydelser via aggregator" scenario.

Kept in their own module (no imports from the rest of the package) so that
models.py only needs a two-line hook and grid_services.py can import models
without a cycle. Request fields left as None fall back to the defaults in
config/grid_services.yaml.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator

GridServiceProduct = Literal["fcr_d_up", "fcr_d_down", "fcr_n", "mfrr"]


class GridServicesSpec(BaseModel):
    """Optional request block. Absent (or enabled=false) -> results unchanged."""

    enabled: bool = True
    product: GridServiceProduct | None = Field(
        default=None, description="Reserve product; None -> config default"
    )
    share: float | None = Field(
        default=None, gt=0, le=0.9,
        description="Share of battery power reserved for the aggregator (0-0.9); None -> default",
    )
    aggregator_share: float | None = Field(
        default=None, gt=0, le=1,
        description=(
            "Owner's payout share of the gross capacity revenue under the aggregator "
            "contract (the aggregator keeps the rest), e.g. 0.5-0.7; None -> default"
        ),
    )
    soc_band_low: float | None = Field(
        default=None, ge=0, lt=1, description="Lower edge of the reserved SoC band (fraction)"
    )
    soc_band_high: float | None = Field(
        default=None, gt=0, le=1, description="Upper edge of the reserved SoC band (fraction)"
    )
    contracted_hours_per_day: float | None = Field(
        default=None, gt=0, le=24, description="Hours per day the reserve is sold"
    )

    @model_validator(mode="after")
    def _band_order(self) -> GridServicesSpec:
        if (self.soc_band_low is None) != (self.soc_band_high is None):
            raise ValueError("soc_band_low and soc_band_high must be given together")
        if (
            self.soc_band_low is not None
            and self.soc_band_high is not None
            and self.soc_band_low >= self.soc_band_high
        ):
            raise ValueError("soc_band_low must be below soc_band_high")
        return self


class GridServicesStrategyEffect(BaseModel):
    """Effect of the reservation on one household dispatch strategy [DKK/yr].

    Ranges combine the low/high revenue case with the larger/smaller lost
    household savings, so `net_*_low` is a deliberately pessimistic end.
    """

    lost_savings_year1_dkk_low: float
    lost_savings_year1_dkk_high: float
    lost_savings_avg_dkk_low: float = Field(description="Lifetime-average lost savings, low")
    lost_savings_avg_dkk_high: float
    net_year1_dkk_low: float = Field(description="Revenue - lost savings - wear, year 1, low")
    net_year1_dkk_high: float
    net_avg_dkk_low: float = Field(description="Lifetime-average net extra per year, low")
    net_avg_dkk_high: float


class GridServicesResult(BaseModel):
    label_da: str = "Netydelser via aggregator (scenarie)"
    label: str = Field(default="", description="Scenario title in the requested language")
    product: GridServiceProduct
    product_label_da: str
    product_label: str = Field(default="", description="Product label, requested language")
    reserved_power_kw: float = Field(description="Battery power sold as reserve [kW]")
    household_power_kw: float = Field(description="Power left for the household strategy [kW]")
    soc_band_low: float
    soc_band_high: float
    reserved_energy_kwh: float = Field(description="Usable energy bound to the reserve [kWh]")
    household_usable_kwh: float = Field(description="Usable energy left for the household [kWh]")
    contracted_hours_per_year: float
    availability: float
    owner_share: float
    capacity_price_dkk_per_mw_h_low: float
    capacity_price_dkk_per_mw_h_high: float
    annual_price_decline_low_case: float
    annual_price_decline_high_case: float
    revenue_year1_dkk_low: float = Field(description="Owner revenue, year 1, low case")
    revenue_year1_dkk_high: float
    revenue_avg_dkk_low: float = Field(description="Lifetime-average owner revenue, low case")
    revenue_avg_dkk_high: float
    wear_cost_dkk_per_year: float = Field(
        description="Extra cycling from activations, valued at installed price / cycle_life"
    )
    strategies: dict[str, GridServicesStrategyEffect]
    assumptions: list[str] = Field(
        description="Assumption lines for this scenario, in the requested language"
    )
    verified: bool = Field(description="False while the price assumptions are synthetic")
