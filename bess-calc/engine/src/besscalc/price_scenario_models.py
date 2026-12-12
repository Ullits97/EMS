"""Result models of the low / middle / high price scenarios (price_scenarios.py).

Kept apart from models.py (which imports them) so the scenario feature lives in
its own files; models.py only adds the optional request flag and result field.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

ScenarioKey = Literal["low", "middle", "high"]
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
    key: ScenarioKey
    label_da: str = Field(description="Danish label, e.g. 'Lav'")
    volatility_factor: float = Field(
        description="Factor on each price's deviation from its day's mean (middle = 1)"
    )
    description_da: str = Field(description="One-line Danish explanation of the scenario")
    strategies: dict[ScenarioStrategy, ScenarioFigures]


class PriceScenarios(BaseModel):
    """Savings under lower / current / higher intraday price volatility.

    `middle` is the regular calculation (identical to the strategies' headline
    figures); `low` and `high` re-run strategies A and B′ on the reference
    prices with scaled intraday spreads. Strategy C is not re-run."""

    basis_strategy: ScenarioStrategy = Field(
        default="price_optimized", description="Strategy the widget headline uses"
    )
    scenarios: list[PriceScenario] = Field(description="low, middle, high (in that order)")
    exact_years: list[int] = Field(
        description="Lifetime years (1-based) simulated exactly for low/high; others interpolated"
    )
    note_da: str = Field(description="Short Danish explanation shown with the range")
