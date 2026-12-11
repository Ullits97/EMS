// Mirrors the engine's pydantic models (engine/src/besscalc/models.py).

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
  ownership?: "existing" | "considering"; // omitted = considering
}

export interface SimulationRequest {
  battery: BatterySpec;
  pv: PVSpec | null;
  consumption: { annual_kwh: number; profile: string };
  site: { price_area: "DK1" | "DK2"; dso: string };
  // optimal_dispatch: strategy C ("Optimal styring (beta)"); omitted = only with PV.
  scenario: { tax_scenario: string; optimal_dispatch?: boolean };
  ancillary?: AncillarySpec; // ancillary hook: systemydelser via an aggregator (opt-in)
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
  // Optional: results from engines before cycle aging lack it.
  degradation?: DegradationSummary | null;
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
  reaches_end_of_life: boolean;
}

export interface OptimalDispatchInfo {
  computed_because: "pv" | "requested";
  realism_factor: number;
  wear_cost_dkk_kwh: number;
  decision_hour: number;
  exact_years: number[];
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
  // Optional: results computed by an engine before these fields existed
  // (e.g. older stored/cached results) lack them; see savings.ts fallbacks.
  cost_without_pv_dkk_avg?: number;
  start_year?: number;
  elafgift_dkk_kwh_by_year?: number[];
  // Present only when strategy C was computed (strategies.optimal is then set).
  optimal_dispatch?: OptimalDispatchInfo;
  ancillary?: AncillaryResult; // ancillary hook: present only when requested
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
}

export interface LeadContact {
  name?: string;
  phone?: string;
  email?: string;
}

// --- ancillary hook: engine/src/besscalc/ancillary.py ---
export interface AncillarySpec {
  market:
    | "fcr_dk1"
    | "fcr_d_up_dk2"
    | "fcr_d_down_dk2"
    | "fcr_n_dk2"
    | "afrr_dk1"
    | "afrr_dk2"
    | "mfrr_dk1"
    | "mfrr_dk2";
  reserved_kw?: number | null; // omitted = engine default
  aggregator_share?: number;
  fixed_fee_dkk_yr?: number;
  start_hour?: number;
  end_hour?: number;
  days?: "all" | "weekdays" | "weekends";
}

export interface AncillaryEffect {
  savings_without_dkk_year1: number;
  savings_with_dkk_year1: number;
  lost_value_dkk_year1: number;
  savings_without_dkk_avg: number;
  savings_with_dkk_avg: number;
  lost_value_dkk_avg: number;
  net_gain_dkk_year1: number;
  net_gain_dkk_avg: number;
  total_with_ancillary_dkk_avg: number;
  payback_years_with_ancillary: number | null;
  npv_dkk_with_ancillary: number;
  equivalent_full_cycles_avg_without?: number | null;
  equivalent_full_cycles_avg_with?: number | null;
  soh_end_of_life_pct_without?: number | null;
  soh_end_of_life_pct_with?: number | null;
}

export interface AncillaryResult {
  market: AncillarySpec["market"];
  label_da: string;
  direction: "symmetric" | "up" | "down";
  reserved_kw: number;
  reserved_kw_source: "requested" | "default" | "clamped";
  power_up_kw: number;
  power_down_kw: number;
  reservoir_up_kwh: number;
  reservoir_down_kwh: number;
  reserved_hours_per_year: number;
  min_bid_mw: number;
  aggregator_share: number;
  fixed_fee_dkk_yr: number;
  capacity_price_avg_dkk_mw_h: number;
  year1_price_scale: number;
  price_factor_by_year: number[];
  revenue_gross_dkk_year1: number;
  revenue_net_dkk_year1: number;
  revenue_net_dkk_avg: number;
  revenue_net_dkk_by_year: number[];
  activation_kwh_up_per_year: number;
  activation_kwh_down_per_year: number;
  activation_cost_dkk_year1: number;
  activation_cost_dkk_avg: number;
  ancillary_net_dkk_year1: number;
  ancillary_net_dkk_avg: number;
  strategies: Record<string, AncillaryEffect>;
}
// --- end ancillary hook ---
