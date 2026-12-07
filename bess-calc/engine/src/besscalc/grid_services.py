"""Optional "Netydelser via aggregator" scenario (ancillary-service revenue).

Danish aggregators pool home batteries into Energinet's reserve markets
(FCR-D up/down, FCR-N, mFRR) and pay the owner a share of the capacity
revenue. Selling reserve binds part of the battery:

* a share of the battery *power* (e.g. 50%) must be held for activation, and
* an SoC band (e.g. 30-70% of nominal capacity) is bound to the reserve so it
  can be delivered in either direction.

Model (second pass, no changes to the dispatch loop):

1. The normal simulation runs unchanged with the full battery.
2. A second simulation runs the *same* strategies on a reduced-capability
   "household" battery: power x (1 - share), usable energy minus the part of
   the SoC band that overlaps the usable window. This is a virtual partition
   of the physical battery: household dispatch never exceeds its share, so the
   reserved power and energy stay free for the aggregator in every slot.
3. Lost household savings = full - reduced savings, scaled linearly by the
   share of hours actually contracted (exact for 24 h/day; a simplification
   for partial-day contracts, since the daily-horizon rules cannot cheaply
   re-plan around reservation windows).
4. Owner revenue = reserved MW x contracted hours x availability x capacity
   price x owner payout share, as a low/high range with a declining price
   path (markets are saturating), minus a simple wear cost for activation
   cycling (extra full cycles x installed price / cycle_life).

Everything here is opt-in: run_simulation is wrapped by `with_grid_services`,
which returns the original function's result untouched unless the request
carries an enabled `grid_services` block.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache, wraps
from typing import Callable

import yaml

from .data import CONFIG_DIR, STEP_HOURS, DataError
from .grid_services_models import (
    GridServicesResult,
    GridServicesSpec,
    GridServicesStrategyEffect,
)
from .models import BatterySpec, SimulationRequest, SimulationResult
from .texts import DEFAULT_LANGUAGE, format_number, normalize_language, text

DAYS_PER_YEAR = 365
# Floor for a household battery that has no usable energy left (the engine
# needs capacity > 0); mirrors the "tiny battery" golden sanity case.
_MIN_HOUSEHOLD_KWH = 1e-3


@lru_cache(maxsize=None)
def load_grid_services_config() -> dict:
    path = CONFIG_DIR / "grid_services.yaml"
    if not path.exists():
        raise DataError(f"Missing bundled config file: {path}")
    with open(path, encoding="utf-8") as fh:
        return yaml.safe_load(fh)


@dataclass(frozen=True)
class ResolvedGridServices:
    """Request block merged with config defaults."""

    product: str
    label_da: str
    label_en: str
    price_low: float  # DKK/MW/h
    price_high: float
    extra_cycles_per_year: float
    share: float
    owner_share: float
    soc_band_low: float
    soc_band_high: float
    hours_per_day: float
    availability: float
    decline_low_case: float
    decline_high_case: float
    verified: bool

    def label(self, language: str) -> str:
        return self.label_en if normalize_language(language) == "en" else self.label_da

    @property
    def contracted_fraction(self) -> float:
        return self.hours_per_day / 24.0

    @property
    def contracted_hours_per_year(self) -> float:
        return self.hours_per_day * DAYS_PER_YEAR


def resolve(spec: GridServicesSpec, cfg: dict | None = None) -> ResolvedGridServices:
    cfg = cfg or load_grid_services_config()
    d = cfg["defaults"]
    product = spec.product or d["product"]
    pcfg = cfg["products"][product]
    band = d["soc_band"]
    low = spec.soc_band_low if spec.soc_band_low is not None else float(band[0])
    high = spec.soc_band_high if spec.soc_band_high is not None else float(band[1])
    if low >= high:
        raise ValueError("soc_band_low must be below soc_band_high")
    decline = cfg["annual_price_decline"]
    return ResolvedGridServices(
        product=product,
        label_da=pcfg["label_da"],
        label_en=pcfg.get("label_en", pcfg["label_da"]),
        price_low=float(pcfg["capacity_price_dkk_per_mw_h"]["low"]),
        price_high=float(pcfg["capacity_price_dkk_per_mw_h"]["high"]),
        extra_cycles_per_year=float(pcfg.get("extra_full_cycles_per_year", 0.0)),
        share=spec.share if spec.share is not None else float(d["reserved_power_share"]),
        owner_share=(
            spec.aggregator_share
            if spec.aggregator_share is not None
            else float(d["owner_share"])
        ),
        soc_band_low=low,
        soc_band_high=high,
        hours_per_day=(
            spec.contracted_hours_per_day
            if spec.contracted_hours_per_day is not None
            else float(d["contracted_hours_per_day"])
        ),
        availability=float(d["availability"]),
        decline_low_case=float(decline["low"]),
        decline_high_case=float(decline["high"]),
        verified=bool(cfg.get("meta", {}).get("verified", False)),
    )


# --- battery partition ---------------------------------------------------------


def reserved_power_kw(battery: BatterySpec, r: ResolvedGridServices) -> float:
    return battery.power_kw * r.share


def reserved_energy_kwh(battery: BatterySpec, r: ResolvedGridServices) -> float:
    """Usable energy bound to the reserve: the part of the SoC band that lies
    inside the battery's usable window [1 - DoD, 1] (fractions of nominal)."""
    window_low = 1.0 - battery.depth_of_discharge
    overlap = max(0.0, min(r.soc_band_high, 1.0) - max(r.soc_band_low, window_low))
    return overlap * battery.capacity_kwh


def household_battery(battery: BatterySpec, r: ResolvedGridServices) -> BatterySpec:
    """Reduced-capability battery left for the household strategy.

    Same chemistry, efficiency, DoD, degradation and price; power and usable
    energy reduced by the reservation. Capacity is rescaled so that
    DoD x capacity equals the household's usable energy.
    """
    usable = battery.depth_of_discharge * battery.capacity_kwh - reserved_energy_kwh(battery, r)
    capacity = max(usable / battery.depth_of_discharge, _MIN_HOUSEHOLD_KWH)
    power = battery.power_kw - reserved_power_kw(battery, r)
    return battery.model_copy(
        update={
            "name": f"{battery.name} (husstandsandel)",
            "capacity_kwh": capacity,
            "power_kw": power,
        }
    )


def household_step_limit_kwh(battery: BatterySpec, r: ResolvedGridServices) -> float:
    """Max bus-side energy per 15-min step the household strategy may move."""
    return (battery.power_kw - reserved_power_kw(battery, r)) * STEP_HOURS


# --- revenue -------------------------------------------------------------------


def _price_path_mean(decline: float, years: int) -> float:
    """Mean of (1 - decline)^y over y = 0..years-1 (year 1 undiscounted)."""
    return sum((1.0 - decline) ** y for y in range(years)) / years


def annual_revenue_dkk(
    battery: BatterySpec, r: ResolvedGridServices
) -> tuple[float, float, float, float]:
    """Owner revenue: (year1_low, year1_high, lifetime_avg_low, lifetime_avg_high)."""
    mw_hours = (
        reserved_power_kw(battery, r) / 1000.0 * r.contracted_hours_per_year * r.availability
    )
    base = mw_hours * r.owner_share
    y1_low = base * r.price_low
    y1_high = base * r.price_high
    years = battery.lifetime_years
    return (
        y1_low,
        y1_high,
        y1_low * _price_path_mean(r.decline_low_case, years),
        y1_high * _price_path_mean(r.decline_high_case, years),
    )


def wear_cost_dkk_per_year(battery: BatterySpec, r: ResolvedGridServices) -> float:
    """Extra activation cycling valued at the installed price per rated cycle."""
    return r.extra_cycles_per_year * battery.price_dkk_installed / battery.cycle_life


# --- result assembly -------------------------------------------------------------


def _strategy_effect(
    full: SimulationResult,
    reduced: SimulationResult,
    name: str,
    r: ResolvedGridServices,
    revenue: tuple[float, float, float, float],
    wear: float,
) -> GridServicesStrategyEffect:
    f, red = full.strategies[name], reduced.strategies[name]
    frac = r.contracted_fraction
    lost_y1 = sorted(
        (
            (f.year1.savings_total_dkk - red.year1.savings_total_dkk) * frac,
            (f.year1_upper.savings_total_dkk - red.year1_upper.savings_total_dkk) * frac,
        )
    )
    lost_avg = sorted(
        (
            (f.annual_savings_dkk_low - red.annual_savings_dkk_low) * frac,
            (f.annual_savings_dkk_high - red.annual_savings_dkk_high) * frac,
        )
    )
    y1_low, y1_high, avg_low, avg_high = revenue
    return GridServicesStrategyEffect(
        lost_savings_year1_dkk_low=lost_y1[0],
        lost_savings_year1_dkk_high=lost_y1[1],
        lost_savings_avg_dkk_low=lost_avg[0],
        lost_savings_avg_dkk_high=lost_avg[1],
        net_year1_dkk_low=y1_low - lost_y1[1] - wear,
        net_year1_dkk_high=y1_high - lost_y1[0] - wear,
        net_avg_dkk_low=avg_low - lost_avg[1] - wear,
        net_avg_dkk_high=avg_high - lost_avg[0] - wear,
    )


def _pct(x: float) -> str:
    return f"{x * 100:.0f}"


def build_assumptions(
    battery: BatterySpec,
    r: ResolvedGridServices,
    household: BatterySpec,
    wear: float,
    language: str = DEFAULT_LANGUAGE,
) -> list[str]:
    """Scenario assumption lines (texts.py `gs_*`) in `language`."""
    reserved_kw = reserved_power_kw(battery, r)
    lines = [
        text(
            language,
            "gs_scenario",
            verified="" if r.verified else text(language, "gs_not_verified"),
        ),
        text(
            language,
            "gs_reservation",
            label=r.label(language),
            reserved_kw=format_number(language, reserved_kw, 1),
            share_pct=_pct(r.share),
            band_low=_pct(r.soc_band_low),
            band_high=_pct(r.soc_band_high),
            hours=format_number(language, r.hours_per_day, 0),
            household_kw=format_number(language, household.power_kw, 1),
            household_kwh=format_number(
                language, household.capacity_kwh * household.depth_of_discharge, 1
            ),
        ),
        text(
            language,
            "gs_prices",
            price_low=f"{r.price_low:.0f}",
            price_high=f"{r.price_high:.0f}",
            availability_pct=_pct(r.availability),
            owner_pct=_pct(r.owner_share),
            decline_low_pct=_pct(r.decline_low_case),
            decline_high_pct=_pct(r.decline_high_case),
        ),
        text(
            language,
            "gs_wear",
            cycles=format_number(language, r.extra_cycles_per_year, 0),
            wear=f"{wear:.0f}",
        ),
    ]
    if r.contracted_fraction < 1.0:
        lines.append(text(language, "gs_linear"))
    return lines


def build_assumptions_da(
    battery: BatterySpec, r: ResolvedGridServices, household: BatterySpec, wear: float
) -> list[str]:
    return build_assumptions(battery, r, household, wear, "da")


def evaluate(
    request: SimulationRequest,
    full: SimulationResult,
    reduced: SimulationResult,
    r: ResolvedGridServices,
    language: str = DEFAULT_LANGUAGE,
) -> GridServicesResult:
    battery = request.battery
    household = household_battery(battery, r)
    revenue = annual_revenue_dkk(battery, r)
    wear = wear_cost_dkk_per_year(battery, r)
    return GridServicesResult(
        product=r.product,
        product_label_da=r.label_da,
        label=text(language, "gs_title"),
        product_label=r.label(language),
        reserved_power_kw=reserved_power_kw(battery, r),
        household_power_kw=household.power_kw,
        soc_band_low=r.soc_band_low,
        soc_band_high=r.soc_band_high,
        reserved_energy_kwh=reserved_energy_kwh(battery, r),
        household_usable_kwh=household.capacity_kwh * household.depth_of_discharge,
        contracted_hours_per_year=r.contracted_hours_per_year,
        availability=r.availability,
        owner_share=r.owner_share,
        capacity_price_dkk_per_mw_h_low=r.price_low,
        capacity_price_dkk_per_mw_h_high=r.price_high,
        annual_price_decline_low_case=r.decline_low_case,
        annual_price_decline_high_case=r.decline_high_case,
        revenue_year1_dkk_low=revenue[0],
        revenue_year1_dkk_high=revenue[1],
        revenue_avg_dkk_low=revenue[2],
        revenue_avg_dkk_high=revenue[3],
        wear_cost_dkk_per_year=wear,
        strategies={
            name: _strategy_effect(full, reduced, name, r, revenue, wear)
            for name in full.strategies
        },
        assumptions=build_assumptions(battery, r, household, wear, language),
        verified=r.verified,
    )


Runner = Callable[..., SimulationResult]


def with_grid_services(run: Runner | None = None, *, reduced_run: Runner | None = None):
    """Wrap a `(request, language)` runner (run_simulation, or the sensitivity
    runner): a no-op unless request.grid_services is enabled.

    The reduced-battery comparison run uses `reduced_run` (default: `run`
    itself), so the sensitivity runner can compare against a plain run.
    Usable as `@with_grid_services` or `with_grid_services(f, reduced_run=g)`.
    """

    def decorate(inner: Runner) -> Runner:
        @wraps(inner)
        def wrapper(request: SimulationRequest, language: str = DEFAULT_LANGUAGE):
            spec = request.grid_services
            if spec is None or not spec.enabled:
                return inner(request, language)
            r = resolve(spec)
            base_request = request.model_copy(update={"grid_services": None})
            full = inner(base_request, language)
            reduced = (reduced_run or inner)(
                base_request.model_copy(
                    update={"battery": household_battery(request.battery, r)}
                ),
                language,
            )
            block = evaluate(request, full, reduced, r, language)
            return full.model_copy(
                update={
                    "input_echo": request,
                    "assumptions": full.assumptions + block.assumptions,
                    "grid_services": block,
                }
            )

        return wrapper

    return decorate(run) if run is not None else decorate
