"""Result models for the optional "Alternativer til et batteri" analysis.

Kept in their own module (no imports from models.py) so models.py can hook
them into SimulationResult without a circular import.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

FlexKey = Literal[
    "ev_smart_charging",
    "heat_pump_smart_control",
    "flex_total",
    "battery_alone",
    "battery_after_flex",
]


class FlexOption(BaseModel):
    """One row of the comparison: yearly savings interval, cost and payback."""

    key: FlexKey
    label_da: str
    label: str = Field(default="", description="Label in the requested language")
    applicable: bool
    note_da: str = Field(description="Short Danish explanation, or why not applicable")
    note: str = Field(default="", description="note_da in the requested language")
    cost_dkk: float = Field(description="Up-front cost incl. VAT [DKK] (0 = no hardware)")
    annual_savings_dkk_low: float = Field(description="Lifetime-average yearly saving, low")
    annual_savings_dkk_high: float = Field(description="Lifetime-average yearly saving, high")
    payback_years_low: float | None
    payback_years_high: float | None
    shifted_kwh_per_year: float | None = Field(
        default=None, description="Energy moved in time per year [kWh] (flexibility rows)"
    )


class FlexAlternativesResult(BaseModel):
    applicable: bool = Field(description="True if the profile has an EV and/or a heat pump")
    ev_smart_charging: FlexOption
    heat_pump_smart_control: FlexOption
    flex_total: FlexOption | None = Field(
        default=None, description="EV + heat pump together (only applicable ones)"
    )
    battery_alone: FlexOption = Field(description="Battery, price-optimized, unshifted load")
    battery_after_flex: FlexOption | None = Field(
        default=None, description="Battery value on top of the flexibility-shifted load"
    )
    battery_value_retained_pct: float | None = Field(
        default=None, description="battery_after_flex / battery_alone (mid-points) [%]"
    )
    flex_share_of_value_pct: float | None = Field(
        default=None,
        description="Share of (flexibility + remaining battery value) delivered by flexibility [%]",
    )
    flex_captures_most_value: bool = False
    summary_da: str
    summary: str = Field(default="", description="summary_da in the requested language")
    assumptions: list[str] = Field(
        description="Assumption lines for this analysis (requested language)"
    )
