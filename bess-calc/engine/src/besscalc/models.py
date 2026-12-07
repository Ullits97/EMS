"""Pydantic domain models for the BESS calculator engine.

All energy quantities are kWh, all power kW, all prices DKK unless stated
otherwise. End-user facing strings (disclaimer, assumptions) are Danish.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator

from . import ENGINE_VERSION
from .advanced import AdvancedOverrides, AdvancedParam  # advanced-mode hook
from .day_samples import DaySamples  # day-view hook
from .flex_models import FlexAlternativesResult  # flex-alternatives hook
from .capacity_tariff_models import (  # capacity-tariff hook
    CapacityTariffRequest,
    CapacityTariffResult,
)
from .financing import FinancingResult, FinancingSpec, validate_financing  # financing hook
from .grid_services_models import GridServicesResult, GridServicesSpec  # grid-services hook
from .texts import TEXTS

# Hard requirement (SPEC §10): fixed disclaimer, returned in every result.
# Text lives in the `texts` catalogue (Danish default; English translation).
DISCLAIMER = TEXTS["da"]["disclaimer"]

Orientation = Literal["S", "SE_SW", "E_W"]
ConsumptionProfile = Literal["base", "base_ev", "base_hp", "base_ev_hp"]
EvCharging = Literal["evening", "night"]
PriceArea = Literal["DK1", "DK2"]
Dso = Literal["n1", "radius", "cerius"]
TaxScenario = Literal["low_2026_27", "normalized_post_2027"]
# "optimal" (strategy C) only appears when a request opts in (optimal-dispatch hook)
StrategyName = Literal["self_consumption", "price_optimized", "optimal"]


class BatterySpec(BaseModel):
    name: str
    capacity_kwh: float = Field(gt=0, description="Nominal capacity [kWh]")
    power_kw: float = Field(gt=0, description="Charge = discharge power limit [kW] (MVP)")
    roundtrip_efficiency: float = Field(
        gt=0, le=1, description="AC roundtrip efficiency 0-1, applied as sqrt() per direction"
    )
    depth_of_discharge: float = Field(gt=0, le=1, description="Usable fraction, e.g. 0.90")
    calendar_degradation_pct_yr: float = Field(
        default=1.5, ge=0, lt=100,
        description="Calendar capacity loss per year [% of nominal], linear",
    )
    cycle_life: int = Field(
        default=6000, gt=0,
        description="Full equivalent cycles to 80% SoH; drives cycle aging "
        "(20%/cycle_life capacity loss per equivalent full cycle)",
    )
    lifetime_years: int = Field(default=15, ge=1, le=30, description="Economic horizon [years]")
    price_dkk_installed: float = Field(gt=0, description="Installed price incl. VAT [DKK]")
    # --- advanced-mode hook: installer physics knobs (advanced.py). Omitted
    # from dumps while None, so plain requests are byte-identical to before.
    discharge_power_kw: float | None = Field(
        default=None, gt=0, exclude_if=lambda v: v is None,
        description="Separate discharge power limit [kW]; power_kw is then the charge limit",
    )
    max_soc: float | None = Field(
        default=None, gt=0, le=1, exclude_if=lambda v: v is None,
        description="Top of the SoC window as a fraction of capacity (default 1.0); "
        "the window is [max_soc - depth_of_discharge, max_soc]",
    )
    end_of_life_soh: float | None = Field(
        default=None, gt=0, lt=1, exclude_if=lambda v: v is None,
        description="Below this state of health the battery is retired: no savings for "
        "the rest of the horizon (replacement not modelled)",
    )

    @model_validator(mode="after")
    def _soc_window(self) -> BatterySpec:  # advanced-mode hook
        if self.max_soc is not None and self.depth_of_discharge > self.max_soc + 1e-12:
            raise ValueError("depth_of_discharge must not exceed max_soc")
        return self


class PVSpec(BaseModel):
    kwp: float = Field(gt=0, description="Installed DC capacity [kWp]")
    orientation: Orientation = Field(description="Maps to bundled PVGIS profiles")
    tilt_deg: int = Field(default=35, ge=0, le=90)
    price_dkk_installed: float | None = Field(
        default=None, gt=0, description="Installed price incl. VAT [DKK], optional"
    )
    # advanced-mode hook: yield correction (e.g. tilt) and inverter clipping
    yield_factor: float | None = Field(default=None, gt=0, le=2, exclude_if=lambda v: v is None)
    inverter_limit_kw: float | None = Field(default=None, gt=0, exclude_if=lambda v: v is None)


class ConsumptionSpec(BaseModel):
    annual_kwh: float = Field(gt=0, description="Annual household consumption [kWh]")
    profile: ConsumptionProfile = "base"
    ev_charging: EvCharging = Field(
        default="evening",
        description=(
            "EV charging pattern, used only for profiles with an EV: 'evening' = plug in "
            "and charge on arrival (~17-22, default); 'night' = smart charging in the "
            "cheap night hours (~00-06)"
        ),
    )
    ev_km_per_year: float = Field(
        default=15000.0,
        gt=0,
        le=100000,
        description="EV driving [km/yr]; EV energy = km x 0.18 kWh/km (profiles with an EV)",
    )
    # advanced-mode hook: explicit EV / heat-pump components (advanced.py)
    ev_kwh_per_km: float | None = Field(default=None, gt=0, le=1, exclude_if=lambda v: v is None)
    ev_charger_kw: float | None = Field(default=None, gt=0, le=50, exclude_if=lambda v: v is None)
    ev_charge_start_hour: int | None = Field(default=None, ge=0, le=23, exclude_if=lambda v: v is None)
    ev_charge_end_hour: int | None = Field(default=None, ge=0, le=23, exclude_if=lambda v: v is None)
    hp_annual_kwh: float | None = Field(default=None, ge=0, le=100000, exclude_if=lambda v: v is None)
    # meter-data hook: optional own meter data (meter_data.py); omitted when unset
    consumption_series: list[float] | None = Field(
        default=None,
        exclude_if=lambda v: v is None,
        description="8760 hourly or 35040 15-min kWh values aligned to the reference year; "
        "replaces the synthetic profile and sets annual_kwh to its sum",
    )

    @model_validator(mode="after")
    def _meter_series(self) -> ConsumptionSpec:  # meter-data hook
        if self.consumption_series is not None:
            from .meter_data import series_annual_kwh, validate_consumption_series

            self.consumption_series = validate_consumption_series(self.consumption_series)
            self.annual_kwh = series_annual_kwh(self.consumption_series)
        return self


class SiteSpec(BaseModel):
    price_area: PriceArea
    dso: Dso = Field(description="Tariff catalog used for the calculation")
    dso_display_name: str | None = Field(
        default=None,
        min_length=1,
        max_length=60,
        pattern=r"^[\w .,&()/'-]+$",
        description=(
            "Name of the customer's actual grid company when it differs from the tariff "
            "catalog `dso` (approximation); only affects the assumptions text"
        ),
    )
    supplier_markup_dkk_kwh: float = Field(
        default=0.04, ge=0, description="Supplier spot add-on [DKK/kWh, ex VAT]"
    )
    contract: Literal["spot"] = "spot"  # fixed-price contracts out of scope in MVP
    # advanced-mode hook: no paid export, and DSO rate overrides by
    # "<season>_<band>" (hours stay those of `dso`); omitted while default
    export_allowed: bool = Field(default=True, exclude_if=lambda v: v)
    tariff_rates_dkk_kwh: dict[str, float] | None = Field(default=None, exclude_if=lambda v: v is None)


class ScenarioConfig(BaseModel):
    tax_scenario: TaxScenario = "low_2026_27"
    realism_factor: float = Field(
        default=0.90, gt=0, le=1,
        description="Scales strategy-B gains vs perfect-information upper bound",
    )
    discount_rate: float = Field(default=0.04, ge=0, lt=1)
    spot_escalation_rate: float = Field(
        default=0.0, ge=-0.10, le=0.20,
        description="Annual change of spot prices over the lifetime, fraction (0.02 = +2%/yr); "
        "year 1 uses the reference year unchanged",
    )
    tariff_escalation_rate: float = Field(
        default=0.0, ge=-0.10, le=0.20,
        description="Annual change of DSO + Energinet tariffs (not elafgift), fraction",
    )


class SimulationRequest(BaseModel):
    battery: BatterySpec
    pv: PVSpec | None = None
    consumption: ConsumptionSpec
    site: SiteSpec
    scenario: ScenarioConfig = ScenarioConfig()
    # --- opt-in feature inputs: each is omitted from dumps (input_echo, cache
    # keys) while None, so requests without them are byte-identical to before.
    financing: FinancingSpec | None = Field(default=None, exclude_if=lambda v: v is None)
    # grid-services hook: optional aggregator scenario (grid_services.py)
    grid_services: GridServicesSpec | None = Field(default=None, exclude_if=lambda v: v is None)
    # day-view hook: opt-in sample days; omitted from input_echo unless true
    include_day_samples: bool = Field(default=False, exclude_if=lambda v: not v)
    # flex-alternatives hook: opt-in battery-vs-flexibility analysis
    include_flex_alternatives: bool = Field(default=False, exclude_if=lambda v: not v)
    # capacity-tariff hook: optional effektbetaling scenario (capacity_tariff.py)
    capacity_tariff: CapacityTariffRequest | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    # advanced-mode hook: installer overrides (advanced.py), token-gated in the API
    advanced: AdvancedOverrides | None = Field(default=None, exclude_if=lambda v: v is None)

    @model_validator(mode="after")
    def _feature_checks(self) -> SimulationRequest:
        validate_financing(self)  # financing hook
        return self


class SavingsBreakdown(BaseModel):
    """Decomposed annual (or lifetime-aggregate) figures for one strategy."""

    savings_self_consumption_dkk: float
    savings_arbitrage_dkk: float
    savings_tariff_avoidance_dkk: float
    savings_total_dkk: float
    baseline_cost_dkk: float = Field(description="Grid cost without battery, same PV [DKK]")
    cost_with_battery_dkk: float


class DegradationSummary(BaseModel):
    """Battery aging along one strategy's own dispatch (calendar + cycle).

    For the price-optimized strategy this is the simulated (unscaled)
    dispatch; the realism factor scales savings, not aging.
    """

    soh_by_year_pct: list[float] = Field(
        description="State of health at the start of each lifetime year [% of nominal]"
    )
    soh_end_of_life_pct: float = Field(description="State of health after the last year [%]")
    equivalent_full_cycles_year1: float = Field(description="Equivalent full cycles in year 1")
    equivalent_full_cycles_avg: float = Field(
        description="Lifetime-average equivalent full cycles per year"
    )
    equivalent_full_cycles_total: float = Field(description="Equivalent full cycles, lifetime")
    cycle_life_used_pct: float = Field(
        description="Lifetime cycles as share of the rated cycle_life [%]"
    )
    capacity_loss_calendar_pct: float = Field(
        description="Cumulative calendar capacity loss [% of nominal]"
    )
    capacity_loss_cycle_pct: float = Field(
        description="Cumulative cycle-induced capacity loss [% of nominal]"
    )
    end_of_life_threshold_pct: float = Field(description="End-of-life SoH threshold [%]")
    end_of_life_year: int | None = Field(
        description="Year in which SoH reaches the threshold; None if not within the horizon"
    )
    reaches_end_of_life: bool = Field(
        description="True if SoH reaches the threshold within the economic lifetime"
    )


class StrategyEconomics(BaseModel):
    strategy: StrategyName
    label_da: str = Field(description="Danish display label for the strategy")
    year1: SavingsBreakdown = Field(description="Year-1 figures, headline (realism-scaled)")
    year1_upper: SavingsBreakdown = Field(description="Year-1 upper bound (unscaled)")
    lifetime: SavingsBreakdown = Field(description="Lifetime aggregate, headline")
    lifetime_upper: SavingsBreakdown = Field(description="Lifetime aggregate, upper bound")
    annual_savings_dkk_low: float = Field(
        description="Lifetime-average annual savings, lower end of headline/unscaled interval"
    )
    annual_savings_dkk_high: float = Field(
        description="Lifetime-average annual savings, upper end of headline/unscaled interval"
    )
    payback_years_low: float | None = Field(
        description="Shortest payback (from higher savings); None if never within horizon"
    )
    payback_years_high: float | None = Field(
        description="Longest payback (from lower savings); None if never within horizon"
    )
    npv_dkk: float = Field(
        description="NPV over lifetime at discount rate, lower end of interval"
    )
    npv_dkk_high: float = Field(description="NPV, upper end of interval")
    degradation: DegradationSummary = Field(
        description="Capacity aging along this strategy's dispatch"
    )


class PVEconomics(BaseModel):
    """Standalone PV-only business case (no battery), SPEC-adjacent extension.

    Single-point figures: unlike StrategyEconomics, there is no dispatch
    strategy to blend (no battery involved), so there is no realism-factor
    uncertainty band to express as an interval.
    """

    price_dkk_installed: float
    cost_without_pv_dkk_year1: float = Field(
        description="Grid cost with neither PV nor battery, year 1 [DKK]"
    )
    cost_with_pv_only_dkk_year1: float = Field(description="Grid cost with PV, no battery [DKK]")
    savings_dkk_year1: float
    savings_dkk_avg: float = Field(description="Lifetime-average annual savings [DKK]")
    payback_years: float | None
    npv_dkk: float


class PackageEconomics(BaseModel):
    """Combined PV+battery investment case (installer's single quote), vs.
    no system at all. Interval, like StrategyEconomics, because it includes
    the battery's dispatch strategy (price_optimized)."""

    price_dkk_installed: float = Field(description="Combined PV + battery price [DKK]")
    annual_savings_dkk_low: float
    annual_savings_dkk_high: float
    payback_years_low: float | None
    payback_years_high: float | None
    npv_dkk: float
    npv_dkk_high: float


class CaseEconomics(BaseModel):
    """Compact economics of one strategy under one sensitivity case."""

    savings_year1_dkk_low: float = Field(description="Year-1 savings, headline")
    savings_year1_dkk_high: float = Field(description="Year-1 savings, upper bound")
    annual_savings_dkk_low: float = Field(description="Lifetime-average annual savings, headline")
    annual_savings_dkk_high: float = Field(description="Lifetime-average annual savings, upper")
    payback_years_low: float | None
    payback_years_high: float | None
    npv_dkk: float
    npv_dkk_high: float


SensitivityDriver = Literal["base", "spot", "tariffs", "tax", "discount_rate"]


class SensitivityCase(BaseModel):
    key: str
    driver: SensitivityDriver
    label_da: str
    label: str = Field(default="", description="Display label in the requested language")
    strategies: dict[StrategyName, CaseEconomics]
    exact: bool = Field(
        description="True if computed by full lifetime simulation or exact recomputation; "
        "False if approximated from sampled years (see SensitivityAnalysis.assumptions)"
    )


class TornadoBar(BaseModel):
    """NPV swing of one input (price_optimized, headline NPV)."""

    driver: SensitivityDriver
    label_da: str
    label: str = Field(default="", description="Display label in the requested language")
    low_case: str | None = Field(description="Case key giving the lower NPV")
    high_case: str | None = Field(description="Case key giving the higher NPV")
    npv_low_dkk: float
    npv_high_dkk: float
    swing_dkk: float = Field(description="npv_high_dkk - npv_low_dkk; bars sorted by this")


class PriceUncertaintyInterval(BaseModel):
    """Envelope over the base and all price/tariff/tax cases (price_optimized):
    lowest headline to highest upper-bound figure. Not a statistical
    confidence interval."""

    annual_savings_dkk_low: float
    annual_savings_dkk_high: float
    payback_years_low: float | None = Field(description="Shortest payback across cases")
    payback_years_high: float | None = Field(
        description="Longest payback across cases; None if some case never pays back"
    )
    npv_dkk_low: float
    npv_dkk_high: float


class SensitivityAnalysis(BaseModel):
    base_npv_dkk: float = Field(description="Headline price_optimized NPV of the main result")
    cases: list[SensitivityCase]
    tornado: list[TornadoBar] = Field(description="Sorted by swing, largest first")
    price_uncertainty: PriceUncertaintyInterval
    max_approximation_error_pct: float = Field(
        description="Documented max NPV error of approximated cases vs full runs, "
        "as % of battery price (measured on golden cases)"
    )
    assumptions: list[str] = Field(description="Danish description of the cases")


class OptimalDispatchReport(BaseModel):
    """optimal-dispatch hook: diagnostics of strategy C (only when requested)."""

    label_da: str = "Optimeret styring (avanceret)"
    realism_factor: float
    wear_cost_dkk_kwh: float
    year1_savings_realistic_dkk: float = Field(description="C-realistic, unscaled, year 1")
    year1_savings_perfect_dkk: float = Field(description="Perfect-foresight reference, year 1")
    year1_savings_self_consumption_dkk: float = Field(description="Strategy A, year 1")
    year1_savings_price_optimized_dkk: float = Field(description="Strategy B unscaled, year 1")
    foresight_capture: float | None = Field(
        description="(C_real - A) / (C_perfect - A), year 1; None if no gain is possible"
    )
    cycles_year1: dict[str, float] = Field(description="Full equivalent cycles in year 1")
    grid_charge_kwh_year1: float
    exact_years: list[int] = Field(description="Lifetime years (1-based) solved exactly")
    runtime_ms: float


class SimulationResult(BaseModel):
    strategies: dict[StrategyName, StrategyEconomics]
    reference_year: int
    assumptions: list[str] = Field(description="Machine-generated, rendered in UI (Danish unless language=en)")
    disclaimer: str = DISCLAIMER
    engine_version: str = ENGINE_VERSION
    input_echo: SimulationRequest = Field(description="Exact input, so results are reproducible")
    cost_without_pv_dkk_year1: float = Field(
        description="Grid cost with neither PV nor battery, year 1 [DKK]"
    )
    pv_economics: PVEconomics | None = Field(
        default=None, description="Set only when PV is present with a price"
    )
    package_economics: PackageEconomics | None = Field(
        default=None, description="Set only when PV is present with a price"
    )
    sensitivity: SensitivityAnalysis | None = Field(
        default=None, description="Price sensitivity block; only set when requested"
    )
    evening_peak_kw: float = Field(
        default=0.0,
        description=(
            "Typical high evening peak of the simulated household load [kW]: 90th "
            "percentile over days of the highest hourly-average load 17-22"
        ),
    )
    sizing_hints: list[str] = Field(
        default_factory=list,
        description="Danish sizing sanity hints (e.g. battery power vs evening peak)",
    )
    # --- opt-in feature outputs: omitted from the response while None.
    financing: FinancingResult | None = Field(
        default=None,
        exclude_if=lambda v: v is None,
        description="Loan vs. savings view; only set when request.financing is given",
    )  # financing hook
    grid_services: GridServicesResult | None = Field(
        default=None, exclude_if=lambda v: v is None
    )  # grid-services hook
    capacity_tariff: CapacityTariffResult | None = Field(
        default=None, exclude_if=lambda v: v is None
    )  # capacity-tariff hook
    day_samples: DaySamples | None = Field(
        default=None, exclude_if=lambda v: v is None
    )  # day-view hook: only set when request.include_day_samples is true
    flex_alternatives: FlexAlternativesResult | None = Field(
        default=None,
        exclude_if=lambda v: v is None,
        description="Battery vs. price-smart EV/heat pump; only when requested",
    )  # flex-alternatives hook
    # advanced-mode hook: only for requests with an `advanced` block
    advanced_used: list[AdvancedParam] | None = Field(default=None, exclude_if=lambda v: v is None)
    effective_input: SimulationRequest | None = Field(
        default=None, exclude_if=lambda v: v is None,
        description="The request actually simulated after applying `advanced`",
    )
    optimal_dispatch: OptimalDispatchReport | None = Field(
        default=None, exclude_if=lambda v: v is None,
        description="Strategy C diagnostics; only when the request opted in",
    )  # optimal-dispatch hook
