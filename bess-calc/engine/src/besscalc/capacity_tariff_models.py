"""Pydantic models for the optional capacity-tariff ("effektbetaling") scenario.

Kept separate from models.py so the shared model file only needs a couple of
hook lines; the request/result fields are omitted from serialized output
when unset, so existing outputs stay byte-identical.
"""

from __future__ import annotations

from functools import cache

from pydantic import BaseModel, Field, field_validator

from .data import _load_yaml


@cache
def load_capacity_tariffs() -> dict:
    """Bundled capacity-tariff designs (config/capacity_tariffs.yaml)."""
    return _load_yaml("capacity_tariffs.yaml")


def default_design_id() -> str:
    return str(load_capacity_tariffs()["meta"]["default_design"])


class CapacityTariffRequest(BaseModel):
    """Optional request block: evaluate a hypothetical capacity tariff with a
    peak-shaving overlay on top of the normal dispatch."""

    design_id: str = Field(description="Key in config/capacity_tariffs.yaml `designs`")
    enabled: bool = True

    @field_validator("design_id")
    @classmethod
    def _known_design(cls, value: str) -> str:
        designs = load_capacity_tariffs()["designs"]
        if value not in designs:
            raise ValueError(f"Ukendt effekttarif-design: {value!r} (kendte: {sorted(designs)})")
        return value


class CapacityTariffStrategyResult(BaseModel):
    """Year-1 capacity-tariff figures for one dispatch strategy (DKK incl. VAT)."""

    charge_without_battery_dkk: float = Field(description="Capacity charge, same PV, no battery")
    charge_with_battery_dkk: float = Field(
        description="Capacity charge with the battery's normal dispatch (no peak shaving)"
    )
    charge_with_peak_shaving_dkk: float = Field(
        description="Capacity charge with the peak-shaving overlay"
    )
    peak_shaving_savings_dkk: float = Field(
        description="charge_with_battery - charge_with_peak_shaving"
    )
    capacity_savings_dkk: float = Field(
        description="charge_without_battery - charge_with_peak_shaving"
    )
    lost_arbitrage_dkk: float = Field(
        description="Extra energy cost of the overlay vs normal dispatch (reserve holding, "
        "grid top-ups, extra losses); negative = the overlay also saved energy cost"
    )
    net_extra_savings_dkk: float = Field(
        description="capacity_savings - lost_arbitrage: added on top of the normal savings"
    )
    thresholds_kw: list[float | None] = Field(
        description="Import cap per month (index 0 = January); None = no cap that month"
    )
    peak_kw_without_battery: list[float | None] = Field(
        description="Measured peak per month without battery; None = not measured"
    )
    peak_kw_with_peak_shaving: list[float | None] = Field(
        description="Measured peak per month with the overlay; None = not measured"
    )


class CapacityTariffResult(BaseModel):
    """Optional result block, present only when the request enabled it."""

    design_id: str
    name_da: str
    name: str = Field(default="", description="Design name in the requested language")
    hypothetical: bool = True
    rate_dkk_per_kw: float = Field(description="Rate ex VAT, per month or per year (see measure)")
    measure: str
    strategies: dict[str, CapacityTariffStrategyResult]
    extra_savings_dkk_low: float = Field(
        description="Year-1 extra savings, prisoptimeret styring, capacity savings scaled by "
        "the realism factor (imperfect load forecast)"
    )
    extra_savings_dkk_high: float = Field(description="Year-1 extra savings, unscaled")
    assumptions: list[str] = Field(
        description="Assumption lines for this scenario (requested language)"
    )
