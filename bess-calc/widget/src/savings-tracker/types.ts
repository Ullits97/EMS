// Mirrors engine/src/besscalc/savings_tracker.py (opt-in savings tracker).

import type { SimulationRequest } from "../types";

export type TrackerStrategy = "self_consumption" | "price_optimized";

export interface SavingsTrackerRequest {
  request: SimulationRequest;
  csv: string;
  strategy: TrackerStrategy;
}

export interface MonthComparison {
  month: string;
  label_da: string;
  hours: number;
  coverage_pct: number;
  predicted_savings_dkk: number;
  actual_savings_dkk: number;
  deviation_dkk: number;
  deviation_pct: number | null;
  predicted_reference_prices_dkk: number | null;
  actual_import_kwh: number;
  actual_export_kwh: number;
  predicted_import_kwh: number;
  predicted_export_kwh: number;
  actual_discharge_kwh: number | null;
  predicted_discharge_kwh: number;
  actual_net_consumption_kwh: number;
  predicted_net_consumption_kwh: number;
  price_spread_dkk_kwh: number;
  reference_price_spread_dkk_kwh: number;
}

export interface TrackerCause {
  code: string;
  severity: "high" | "medium" | "info";
  title_da: string;
  detail_da: string;
  impact_dkk: number | null;
}

export interface TrackerTotals {
  predicted_savings_dkk: number;
  actual_savings_dkk: number;
  deviation_dkk: number;
  deviation_pct: number | null;
  predicted_reference_prices_dkk: number | null;
  actual_discharge_kwh: number | null;
  predicted_discharge_kwh: number;
  actual_net_consumption_kwh: number;
  predicted_net_consumption_kwh: number;
  actual_cycles: number | null;
  predicted_cycles: number;
}

export interface SavingsTrackerResult {
  period_start: string;
  period_end: string;
  hours: number;
  strategy: TrackerStrategy;
  has_soc: boolean;
  has_spot: boolean;
  baseline_method: "soc" | "model";
  months: MonthComparison[];
  totals: TrackerTotals;
  causes: TrackerCause[];
  notes: string[];
  disclaimer: string;
}
