"""Pydantic domain models for the BESS calculator engine.

All energy quantities are kWh, all power kW, all prices DKK unless stated
otherwise. End-user facing strings (disclaimer, assumptions) are Danish.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_serializer, model_validator

from . import ENGINE_VERSION
from .advanced import AdvancedOverrides, AdvancedParam, omit_none_keys  # advanced-mode hook
from .contract import CONTRACT_FIELDS, ContractType, validate_contract  # electricity-contract hook
from .co2 import Co2Summary  # co2 hook
from .custom_load import SeriesInfo, SeriesKwh, check_series_request, custom_load_hooks  # eloverblik hook
from .price_scenario_models import PriceScenarios  # price-scenarios hook
from .ancillary import AncillaryResult, AncillarySpec, check_ancillary  # ancillary hook

# Hard requirement (SPEC §10): fixed disclaimer, returned in every result.
DISCLAIMER = (
    "Beregningen er vejledende og baseret på historiske priser og "
    "standardforudsætninger. Den udgør ikke finansiel, teknisk eller "
    "skattemæssig rådgivning. Faktiske besparelser afhænger af fremtidige "
    "elpriser, afgifter, tariffer, forbrugsmønster og batteriets faktiske "
    "ydelse og kan afvige væsentligt."
)

Orientation = Literal["S", "SE_SW", "E_W"]
ConsumptionProfile = Literal["base", "base_ev", "base_hp", "base_ev_hp"]
PriceArea = Literal["DK1", "DK2"]
Dso = Literal["n1", "radius", "cerius"]
TaxScenario = Literal["low_2026_27", "normalized_post_2027"]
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
        default=1.5, ge=0, lt=100, description="Calendar capacity loss per year [% of nominal]"
    )
    cycle_life: int = Field(
        default=6000,
        gt=0,
        description="Full equivalent cycles to 80% SoH; drives cycle aging "
        "(20%/cycle_life capacity loss per equivalent full cycle)",
    )
    lifetime_years: int = Field(default=15, ge=1, le=30, description="Economic horizon [years]")
    price_dkk_installed: float = Field(gt=0, description="Installed price incl. VAT [DKK]")


class PVSpec(BaseModel):
    kwp: float = Field(gt=0, description="Installed DC capacity [kWp]")
    orientation: Orientation = Field(description="Maps to bundled PVGIS profiles")
    tilt_deg: int = Field(default=35, ge=0, le=90)
    price_dkk_installed: float | None = Field(
        default=None, gt=0, description="Installed price incl. VAT [DKK], optional"
    )
    # --- existing-solar hook (see pv_ownership.py) ---
    ownership: Literal["existing", "considering"] | None = Field(
        default=None,
        description="'existing': panels already owned (price ignored, no PV/package case); "
        "'considering' or omitted: PV price counts where a package is shown",
    )

    @model_serializer(mode="wrap")
    def _omit_unset_ownership(self, handler):  # keeps old responses byte-identical
        data = handler(self)
        if self.ownership is None and isinstance(data, dict):
            data.pop("ownership", None)
        return data
    # --- end existing-solar hook ---


class ConsumptionSpec(BaseModel):
    annual_kwh: float = Field(gt=0, description="Annual household consumption [kWh]")
    profile: ConsumptionProfile = "base"
    # --- eloverblik hook: own metered load instead of the profile (custom_load.py) ---
    series_kwh: SeriesKwh | None = None
    export_series_kwh: SeriesKwh | None = None
    series_net_of_pv: bool | None = None
    series_info: SeriesInfo | None = None
    series_prepare, series_finish, omit_series_when_none = custom_load_hooks()
    # --- end eloverblik hook ---


class SiteSpec(BaseModel):
    price_area: PriceArea
    dso: Dso
    supplier_markup_dkk_kwh: float = Field(
        default=0.04, ge=0, description="Supplier spot add-on [DKK/kWh, ex VAT]"
    )
    # --- electricity-contract hook (see contract.py); None = not stated ---
    contract: ContractType = "spot"  # "fixed" = fastpris (needs fixed_price_dkk_kwh)
    fixed_price_dkk_kwh: float | None = Field(
        default=None, ge=0, le=5, description="Fixed energy price [DKK/kWh, ex VAT]"
    )
    sell_fee_dkk_kwh: float | None = Field(
        default=None, ge=0, le=1, description="Supplier fee deducted from spot on sold kWh [DKK/kWh]"
    )
    sell_price_fixed_dkk_kwh: float | None = Field(
        default=None, ge=0, le=5, description="Fixed payment per sold kWh [DKK/kWh]"
    )
    subscription_dkk_month: float | None = Field(
        default=None, ge=0, le=2000, description="Supplier subscription [DKK/month]; informational"
    )
    omit_contract_when_none = omit_none_keys(*CONTRACT_FIELDS)

    @model_validator(mode="after")
    def _contract_rules(self) -> SiteSpec:
        validate_contract(self)
        return self
    # --- end electricity-contract hook ---


class ScenarioConfig(BaseModel):
    tax_scenario: TaxScenario = "low_2026_27"
    realism_factor: float = Field(
        default=0.90, gt=0, le=1,
        description="Scales strategy-B gains vs perfect-information upper bound",
    )
    discount_rate: float = Field(default=0.04, ge=0, lt=1)
    # optimal-dispatch hook: strategy C ("Optimal styring (beta)").
    # None = auto (computed when PV is present), True = always, False = never.
    optimal_dispatch: bool | None = Field(
        default=None,
        description="Compute the optimal strategy C: unset = only with PV, true/false = force",
    )
    # dso-years hook (dso_years.py): DSO tariff per year. None = default
    # "published_then_flat"; "first_year_flat" = year-1 tariff every year.
    dso_tariff_rule: Literal["published_then_flat", "first_year_flat"] | None = Field(
        default=None,
        description="DSO tariff years: published sheets, then the last one held flat "
        "(default), or the year-1 tariff for every year",
    )
    # price-scenarios hook: low/middle/high volatility (price_scenarios.py).
    # Opt-in: true = computed (plain requests); unset/false = not computed.
    price_scenarios: bool | None = Field(
        default=None, description="Also compute the low/middle/high price scenarios (opt-in)"
    )
    omit_optimal_when_none = omit_none_keys("optimal_dispatch", "dso_tariff_rule", "price_scenarios")


class SimulationRequest(BaseModel):
    battery: BatterySpec
    pv: PVSpec | None = None
    consumption: ConsumptionSpec
    site: SiteSpec
    scenario: ScenarioConfig = ScenarioConfig()
    # advanced-mode hook: installer overrides (advanced.py); omitted from output when None
    advanced: AdvancedOverrides | None = None
    # ancillary hook: systemydelser via an aggregator (ancillary.py); omitted when None
    ancillary: AncillarySpec | None = None
    check_ancillary_hook = model_validator(mode="wrap")(check_ancillary)
    omit_advanced_when_none = omit_none_keys("advanced", "ancillary")
    series_check = model_validator(mode="after")(check_series_request)  # eloverblik hook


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

    For the price-optimized and optimal strategies this follows the
    simulated (unscaled) dispatch; the realism factor scales savings, not
    aging.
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
    annual_savings_dkk_low: float = Field(description="Lifetime-average annual savings, headline")
    annual_savings_dkk_high: float = Field(description="Lifetime-average annual savings, upper bound")
    payback_years_low: float | None = Field(
        description="Shortest payback (from upper-bound savings); None if never within horizon"
    )
    payback_years_high: float | None = Field(
        description="Longest payback (from headline savings); None if never within horizon"
    )
    npv_dkk: float = Field(
        description="NPV over lifetime at discount rate, lower end of the headline/unscaled interval"
    )
    npv_dkk_high: float = Field(description="NPV, upper end of the interval")
    degradation: DegradationSummary | None = Field(
        default=None, description="Capacity aging along this strategy's dispatch"
    )


class OptimalDispatchInfo(BaseModel):
    """How strategy C ("optimal") was computed (set only when it was)."""

    computed_because: Literal["pv", "requested"] = Field(
        description="'pv': automatic because the household has PV; 'requested': forced"
    )
    realism_factor: float = Field(description="Headline = A + realism_factor * (C - A)")
    wear_cost_dkk_kwh: float = Field(description="Wear penalty in the dispatch objective")
    decision_hour: int = Field(description="Local hour of the daily re-planning")
    exact_years: list[int] = Field(
        description="Lifetime years (1-based) solved exactly; others interpolated"
    )


# --- wear-cost hook (wear.py, wear_report.py) ---
class WearOutcome(BaseModel):
    """Strategy B′ over the horizon with or without the wear cost (headline figures)."""

    annual_savings_dkk: float = Field(description="Average annual savings, headline [DKK]")
    npv_dkk: float = Field(description="NPV of the headline savings [DKK]")
    equivalent_full_cycles_avg: float = Field(description="Average equivalent full cycles per year")
    soh_end_of_life_pct: float = Field(description="State of health after the last year [%]")


class WearCostInfo(BaseModel):
    """The marginal wear cost that steers B′ and C (never booked as a cost)."""

    wear_cost_dkk_kwh: float = Field(description="Wear cost per delivered kWh used by B′ and C")
    source: Literal["computed", "override"] = Field(
        description="'computed': value-based fixed point; 'override': set in advanced mode"
    )
    passes: int = Field(description="Lifetime simulations of B′ (pass 0 has wear cost 0)")
    history_dkk_kwh: list[float] = Field(description="Recomputed wear cost after each pass")
    wear_cost_by_year_dkk_kwh: list[float] | None = Field(
        description="Marginal wear cost per year of the final pass (falls to 0 at the horizon)"
    )
    capacity_value_dkk_kwh_yr: float | None = Field(
        description="Average value of 1 kWh usable capacity per year (B′ savings, finite difference)"
    )
    capacity_loss_kwh_per_kwh: float | None = Field(
        description="Usable capacity lost per delivered kWh in year 1 [kWh/kWh]"
    )
    with_wear: WearOutcome | None = Field(description="B′ with the wear cost (this result)")
    without_wear: WearOutcome | None = Field(description="B′ with wear cost 0, for comparison")
# --- end wear-cost hook ---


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


class DsoTariffYear(BaseModel):
    """dso-years hook: which DSO tariff a simulation year uses."""

    year: int = Field(description="Calendar year")
    tariff_year: int = Field(description="Year of the DSO tariff sheet applied")
    known: bool = Field(description="True: the year's own published tariff; False: assumed")


class SimulationResult(BaseModel):
    strategies: dict[StrategyName, StrategyEconomics]
    reference_year: int
    assumptions: list[str] = Field(description="Machine-generated, rendered in UI (Danish)")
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
    cost_without_pv_dkk_avg: float = Field(
        description="Grid cost with neither PV nor battery, average per year over the horizon [DKK]"
    )
    start_year: int = Field(description="Calendar year of simulation year 1")
    elafgift_dkk_kwh_by_year: list[float] = Field(
        description="Elafgift [DKK/kWh ex VAT] per simulation year (index 0 = start_year); "
        "lets the UI explain why year-1 savings differ from the lifetime average"
    )
    # advanced-mode hook: set only for requests with an `advanced` block (advanced.py)
    advanced_used: list[AdvancedParam] | None = None
    effective_input: SimulationRequest | None = None
    # optimal-dispatch hook: set only when strategy C was computed
    optimal_dispatch: OptimalDispatchInfo | None = None
    # dso-years hook: DSO tariff sheet per simulation year (known vs assumed)
    dso_tariff_years: list[DsoTariffYear] | None = None
    # co2 hook (co2.py): year-1 CO2 effect; omitted when no intensity data is bundled
    co2: Co2Summary | None = None
    # price-scenarios hook: set when the low/middle/high scenarios were computed
    price_scenarios: PriceScenarios | None = None
    wear_cost: WearCostInfo | None = None  # wear-cost hook
    ancillary: AncillaryResult | None = None  # ancillary hook: set only with request.ancillary
    omit_advanced_when_none = omit_none_keys(
        "advanced_used", "effective_input", "optimal_dispatch", "dso_tariff_years", "co2",
        "price_scenarios", "wear_cost", "ancillary",
    )
