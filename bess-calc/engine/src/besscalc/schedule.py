"""Next-day operating schedule (opt-in "schedule export" feature).

Turns the calculator's strategy-B dispatch logic into an operational plan
for one local day: given that day's spot prices, the battery's parameters,
its current state of charge and an expected load/PV profile, return a
per-slot charge / discharge / idle plan.

The planning decision (which slots may grid-charge, store PV or discharge,
and the day's grid-charge budget) comes from the *same*
``PriceOptimizedStrategy`` the yearly simulation uses (built via
``simulate.make_strategies`` so the quantiles in ``defaults.yaml`` apply).
Physics comes from the same ``Battery`` component. Only the per-slot
stepping below is specific to this module: it mirrors the order of
operations in ``simulate.run_year`` (PV charge -> grid charge within budget
-> discharge to cover residual load; no battery-to-grid export) but starts
from a given SoC and records each slot instead of aggregating a year.

Nothing here is used by the calculator's simulation paths, so results of
``/api/v1/simulate`` are unaffected.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Literal

import numpy as np
import pandas as pd
from pydantic import BaseModel, Field, model_validator

from .components.battery import GRID, PV, Battery
from .data import load_defaults
from .dispatch import DispatchStrategy
from .models import BatterySpec, Dso, PriceArea, SiteSpec, TaxScenario
from .prices import build_prices
from .simulate import make_strategies

TZ = "Europe/Copenhagen"

Mode = Literal["charge", "solar_charge", "discharge", "idle"]

MODE_LABELS_DA: dict[str, str] = {
    "charge": "Oplad fra nettet",
    "solar_charge": "Oplad fra solceller",
    "discharge": "Aflad til forbrug",
    "idle": "Hold (ingen afladning)",
}

# Fallback spot curve (DKK/kWh ex VAT, hourly 00-23) used when no prices are
# supplied and none could be fetched. Shape of a typical Danish winter
# weekday: cheap night, morning bump, midday dip, 17-20 evening peak.
SAMPLE_SPOT_DKK_KWH: list[float] = [
    0.62, 0.58, 0.55, 0.53, 0.54, 0.60, 0.78, 1.05,
    1.12, 0.98, 0.85, 0.76, 0.70, 0.68, 0.72, 0.84,
    1.02, 1.38, 1.52, 1.41, 1.15, 0.95, 0.80, 0.70,
]  # fmt: skip


def sample_prices(n_hours: int = 24) -> list[float]:
    """Sample hourly prices resized to a DST day's length (23/24/25 h)."""
    base = SAMPLE_SPOT_DKK_KWH
    if n_hours == 24:
        return list(base)
    if n_hours == 23:  # spring forward: 02:00 local does not exist
        return base[:2] + base[3:]
    if n_hours == 25:  # fall back: 02:00 local occurs twice
        return base[:3] + [base[2]] + base[3:]
    raise ValueError("a local day has 23, 24 or 25 hours")


def default_plan_date(now: dt.datetime | None = None) -> dt.date:
    """Tomorrow in Danish local time."""
    now_local = pd.Timestamp(now or dt.datetime.now().astimezone()).tz_convert(TZ)
    return (now_local + pd.Timedelta(days=1)).date()


def day_index(day: dt.date, slots_per_hour: int = 1) -> pd.DatetimeIndex:
    """Local slot start timestamps covering one calendar day (DST-aware)."""
    start = pd.Timestamp(day).tz_localize(TZ)
    end = pd.Timestamp(day + dt.timedelta(days=1)).tz_localize(TZ)
    freq = "h" if slots_per_hour == 1 else "15min"
    return pd.date_range(start, end, freq=freq, inclusive="left")


# --- request / response models ---------------------------------------------


class ScheduleBattery(BaseModel):
    capacity_kwh: float = Field(gt=0, description="Nominal capacity [kWh]")
    power_kw: float = Field(gt=0, description="Max charge/discharge power [kW]")
    roundtrip_efficiency: float = Field(default=0.92, gt=0, le=1)
    depth_of_discharge: float = Field(default=0.90, gt=0, le=1)

    def to_spec(self) -> BatterySpec:
        return BatterySpec(
            name="schedule",
            capacity_kwh=self.capacity_kwh,
            power_kw=self.power_kw,
            roundtrip_efficiency=self.roundtrip_efficiency,
            depth_of_discharge=self.depth_of_discharge,
            price_dkk_installed=1.0,  # unused: no economics here
        )


class ScheduleSite(BaseModel):
    price_area: PriceArea = "DK1"
    dso: Dso = "n1"
    supplier_markup_dkk_kwh: float = Field(default=0.04, ge=0)
    tax_scenario: TaxScenario = "low_2026_27"


class ScheduleRequest(BaseModel):
    """Inputs for a one-day plan. Series are per slot: hourly (23/24/25
    values) or 15-min (92/96/100) for the local day, in kWh per slot for
    load/PV and DKK/kWh ex VAT for spot prices."""

    date: dt.date | None = Field(default=None, description="Local plan day; default tomorrow")
    spot_prices_dkk_kwh: list[float] | None = Field(
        default=None, description="Day-ahead spot prices; omitted -> built-in sample curve"
    )
    battery: ScheduleBattery
    soc_pct: float = Field(ge=0, le=100, description="Current state of charge [% of capacity]")
    load_kwh: list[float] | float = Field(
        default=0.5, description="Expected consumption per slot (list) or per hour (scalar)"
    )
    pv_kwh: list[float] | float = Field(
        default=0.0, description="Expected PV production per slot (list) or per hour (scalar)"
    )
    site: ScheduleSite = Field(default_factory=ScheduleSite)

    @model_validator(mode="after")
    def _non_negative(self) -> ScheduleRequest:
        for name in ("load_kwh", "pv_kwh"):
            val = getattr(self, name)
            vals = val if isinstance(val, list) else [val]
            if any(v < 0 for v in vals):
                raise ValueError(f"{name} must be non-negative")
        return self


class ScheduleSlot(BaseModel):
    start: str
    end: str
    mode: Mode
    mode_da: str
    power_kw: float  # + charging, - discharging (bus side)
    grid_charge_kwh: float
    pv_charge_kwh: float
    discharge_kwh: float
    grid_import_kwh: float
    grid_export_kwh: float
    soc_end_pct: float
    spot_price_dkk_kwh: float
    buy_price_dkk_kwh: float


class ScheduleSummary(BaseModel):
    grid_charge_kwh: float
    pv_charge_kwh: float
    discharge_kwh: float
    soc_start_pct: float
    soc_end_pct: float
    cost_without_battery_dkk: float
    cost_with_plan_dkk: float
    estimated_savings_dkk: float


class ScheduleResponse(BaseModel):
    date: str
    timezone: str = TZ
    resolution_minutes: int
    price_source: Literal["request", "sample"]
    strategy: str
    slots: list[ScheduleSlot]
    summary: ScheduleSummary


# --- planning ---------------------------------------------------------------


@dataclass
class _Series:
    index: pd.DatetimeIndex
    step_hours: float
    spot: np.ndarray
    load: np.ndarray
    pv: np.ndarray


def _per_slot(value: list[float] | float, n: int, slots_per_hour: int, name: str) -> np.ndarray:
    if isinstance(value, list):
        if len(value) == n:
            return np.asarray(value, dtype=float)
        if slots_per_hour == 4 and len(value) * 4 == n:  # hourly input on a 15-min day
            return np.repeat(np.asarray(value, dtype=float) / 4.0, 4)
        raise ValueError(f"{name} must have {n} values for this day (got {len(value)})")
    return np.full(n, float(value) / slots_per_hour)


def _resolve_series(req: ScheduleRequest, day: dt.date) -> tuple[_Series, str]:
    hours = len(day_index(day, 1))
    if req.spot_prices_dkk_kwh is None:
        spot = sample_prices(hours)
        source = "sample"
    else:
        spot = list(req.spot_prices_dkk_kwh)
        source = "request"
    if len(spot) == hours:
        slots_per_hour = 1
    elif len(spot) == hours * 4:
        slots_per_hour = 4
    else:
        raise ValueError(
            f"spot_prices_dkk_kwh must have {hours} (hourly) or {hours * 4} (15-min) "
            f"values for {day.isoformat()} (got {len(spot)})"
        )
    index = day_index(day, slots_per_hour)
    n = len(index)
    return (
        _Series(
            index=index,
            step_hours=1.0 / slots_per_hour,
            spot=np.asarray(spot, dtype=float),
            load=_per_slot(req.load_kwh, n, slots_per_hour, "load_kwh"),
            pv=_per_slot(req.pv_kwh, n, slots_per_hour, "pv_kwh"),
        ),
        source,
    )


def _strategy_b(roundtrip_efficiency: float) -> DispatchStrategy:
    """The calculator's own strategy-B instance (same factory and config)."""
    for strategy in make_strategies(load_defaults(), roundtrip_efficiency):
        if strategy.name == "price_optimized":
            return strategy
    raise RuntimeError("price_optimized strategy not available")


def build_schedule(req: ScheduleRequest, today: dt.datetime | None = None) -> ScheduleResponse:
    """Plan one local day with strategy B. Raises ValueError on bad input."""
    day = req.date or default_plan_date(today)
    s, source = _resolve_series(req, day)
    n = len(s.index)

    spot_series = pd.Series(s.spot, index=s.index)
    site = SiteSpec(
        price_area=req.site.price_area,
        dso=req.site.dso,
        supplier_markup_dkk_kwh=req.site.supplier_markup_dkk_kwh,
    )
    prices = build_prices(spot_series, site, req.site.tax_scenario, day.year)

    strategy = _strategy_b(req.battery.roundtrip_efficiency)
    plan = strategy.plan_day(prices.buy, s.pv, s.load)

    battery = Battery(req.battery.to_spec(), 1.0, s.step_hours)
    soc0 = min(max(req.soc_pct / 100.0 * battery.capacity_kwh, battery.soc_min), battery.soc_max)
    battery.soc = soc0
    battery.stored_grid = battery.usable_kwh  # origin of existing charge is unknown
    soc_start_pct = 100.0 * soc0 / battery.capacity_kwh

    # Energy already stored counts toward the day's shiftable need, so it is
    # deducted from the strategy's grid-charge budget. The budget is bus-side
    # grid energy (stored = budget * eff), hence usable / eff.
    grid_budget = max(0.0, plan.grid_charge_budget_kwh - battery.usable_kwh / battery.efficiency)

    slots: list[ScheduleSlot] = []
    tot_g = tot_pv = tot_d = 0.0
    cost_plan = cost_base = 0.0
    for t in range(n):
        diff = float(s.pv[t] - s.load[t])
        pvs = max(0.0, diff)
        res = -diff if diff < 0.0 else 0.0
        c_pv = c_g = d = 0.0
        if pvs > 0.0 and plan.pv_charge_ok[t]:
            c_pv = battery.charge(pvs, PV)
        if plan.grid_charge_ok[t] and grid_budget > 0.0:
            c_g = battery.charge(grid_budget, GRID, battery.power_step_kwh - c_pv)
            grid_budget -= c_g
        if res > 0.0 and plan.discharge_ok[t] and c_pv == 0.0 and c_g == 0.0:
            d, _ = battery.discharge(res)

        imp = res + c_g - d
        exp = pvs - c_pv
        cost_plan += imp * prices.buy[t] - exp * prices.sell[t]
        cost_base += res * prices.buy[t] - pvs * prices.sell[t]
        tot_g += c_g
        tot_pv += c_pv
        tot_d += d

        if c_g > 1e-9:
            mode: Mode = "charge"
        elif d > 1e-9:
            mode = "discharge"
        elif c_pv > 1e-9:
            mode = "solar_charge"
        else:
            mode = "idle"
        start = s.index[t]
        end = start + pd.Timedelta(hours=s.step_hours)
        slots.append(
            ScheduleSlot(
                start=start.isoformat(),
                end=end.isoformat(),
                mode=mode,
                mode_da=MODE_LABELS_DA[mode],
                power_kw=round((c_g + c_pv - d) / s.step_hours, 3),
                grid_charge_kwh=round(c_g, 4),
                pv_charge_kwh=round(c_pv, 4),
                discharge_kwh=round(d, 4),
                grid_import_kwh=round(imp, 4),
                grid_export_kwh=round(exp, 4),
                soc_end_pct=round(100.0 * battery.soc / battery.capacity_kwh, 2),
                spot_price_dkk_kwh=round(float(s.spot[t]), 5),
                buy_price_dkk_kwh=round(float(prices.buy[t]), 5),
            )
        )

    return ScheduleResponse(
        date=day.isoformat(),
        resolution_minutes=round(s.step_hours * 60),
        price_source=source,  # type: ignore[arg-type]
        strategy=strategy.name,
        slots=slots,
        summary=ScheduleSummary(
            grid_charge_kwh=round(tot_g, 3),
            pv_charge_kwh=round(tot_pv, 3),
            discharge_kwh=round(tot_d, 3),
            soc_start_pct=round(soc_start_pct, 2),
            soc_end_pct=round(100.0 * battery.soc / battery.capacity_kwh, 2),
            cost_without_battery_dkk=round(cost_base, 2),
            cost_with_plan_dkk=round(cost_plan, 2),
            estimated_savings_dkk=round(cost_base - cost_plan, 2),
        ),
    )


# --- Home Assistant projection ----------------------------------------------


def to_home_assistant(schedule: ScheduleResponse, now: dt.datetime | None = None) -> dict:
    """Shape for a Home Assistant RESTful sensor: ``state`` is the mode of
    the slot containing ``now`` (or ``"pending"`` before the plan starts /
    ``"expired"`` after it ends); ``attributes`` carries the compact plan.

    In HA use ``value_template: "{{ value_json.state }}"`` and
    ``json_attributes: [...]`` (see README "Optional: Schedule export").
    """
    now_ts = pd.Timestamp(now or dt.datetime.now().astimezone())
    if now_ts.tzinfo is None:
        now_ts = now_ts.tz_localize(TZ)
    current: ScheduleSlot | None = None
    next_change: ScheduleSlot | None = None
    for i, slot in enumerate(schedule.slots):
        if pd.Timestamp(slot.start) <= now_ts < pd.Timestamp(slot.end):
            current = slot
            for later in schedule.slots[i + 1 :]:
                if later.mode != slot.mode:
                    next_change = later
                    break
            break

    if current is not None:
        state = current.mode
    elif schedule.slots and now_ts < pd.Timestamp(schedule.slots[0].start):
        state = "pending"
        next_change = schedule.slots[0]
    else:
        state = "expired"

    return {
        "state": state,
        "attributes": {
            "date": schedule.date,
            "friendly_name": "Batteriplan",
            "current_power_kw": current.power_kw if current else 0.0,
            "current_soc_target_pct": current.soc_end_pct if current else None,
            "next_change": next_change.start if next_change else None,
            "next_mode": next_change.mode if next_change else None,
            "charge_hours": [x.start for x in schedule.slots if x.mode == "charge"],
            "discharge_hours": [x.start for x in schedule.slots if x.mode == "discharge"],
            "estimated_savings_dkk": schedule.summary.estimated_savings_dkk,
            "plan": [
                {"start": x.start, "mode": x.mode, "power_kw": x.power_kw, "soc": x.soc_end_pct}
                for x in schedule.slots
            ],
        },
    }
