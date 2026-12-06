// Optional "Netydelser via aggregator" scenario. Mirrors
// engine/src/besscalc/grid_services_models.py. Only used when the tenant
// catalog has grid_services_offered: true and the user ticks the checkbox.

export type GridServiceProduct = "fcr_d_up" | "fcr_d_down" | "fcr_n" | "mfrr";

export interface GridServicesRequest {
  enabled: boolean;
  product?: GridServiceProduct;
  share?: number;
  aggregator_share?: number;
}

export interface GridServicesStrategyEffect {
  lost_savings_year1_dkk_low: number;
  lost_savings_year1_dkk_high: number;
  lost_savings_avg_dkk_low: number;
  lost_savings_avg_dkk_high: number;
  net_year1_dkk_low: number;
  net_year1_dkk_high: number;
  net_avg_dkk_low: number;
  net_avg_dkk_high: number;
}

export interface GridServicesResult {
  label_da: string;
  product: GridServiceProduct;
  product_label_da: string;
  reserved_power_kw: number;
  household_power_kw: number;
  soc_band_low: number;
  soc_band_high: number;
  reserved_energy_kwh: number;
  household_usable_kwh: number;
  contracted_hours_per_year: number;
  availability: number;
  owner_share: number;
  capacity_price_dkk_per_mw_h_low: number;
  capacity_price_dkk_per_mw_h_high: number;
  annual_price_decline_low_case: number;
  annual_price_decline_high_case: number;
  revenue_year1_dkk_low: number;
  revenue_year1_dkk_high: number;
  revenue_avg_dkk_low: number;
  revenue_avg_dkk_high: number;
  wear_cost_dkk_per_year: number;
  strategies: Record<string, GridServicesStrategyEffect>;
  assumptions: string[];
  verified: boolean;
}

/** Request block sent when the user opts in (engine/config defaults for the rest). */
export function gridServicesRequest(optIn: boolean | undefined): GridServicesRequest | undefined {
  return optIn ? { enabled: true } : undefined;
}

/** Signed DKK range, e.g. "-600 – +1.500 kr./år"; always a range, never a point. */
export function signedRangePerYear(low: number, high: number): string {
  const fmt = (v: number): string => {
    const r = Math.round(v / 10) * 10;
    const s = Math.abs(r).toLocaleString("da-DK");
    return r > 0 ? `+${s}` : r < 0 ? `−${s}` : "0";
  };
  return `${fmt(low)} til ${fmt(high)} kr./år`;
}
