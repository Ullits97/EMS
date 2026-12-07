// Opt-in Danish tax/tariff policy scenarios. Mirrors
// engine/src/besscalc/tax_scenarios.py; endpoint in api/tax_scenarios.py.
import type { SimulationRequest } from "./types";

export interface TaxScenarioStrategy {
  annual_savings_dkk_low: number;
  annual_savings_dkk_high: number;
  payback_years_low: number | null;
  payback_years_high: number | null;
  npv_dkk: number;
  npv_dkk_high: number;
}

export interface TaxScenarioYear {
  year: number;
  elafgift_dkk_kwh: number;
  energinet_dkk_kwh: number;
  dso_tariff_factor: number;
  elafgift_verified: boolean;
  energinet_verified: boolean;
  verified: boolean;
  savings_dkk: number;
}

export interface TaxScenario {
  id: string;
  label_da: string;
  description_da: string;
  hypothetical: boolean;
  strategies: Record<string, TaxScenarioStrategy>;
  years: TaxScenarioYear[];
  source_ids: string[];
}

export interface TaxScenarioSource {
  id: string;
  title: string;
  url: string;
  date: string | null;
}

export interface TaxScenariosResult {
  version_date: string;
  price_level: number;
  lifetime_years: number;
  battery_price_dkk: number;
  scenarios: TaxScenario[];
  sources: TaxScenarioSource[];
  note_da: string;
}

/** Resolves to null when the tenant has not enabled the feature (204). */
export async function fetchTaxScenarios(
  apiBase: string,
  tenantId: string,
  request: SimulationRequest,
): Promise<TaxScenariosResult | null> {
  const resp = await fetch(`${apiBase}/api/v1/tax-scenarios`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ tenant_id: tenantId, request }),
  });
  if (resp.status === 204) return null;
  if (!resp.ok) throw new Error(`Afgiftsscenarier kunne ikke beregnes (${resp.status})`);
  return resp.json();
}
