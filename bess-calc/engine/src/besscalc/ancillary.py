"""Ancillary services ("systemydelser") via an aggregator: request/result
models, market rules and validation (opt-in `SimulationRequest.ancillary`).

What a private household can actually do (docs/systemydelser.md): it cannot
bid in Energinet's markets itself (minimum bids 0.1-1 MW, prequalification,
balance responsibility); it can only let an aggregator pool its battery with
many others and bid the pool. The markets marked `available` in
config/ancillary.yaml are the ones where an aggregator was found to take home
batteries (FCR in DK1, FCR-D up/down in DK2); aFRR, mFRR and FCR-N are
rejected with a Danish reason.

Model of a reservation of `C` kW in a market (per reserved 15-min slot):

* power: the household dispatch (A, B′, C) may charge with at most
  P - C * power_down_factor and discharge with at most P - C * power_up_factor
  (the LER rules add a margin on top of the sold capacity);
* energy: at least C * energy_up_hours (bus side) must stay stored above the
  SoC minimum and C * energy_down_hours must stay free below the SoC maximum;
* activation: an expected share (Energinet's 2025 load factor) of the reserved
  power is activated; that energy adds battery wear and is valued at the
  household's own prices (ancillary_sim.py).

The simulation itself lives in ancillary_sim.py; this module only holds what
models.py needs (it must not import .models at import time).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from functools import lru_cache
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, ConfigDict, Field

from .data import _load_yaml

if TYPE_CHECKING:
    from .models import SimulationRequest

MarketId = Literal[
    "fcr_dk1",
    "fcr_d_up_dk2",
    "fcr_d_down_dk2",
    "fcr_n_dk2",
    "afrr_dk1",
    "afrr_dk2",
    "mfrr_dk1",
    "mfrr_dk2",
]

# Default market per price area (the widget's "Systemydelser via aggregator").
DEFAULT_MARKET = {"DK1": "fcr_dk1", "DK2": "fcr_d_up_dk2"}

MIN_RESERVED_KW = 0.1


class AncillarySpec(BaseModel):
    """Opt-in: reserve part of the battery for an aggregator's ancillary-service bids."""

    model_config = ConfigDict(extra="forbid")

    market: MarketId = Field(
        description="Market (see config/ancillary.yaml); must match the price area"
    )
    reserved_kw: float | None = Field(
        default=None,
        gt=0,
        le=50,
        description="Capacity sold [kW]; omitted = default share of the battery power, "
        "capped by the market's power/energy rules",
    )
    aggregator_share: float = Field(
        default=0.25, ge=0, lt=1, description="Share of the capacity payment kept by the aggregator"
    )
    fixed_fee_dkk_yr: float = Field(
        default=0.0, ge=0, le=20000, description="Fixed aggregator fee [DKK/year incl. VAT]"
    )
    start_hour: int = Field(default=0, ge=0, le=23, description="Reserved from this local hour")
    end_hour: int = Field(
        default=24, ge=1, le=24, description="... until this local hour (wraps past midnight)"
    )
    days: Literal["all", "weekdays", "weekends"] = "all"


# ----------------------------------------------------------------------- config


@dataclass(frozen=True)
class Market:
    id: str
    label_da: str
    price_area: str
    available: bool
    reason_da: str
    direction: str  # "symmetric" | "up" | "down"
    price_column: str
    min_bid_mw: float
    power_up_factor: float
    power_down_factor: float
    energy_up_hours: float
    energy_down_hours: float
    activation_up: float
    activation_down: float


@dataclass(frozen=True)
class AncillaryConfig:
    data_file: str
    meta_file: str
    default_aggregator_share: float
    default_power_share: float
    annual_decline: float
    floor_share: float
    markets: dict[str, Market]


@lru_cache(maxsize=1)
def load_ancillary_config() -> AncillaryConfig:
    raw = _load_yaml("ancillary.yaml") or {}
    markets = {
        key: Market(
            id=key,
            label_da=str(m["label_da"]),
            price_area=str(m["price_area"]),
            available=bool(m["available"]),
            reason_da=" ".join(str(m.get("reason_da", "")).split()),
            direction=str(m["direction"]),
            price_column=str(m["price_column"]),
            min_bid_mw=float(m["min_bid_mw"]),
            power_up_factor=float(m["power_up_factor"]),
            power_down_factor=float(m["power_down_factor"]),
            energy_up_hours=float(m["energy_up_hours"]),
            energy_down_hours=float(m["energy_down_hours"]),
            activation_up=float(m["activation_up"]),
            activation_down=float(m["activation_down"]),
        )
        for key, m in (raw.get("markets") or {}).items()
    }
    fut = raw.get("future_prices") or {}
    return AncillaryConfig(
        data_file=str(raw.get("data_file", "ancillary_prices.parquet")),
        meta_file=str(raw.get("meta_file", "ancillary_meta.json")),
        default_aggregator_share=float(raw.get("default_aggregator_share", 0.25)),
        default_power_share=float(raw.get("default_power_share", 0.5)),
        annual_decline=float(fut.get("annual_decline", 0.2)),
        floor_share=float(fut.get("floor_share", 0.5)),
        markets=markets,
    )


# ------------------------------------------------------------------ reservation


@dataclass(frozen=True)
class Reservation:
    """Resolved reservation for one battery (kW, kWh bus side)."""

    market: Market
    reserved_kw: float
    source: Literal["requested", "default", "clamped"]
    power_up_kw: float  # discharge power the household dispatch must leave free
    power_down_kw: float  # charge power the household dispatch must leave free
    energy_up_kwh: float  # bus-side energy kept stored (deliverable)
    energy_down_kwh: float  # bus-side energy kept free (absorbable)


def max_reserved_kw(
    market: Market, charge_kw: float, discharge_kw: float, usable_kwh: float, eff: float
) -> float:
    """Largest C the battery can offer: power factors within the power caps
    and both energy reservoirs inside the usable window (storage side)."""
    limits = []
    if market.power_up_factor > 0:
        limits.append(discharge_kw / market.power_up_factor)
    if market.power_down_factor > 0:
        limits.append(charge_kw / market.power_down_factor)
    per_kw = market.energy_up_hours / eff + market.energy_down_hours * eff
    if per_kw > 0:
        limits.append(usable_kwh / per_kw)
    return min(limits) if limits else 0.0


def _floor_tenth(value: float) -> float:
    return math.floor(value * 10.0 + 1e-9) / 10.0


def resolve_reservation(
    spec: AncillarySpec,
    charge_kw: float,
    discharge_kw: float,
    usable_kwh: float,
    eff: float,
    default_share: float,
) -> Reservation:
    """C from the request (clamped to what the battery can offer) or the
    default (`default_share` of the power, rounded down to 0.1 kW)."""
    market = load_ancillary_config().markets[spec.market]
    cap = max_reserved_kw(market, charge_kw, discharge_kw, usable_kwh, eff)
    if spec.reserved_kw is None:
        c = _floor_tenth(min(min(charge_kw, discharge_kw) * default_share, cap))
        source = "default"
    elif spec.reserved_kw > cap + 1e-9:
        c = _floor_tenth(cap)
        source = "clamped"
    else:
        c = float(spec.reserved_kw)
        source = "requested"
    return Reservation(
        market=market,
        reserved_kw=c,
        source=source,
        power_up_kw=c * market.power_up_factor,
        power_down_kw=c * market.power_down_factor,
        energy_up_kwh=c * market.energy_up_hours,
        energy_down_kwh=c * market.energy_down_hours,
    )


# ------------------------------------------------------------------- validation


def check_ancillary(cls, data, handler):
    """Request-level checks (SimulationRequest wrap-validator hook). Skipped
    for an already-built request (e.g. the effective request echoed in a
    result after advanced mode clamped the reservation)."""
    request = handler(data)
    if isinstance(data, BaseModel):
        return request
    return _check(request)


def _check(request: SimulationRequest) -> SimulationRequest:
    spec = request.ancillary
    if spec is None:
        return request
    cfg = load_ancillary_config()
    market = cfg.markets.get(spec.market)
    if market is None:  # pragma: no cover - Literal already restricts it
        raise ValueError(f"ancillary.market: unknown market {spec.market!r}")
    if not market.available:
        raise ValueError(
            f"ancillary.market: {spec.market} is not available to households ({market.reason_da})"
        )
    # Advanced mode may move the site to the other price area and change the
    # battery; its effective values are checked/clamped in ancillary_sim.
    grid = getattr(request.advanced, "grid", None)
    area = getattr(grid, "price_area", None) or request.site.price_area
    if market.price_area != area:
        raise ValueError(
            f"ancillary.market: {spec.market} is only offered in {market.price_area}, not in {area}"
        )
    if spec.start_hour == spec.end_hour:
        raise ValueError("ancillary: start_hour and end_hour give an empty window")
    if request.advanced is not None:
        return request
    bat = request.battery
    eff = math.sqrt(bat.roundtrip_efficiency)
    usable = bat.capacity_kwh * bat.depth_of_discharge
    cap = max_reserved_kw(market, bat.power_kw, bat.power_kw, usable, eff)
    if spec.reserved_kw is not None and spec.reserved_kw > cap + 1e-9:
        raise ValueError(
            f"ancillary.reserved_kw: at most {_floor_tenth(cap):.1f} kW for this battery in "
            f"{spec.market} (power and energy requirements)"
        )
    default = _floor_tenth(min(bat.power_kw * cfg.default_power_share, cap))
    if (spec.reserved_kw if spec.reserved_kw is not None else default) < MIN_RESERVED_KW:
        raise ValueError("ancillary: the battery is too small to reserve at least 0.1 kW")
    return request


# ------------------------------------------------------------------------ result


class AncillaryEffect(BaseModel):
    """One strategy with and without the reservation (DKK; avg = lifetime average/yr)."""

    savings_without_dkk_year1: float = Field(description="Headline savings without reservation")
    savings_with_dkk_year1: float = Field(
        description="Headline savings with the battery partly reserved"
    )
    lost_value_dkk_year1: float = Field(
        description="without - with (value lost to the reservation)"
    )
    savings_without_dkk_avg: float
    savings_with_dkk_avg: float
    lost_value_dkk_avg: float
    net_gain_dkk_year1: float = Field(description="Ancillary net income - lost value, year 1")
    net_gain_dkk_avg: float = Field(description="Ancillary net income - lost value, lifetime avg")
    total_with_ancillary_dkk_avg: float = Field(
        description="Savings with reservation + ancillary net income, lifetime avg"
    )
    payback_years_with_ancillary: float | None
    npv_dkk_with_ancillary: float = Field(
        description="NPV of headline savings + ancillary net income"
    )
    equivalent_full_cycles_avg_without: float | None = None
    equivalent_full_cycles_avg_with: float | None = Field(
        default=None, description="Incl. the household dispatch and the activated energy"
    )
    soh_end_of_life_pct_without: float | None = None
    soh_end_of_life_pct_with: float | None = None


class AncillaryResult(BaseModel):
    market: MarketId
    label_da: str
    direction: Literal["symmetric", "up", "down"]
    reserved_kw: float
    reserved_kw_source: Literal["requested", "default", "clamped"]
    power_up_kw: float = Field(description="Discharge power kept free in reserved hours [kW]")
    power_down_kw: float = Field(description="Charge power kept free in reserved hours [kW]")
    reservoir_up_kwh: float = Field(description="Energy kept stored in reserved hours (bus side)")
    reservoir_down_kwh: float = Field(description="Energy kept free in reserved hours (bus side)")
    reserved_hours_per_year: float
    min_bid_mw: float = Field(description="Market minimum bid: the aggregator must pool many units")
    aggregator_share: float
    fixed_fee_dkk_yr: float
    capacity_price_avg_dkk_mw_h: float = Field(
        description="Average capacity price over the reserved hours, reference year [DKK/MW/h]"
    )
    year1_price_scale: float = Field(description="Year-1 price level vs. the reference year")
    price_factor_by_year: list[float] = Field(
        description="Capacity price vs. reference year, per year"
    )
    revenue_gross_dkk_year1: float = Field(
        description="Capacity payment before the aggregator's share"
    )
    revenue_net_dkk_year1: float = Field(description="After aggregator share and fixed fee")
    revenue_net_dkk_avg: float
    revenue_net_dkk_by_year: list[float]
    activation_kwh_up_per_year: float
    activation_kwh_down_per_year: float
    activation_cost_dkk_year1: float = Field(
        description="Value of the activated energy at household prices"
    )
    activation_cost_dkk_avg: float
    ancillary_net_dkk_year1: float = Field(description="revenue_net - activation_cost, year 1")
    ancillary_net_dkk_avg: float
    strategies: dict[str, AncillaryEffect]
