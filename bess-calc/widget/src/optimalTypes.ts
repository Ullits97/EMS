// Opt-in strategy C ("Optimeret styring (avanceret)"), mirrors
// engine/src/besscalc/optimal_economics.py::OptimalDispatchReport.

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

// Strategies requested when the tenant enables optimal dispatch.
export const OPTIMAL_STRATEGIES = ["self_consumption", "price_optimized", "optimal"];
