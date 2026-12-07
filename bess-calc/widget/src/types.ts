// Mirrors the engine's pydantic models (engine/src/besscalc/models.py).

import type { GdprPublic } from "./gdprTypes"; // GDPR
import type { FinancingOffer, FinancingResult, FinancingSpec } from "./financingTypes"; // financing hook
import type { GridServicesRequest, GridServicesResult } from "./gridServices"; // grid-services hook
import type { CapacityTariffRequest, CapacityTariffResult } from "./capacityTariff"; // capacity-tariff hook
import type { FlexAlternativesResult } from "./flexAlternativesTypes"; // flex-alternatives hook

export interface BatterySpec {
  name: string;
  capacity_kwh: number;
  power_kw: number;
  roundtrip_efficiency: number;
  depth_of_discharge: number;
  calendar_degradation_pct_yr: number;
  cycle_life: number;
  lifetime_years: number;
  price_dkk_installed: number;
}

export interface PVSpec {
  kwp: number;
  orientation: "S" | "SE_SW" | "E_W";
  tilt_deg?: number;
  price_dkk_installed?: number | null;
}

export type EvCharging = "evening" | "night";

export interface ConsumptionSpec {
  annual_kwh: number;
  profile: string;
  ev_charging?: EvCharging; // engine default "evening"; only used for EV profiles
  ev_km_per_year?: number;
  consumption_series?: number[]; // meter-data hook: own meter data (kWh per slot)
}

export interface SimulationRequest {
  battery: BatterySpec;
  pv: PVSpec | null;
  consumption: ConsumptionSpec;
  site: { price_area: "DK1" | "DK2"; dso: string; dso_display_name?: string | null };
  scenario: { tax_scenario: string };
  financing?: FinancingSpec; // financing hook (optional)
  grid_services?: GridServicesRequest; // grid-services hook, omitted when off
  capacity_tariff?: CapacityTariffRequest; // capacity-tariff hook, omitted when off
  include_day_samples?: boolean; // day-view hook, omitted when off
  include_flex_alternatives?: boolean; // flex-alternatives hook, omitted when off
}

export interface SavingsBreakdown {
  savings_self_consumption_dkk: number;
  savings_arbitrage_dkk: number;
  savings_tariff_avoidance_dkk: number;
  savings_total_dkk: number;
  baseline_cost_dkk: number;
  cost_with_battery_dkk: number;
}

export interface StrategyEconomics {
  strategy: string;
  label_da: string;
  year1: SavingsBreakdown;
  year1_upper: SavingsBreakdown;
  lifetime: SavingsBreakdown;
  lifetime_upper: SavingsBreakdown;
  annual_savings_dkk_low: number;
  annual_savings_dkk_high: number;
  payback_years_low: number | null;
  payback_years_high: number | null;
  npv_dkk: number;
  npv_dkk_high: number;
  degradation?: DegradationSummary;
}

export interface DegradationSummary {
  soh_by_year_pct: number[];
  soh_end_of_life_pct: number;
  equivalent_full_cycles_year1: number;
  equivalent_full_cycles_avg: number;
  equivalent_full_cycles_total: number;
  cycle_life_used_pct: number;
  capacity_loss_calendar_pct: number;
  capacity_loss_cycle_pct: number;
  end_of_life_threshold_pct: number;
  end_of_life_year: number | null;
}

export type SensitivityDriver = "base" | "spot" | "tariffs" | "tax" | "discount_rate";

export interface SensitivityCase {
  key: string;
  driver: SensitivityDriver;
  label_da: string;
  label?: string; // in the requested language; older APIs omit it
  exact: boolean;
}

export interface TornadoBar {
  driver: SensitivityDriver;
  label_da: string;
  label?: string; // in the requested language; older APIs omit it
  low_case: string | null;
  high_case: string | null;
  npv_low_dkk: number;
  npv_high_dkk: number;
  swing_dkk: number;
}

export interface PriceUncertaintyInterval {
  annual_savings_dkk_low: number;
  annual_savings_dkk_high: number;
  payback_years_low: number | null;
  payback_years_high: number | null;
  npv_dkk_low: number;
  npv_dkk_high: number;
}

export interface SensitivityAnalysis {
  base_npv_dkk: number;
  cases: SensitivityCase[];
  tornado: TornadoBar[];
  price_uncertainty: PriceUncertaintyInterval;
  max_approximation_error_pct: number;
  assumptions: string[];
}

export interface PVEconomics {
  price_dkk_installed: number;
  cost_without_pv_dkk_year1: number;
  cost_with_pv_only_dkk_year1: number;
  savings_dkk_year1: number;
  savings_dkk_avg: number;
  payback_years: number | null;
  npv_dkk: number;
}

export interface PackageEconomics {
  price_dkk_installed: number;
  annual_savings_dkk_low: number;
  annual_savings_dkk_high: number;
  payback_years_low: number | null;
  payback_years_high: number | null;
  npv_dkk: number;
  npv_dkk_high: number;
}

export interface SimulationResult {
  strategies: Record<string, StrategyEconomics>;
  reference_year: number;
  assumptions: string[];
  disclaimer: string;
  engine_version: string;
  input_echo: SimulationRequest;
  cost_without_pv_dkk_year1: number;
  pv_economics: PVEconomics | null;
  package_economics: PackageEconomics | null;
  financing?: FinancingResult; // financing hook (only when requested)
  grid_services?: GridServicesResult; // grid-services hook, absent when off
  capacity_tariff?: CapacityTariffResult; // capacity-tariff hook, absent when off
  flex_alternatives?: FlexAlternativesResult; // flex-alternatives hook, absent when off
  optimal_dispatch?: OptimalDispatchReport; // optimal-dispatch hook, absent unless requested
  sensitivity?: SensitivityAnalysis | null;
  evening_peak_kw: number;
  sizing_hints: string[];
}

export interface Branding {
  name: string;
  logo_url: string;
  primary_color: string;
  secondary_color: string;
  contact_phone?: string | null;
  contact_email?: string | null;
  cta_text?: string | null;
  cta_url?: string | null;
}

export interface PVProduct {
  name: string;
  kwp: number;
  price_dkk_installed: number;
}

export interface TenantCatalog {
  tenant_id: string;
  branding: Branding;
  products: BatterySpec[];
  pv_products: PVProduct[];
  leads_enabled: boolean;
  default_language?: string; // "da" | "en"; older APIs omit it
  languages?: string[]; // >1 entry: widget shows a language toggle
  gdpr?: GdprPublic; // GDPR: only present when the tenant configures it
  financing?: FinancingOffer; // financing hook (only when the tenant offers it)
  grid_services_offered?: boolean; // grid-services hook, absent when off
  capacity_tariff_scenarios?: boolean; // capacity-tariff hook, absent when off
  capacity_tariff_design?: string; // capacity-tariff hook, absent when off
  meter_data_upload?: boolean; // meter-data hook, absent when off
  reference_year?: number; // meter-data hook, only with meter_data_upload
  day_view?: boolean; // day-view hook, absent when off
  flex_alternatives?: boolean; // flex-alternatives hook, absent when off
  optimal_dispatch?: boolean; // optimal-dispatch hook, absent when off
  size_comparison?: boolean; // size-comparison hook, absent when off
  quotes?: boolean; // quotes hook: "Send tilbud" in the advanced tab, absent when off
}

export interface LeadContact {
  name?: string;
  phone?: string;
  email?: string;
}

/** optimal-dispatch hook: strategy C diagnostics (engine OptimalDispatchReport). */
export interface OptimalDispatchReport {
  label_da: string;
  realism_factor: number;
  wear_cost_dkk_kwh: number;
  year1_savings_realistic_dkk: number;
  year1_savings_perfect_dkk: number;
  year1_savings_self_consumption_dkk: number;
  year1_savings_price_optimized_dkk: number;
  foresight_capture: number | null;
  cycles_year1: Record<string, number>;
  grid_charge_kwh_year1: number;
  exact_years: number[];
  runtime_ms: number;
}
