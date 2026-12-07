// Opt-in strategy C ("Optimeret styring (avanceret)"). Kept in its own module
// (types via module augmentation, own fetch helper) so the shared files only
// need tiny hooks. Mirrors engine/src/besscalc/optimal_economics.py.
import type { SimulationRequest, SimulationResult } from "./types";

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

declare module "./types" {
  interface SimulationResult {
    optimal_dispatch?: OptimalDispatchReport; // present only when requested
  }
  interface TenantCatalog {
    optimal_dispatch?: boolean; // present only when the tenant enables it
  }
}

/** Same as ApiClient.simulate, plus strategy C (tenant must enable it). */
export async function simulateWithOptimal(
  apiBase: string,
  tenantId: string,
  request: SimulationRequest,
): Promise<SimulationResult> {
  const resp = await fetch(`${apiBase}/api/v1/simulate`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      tenant_id: tenantId,
      request,
      strategies: ["self_consumption", "price_optimized", "optimal"],
    }),
  });
  if (!resp.ok) throw new Error(`Beregningen fejlede (${resp.status})`);
  return resp.json();
}
