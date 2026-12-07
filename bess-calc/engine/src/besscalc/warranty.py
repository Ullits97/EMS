"""Optional warranty check: compare each strategy's predicted battery usage
with the manufacturer's warranty terms (opt-in per tenant, see api/warranty.py).

Home-battery warranties typically run for N years *or* until a throughput
limit is reached ("whichever comes first"), expressed either as full cycles
or as delivered energy (MWh). Price-optimized dispatch cycles the battery
harder than plain self-consumption, so it can exhaust the throughput limit
before the warranty years run out. This module quantifies that.

Definitions (documented in the Danish method note returned to clients):
- Throughput = energy discharged from the cells (storage/DC side), i.e. the
  simulated bus-side discharge divided by the one-way efficiency. This is
  how manufacturers usually meter warranty throughput.
- Equivalent full cycles (EFC) = throughput / nominal usable capacity
  (capacity_kwh * depth_of_discharge, year-1, undegraded).
- A cycle limit is converted to MWh with the same usable capacity, so cycles
  and MWh limits are directly comparable; the stricter one applies.
- Usage comes from the *unscaled* simulated dispatch (physical upper bound,
  conservative for the warranty), not the realism-blended headline figures.
- Warranty years beyond the simulated lifetime reuse the last simulated year.

Pure post-processing of LifetimeRaw: it never alters the economic results.
"""

from __future__ import annotations

import math
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from .economics import run_simulation
from .models import SimulationRequest, SimulationResult
from .simulate import LifetimeRaw, make_strategies, simulate_lifetime


class WarrantyTerms(BaseModel):
    """Optional per-product warranty terms from the tenant catalog YAML."""

    years: int = Field(ge=1, le=30, description="Warranty period [years]")
    cycles: int | None = Field(default=None, gt=0, description="Full-cycle limit")
    throughput_mwh: float | None = Field(
        default=None, gt=0, description="Discharged-energy limit [MWh]"
    )
    end_capacity_pct: float | None = Field(
        default=None, gt=0, le=100, description="Guaranteed capacity at warranty end [%]"
    )


class StrategyWarranty(BaseModel):
    strategy: str
    label_da: str
    equivalent_full_cycles_per_year: float = Field(description="Year-1 EFC")
    throughput_mwh_per_year: float = Field(description="Year-1 cell-side throughput [MWh]")
    cycles_warranty_period: float = Field(description="Cumulative EFC over the warranty years")
    throughput_mwh_warranty_period: float = Field(
        description="Cumulative throughput over the warranty years [MWh]"
    )
    limit_used_pct: float | None = Field(
        description="Share of the throughput limit used over the warranty years [%]"
    )
    years_until_limit: float | None = Field(
        description="Year in which the throughput limit is reached; None if not within the "
        "warranty years"
    )
    expires_by_throughput: bool = Field(
        description="Warranty would end by throughput before the years run out"
    )
    warning_da: str | None = None


class WarrantyCheck(BaseModel):
    product_name: str
    terms: WarrantyTerms
    usable_capacity_kwh: float
    throughput_limit_mwh: float | None = Field(
        description="Effective (strictest) throughput limit [MWh]; None if only years apply"
    )
    limiting_factor: Literal["cycles", "throughput_mwh"] | None
    modeled_end_capacity_pct: float = Field(
        description="Engine's calendar-degraded capacity at warranty end [%]"
    )
    strategies: dict[str, StrategyWarranty]
    warnings_da: list[str]
    method_note_da: str

    @model_validator(mode="after")
    def _consistent(self) -> WarrantyCheck:
        if (self.throughput_limit_mwh is None) != (self.limiting_factor is None):
            raise ValueError("throughput_limit_mwh and limiting_factor must be set together")
        return self


def _fmt(x: float, digits: int = 1) -> str:
    """Danish decimal formatting (comma separator)."""
    return f"{x:,.{digits}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _annual_throughput_mwh(raw: LifetimeRaw, strategy: str, efficiency: float) -> list[float]:
    one_way = math.sqrt(efficiency)
    return [y.discharge_kwh / one_way / 1000.0 for y in raw.years[strategy]]


def check_warranty(
    request: SimulationRequest, raw: LifetimeRaw, terms: WarrantyTerms
) -> WarrantyCheck:
    battery = request.battery
    usable_kwh = battery.capacity_kwh * battery.depth_of_discharge

    limits: dict[str, float] = {}
    if terms.cycles is not None:
        limits["cycles"] = terms.cycles * usable_kwh / 1000.0
    if terms.throughput_mwh is not None:
        limits["throughput_mwh"] = terms.throughput_mwh
    limiting_factor = min(limits, key=limits.get) if limits else None
    limit_mwh = limits[limiting_factor] if limiting_factor else None

    deg = battery.calendar_degradation_pct_yr / 100.0
    end_capacity = max(1.0 - deg * terms.years, 0.0) * 100.0

    labels = {s.name: s.label_da for s in make_strategies()}
    strategies: dict[str, StrategyWarranty] = {}
    for name in raw.years:
        annual = _annual_throughput_mwh(raw, name, battery.roundtrip_efficiency)
        per_year = [annual[min(i, len(annual) - 1)] for i in range(terms.years)]
        total = sum(per_year)

        years_until: float | None = None
        if limit_mwh is not None:
            cum = 0.0
            for i, v in enumerate(per_year):
                if cum + v >= limit_mwh:
                    years_until = i + (limit_mwh - cum) / v if v > 0 else float(i)
                    break
                cum += v
        expires = years_until is not None and years_until < terms.years

        warning = None
        if expires:
            what = (
                f"{terms.cycles:,} fulde cyklusser".replace(",", ".")
                if limiting_factor == "cycles"
                else f"{_fmt(limit_mwh)} MWh gennemløb"
            )
            warning = (
                f"Advarsel: Med {labels.get(name, name).lower()} bruger batteriet ca. "
                f"{_fmt(total)} MWh på {terms.years} år. Garantiens grænse på {what} nås "
                f"allerede efter ca. {_fmt(years_until)} år, så garantien udløber før de "
                f"{terms.years} år."
            )

        strategies[name] = StrategyWarranty(
            strategy=name,
            label_da=labels.get(name, name),
            equivalent_full_cycles_per_year=annual[0] * 1000.0 / usable_kwh,
            throughput_mwh_per_year=annual[0],
            cycles_warranty_period=total * 1000.0 / usable_kwh,
            throughput_mwh_warranty_period=total,
            limit_used_pct=(total / limit_mwh * 100.0) if limit_mwh else None,
            years_until_limit=years_until,
            expires_by_throughput=expires,
            warning_da=warning,
        )

    b, a = strategies.get("price_optimized"), strategies.get("self_consumption")
    # Contrast with self-consumption only when it actually uses the battery
    # (without PV it is idle, and "0,0 MWh" would read as noise).
    if (
        b
        and a
        and b.expires_by_throughput
        and not a.expires_by_throughput
        and a.throughput_mwh_warranty_period >= 0.05
    ):
        extra = (
            f" Med {a.label_da.lower()} holder garantien hele perioden "
            f"({_fmt(a.throughput_mwh_warranty_period)} MWh)."
        )
        b.warning_da = (b.warning_da or "") + extra
    warnings = [s.warning_da for s in strategies.values() if s.warning_da]

    if terms.end_capacity_pct is not None and end_capacity < terms.end_capacity_pct:
        warnings.append(
            f"Bemærk: Beregningen forudsætter ca. {_fmt(end_capacity, 0)}% restkapacitet efter "
            f"{terms.years} år, mens garantien lover mindst {_fmt(terms.end_capacity_pct, 0)}%. "
            "Kalkulationen er dermed forsigtig i forhold til garantien."
        )

    note = (
        "Gennemløb er energi afladet fra battericellerne (beregnet ud fra simuleret "
        f"afladning og virkningsgrad). En fuld cyklus svarer til {_fmt(usable_kwh)} kWh "
        "(nominel brugbar kapacitet). Prisoptimeret styring vises uden realismefaktor, "
        "dvs. som den fulde simulerede brug."
    )
    return WarrantyCheck(
        product_name=battery.name,
        terms=terms,
        usable_capacity_kwh=usable_kwh,
        throughput_limit_mwh=limit_mwh,
        limiting_factor=limiting_factor,
        modeled_end_capacity_pct=end_capacity,
        strategies=strategies,
        warnings_da=warnings,
        method_note_da=note,
    )


def run_simulation_with_warranty(
    request: SimulationRequest, terms: WarrantyTerms
) -> tuple[SimulationResult, WarrantyCheck]:
    """Single lifetime simulation feeding both the unchanged economic result
    and the warranty check."""
    raw = simulate_lifetime(request)
    return run_simulation(request, raw), check_warranty(request, raw, terms)
