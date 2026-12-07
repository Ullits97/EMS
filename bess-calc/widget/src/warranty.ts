// Optional warranty check: mirrors besscalc.warranty (engine) / api/warranty.py.
// Present on SimulationResult only when the tenant sets `warranty_check: true`.

export interface WarrantyTerms {
  years: number;
  cycles: number | null;
  throughput_mwh: number | null;
  end_capacity_pct: number | null;
}

export interface StrategyWarranty {
  strategy: string;
  label_da: string;
  equivalent_full_cycles_per_year: number;
  throughput_mwh_per_year: number;
  cycles_warranty_period: number;
  throughput_mwh_warranty_period: number;
  limit_used_pct: number | null;
  years_until_limit: number | null;
  expires_by_throughput: boolean;
  warning_da: string | null;
}

export interface WarrantyCheck {
  product_name: string;
  terms: WarrantyTerms;
  usable_capacity_kwh: number;
  throughput_limit_mwh: number | null;
  limiting_factor: "cycles" | "throughput_mwh" | null;
  modeled_end_capacity_pct: number;
  strategies: Record<string, StrategyWarranty>;
  warnings_da: string[];
  method_note_da: string;
}
