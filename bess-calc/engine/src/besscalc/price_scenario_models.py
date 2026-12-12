"""Result models of the price-year scenarios (price_scenarios.py).

Kept apart from models.py (which imports them) so the scenario feature lives in
its own files; models.py only adds the optional request flag and result field.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

ScenarioStrategy = Literal["self_consumption", "price_optimized"]


class ScenarioFigures(BaseModel):
    """One strategy's headline figures under one price scenario."""

    year1_savings_dkk: float = Field(description="Savings in year 1 (headline, realism-scaled)")
    annual_savings_dkk_avg: float = Field(
        description="Lifetime-average annual savings (headline, realism-scaled)"
    )
    npv_dkk: float = Field(description="NPV over the lifetime of the headline savings")
    payback_years: float | None = Field(
        description="Simple payback from the average savings; None if not within the horizon"
    )


class PriceScenario(BaseModel):
    key: str = Field(description="The price year as a string, e.g. '2023'")
    year: int = Field(description="Historical day-ahead price year")
    label_da: str = Field(description="Danish label (the year)")
    description_da: str = Field(description="Short Danish note on the year, e.g. 'roligt år'")
    in_range: bool = Field(
        description="Counts for the low-high range (False: shown for comparison only)"
    )
    reference: bool = Field(
        description="The reference year: identical to the strategies' headline figures"
    )
    normalisation_factor: float = Field(
        description="Factor on the year's prices that gives it the reference year's mean price"
    )
    daily_spread_dkk_kwh: float = Field(
        description="Mean daily spread (4 dearest - 4 cheapest hours) after normalisation, "
        "DKK/kWh excl. VAT"
    )
    strategies: dict[ScenarioStrategy, ScenarioFigures]


class PriceScenarios(BaseModel):
    """Savings if future prices vary like a real historical year.

    Every year's day-ahead prices are mapped onto the reference calendar by
    weekday and normalised to the reference year's mean price
    (historic_prices.py). The reference year is the regular calculation
    (identical to the strategies' headline figures); the other years re-run
    strategies A and B′. Strategy C is not re-run."""

    basis_strategy: ScenarioStrategy = Field(
        default="price_optimized", description="Strategy the widget headline uses"
    )
    reference_year: int = Field(description="Price year of the regular calculation")
    range_years: list[int] = Field(description="Years spanning the low-high range")
    scenarios: list[PriceScenario] = Field(description="One per price year, ascending")
    exact_years: list[int] = Field(
        description="Lifetime years (1-based) simulated exactly for the re-run price years; "
        "others interpolated"
    )
    note_da: str = Field(description="Short Danish explanation shown with the cards")
    method_da: str = Field(description="One-line Danish note on alignment and normalisation")
