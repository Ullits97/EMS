// Optional CO2 estimate (mirrors engine/src/besscalc/co2.py). Present on a
// simulate response only when the tenant has `co2` enabled.

export interface Co2StrategyEstimate {
  strategy: string;
  label_da: string;
  operational_kg_per_year: number;
  operational_kg_per_year_upper: number;
  import_only_kg_per_year: number;
  charge_kwh: number;
  discharge_kwh: number;
  losses_kwh: number;
  avg_intensity_charge_g_per_kwh: number | null;
  avg_intensity_discharge_g_per_kwh: number | null;
  net_kg_per_year_incl_embodied: number;
}

export interface Co2Estimate {
  price_area: string;
  reference_year: number | null;
  source: string;
  synthetic: boolean;
  accounting_basis: string;
  annual_mean_intensity_g_per_kwh: number;
  baseline_import_kg_per_year: number;
  embodied_kg_per_kwh: number;
  embodied_kg_total: number;
  embodied_kg_per_year: number;
  embodied_source_da: string;
  lifetime_years: number;
  strategies: Record<string, Co2StrategyEstimate>;
  notes_da: string[];
}

/** Signed kg/year, e.g. "+40 kg/år" or "−76 kg/år"; ~0 shows as "0 kg/år". */
export function kgPerYear(v: number): string {
  const r = Math.round(v);
  if (r === 0) return "0 kg/år";
  const sign = r > 0 ? "+" : "−";
  return `${sign}${Math.abs(r).toLocaleString("da-DK")} kg/år`;
}

export function co2Verdict(v: number): string {
  const r = Math.round(v);
  if (r === 0) return "ingen effekt";
  return r < 0 ? "sparet" : "øget udledning";
}

export function gPerKwh(v: number | null): string {
  return v == null ? "–" : `${Math.round(v).toLocaleString("da-DK")} g/kWh`;
}
