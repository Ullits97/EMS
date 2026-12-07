// Optional capacity-tariff ("effektbetaling") scenario. Shown only when the
// tenant catalog has capacity_tariff_scenarios: true. Mirrors
// engine/src/besscalc/capacity_tariff_models.py.
import type { SimulationRequest, TenantCatalog } from "./types";

export interface CapacityTariffRequest {
  design_id: string;
  enabled: boolean;
}

export interface CapacityTariffStrategyResult {
  charge_without_battery_dkk: number;
  charge_with_battery_dkk: number;
  charge_with_peak_shaving_dkk: number;
  peak_shaving_savings_dkk: number;
  capacity_savings_dkk: number;
  lost_arbitrage_dkk: number;
  net_extra_savings_dkk: number;
  thresholds_kw: (number | null)[];
  peak_kw_without_battery: (number | null)[];
  peak_kw_with_peak_shaving: (number | null)[];
}

export interface CapacityTariffResult {
  design_id: string;
  name_da: string;
  name?: string; // design name in the requested language
  hypothetical: boolean;
  rate_dkk_per_kw: number;
  measure: string;
  strategies: Record<string, CapacityTariffStrategyResult>;
  extra_savings_dkk_low: number;
  extra_savings_dkk_high: number;
  assumptions: string[];
}

export function capacityTariffAvailable(catalog: TenantCatalog | null): boolean {
  return Boolean(catalog?.capacity_tariff_scenarios && catalog.capacity_tariff_design);
}

/** Adds the capacity_tariff block when the user ticked the checkbox. */
export function withCapacityTariff(
  request: SimulationRequest,
  catalog: TenantCatalog,
  wanted: boolean | undefined,
): SimulationRequest {
  if (!wanted || !capacityTariffAvailable(catalog)) return request;
  return {
    ...request,
    capacity_tariff: { design_id: catalog.capacity_tariff_design!, enabled: true },
  };
}
