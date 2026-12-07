// Optional "Et døgn med batteriet" view. Mirrors engine/src/besscalc/day_samples.py.
// Kept out of types.ts on purpose (opt-in feature, minimal shared-file hooks).

import type { SimulationRequest, SimulationResult, TenantCatalog } from "../types";

export type DayKind = "sunny_summer" | "dark_winter" | "max_spread";

export interface StrategyDaySeries {
  charge_kwh: number[]; // into the battery per 15 min (AC side)
  discharge_kwh: number[]; // out of the battery per 15 min (AC side)
  soc_pct: number[]; // end of each quarter, % of the usable window
  grid_import_kwh: number[];
  grid_export_kwh: number[];
}

export interface SampleDay {
  kind: DayKind;
  label_da: string;
  label?: string; // in the requested language
  date: string; // ISO date, reference year
  price_dkk_kwh: number[]; // buy price incl. tariffs, taxes and VAT
  load_kwh: number[];
  pv_kwh: number[];
  strategies: Record<string, StrategyDaySeries>;
}

export interface DaySamples {
  step_minutes: number;
  note_da: string;
  note?: string; // in the requested language
  days: SampleDay[];
}

export function daySamplesOf(result: SimulationResult): DaySamples | null {
  const samples = (result as SimulationResult & { day_samples?: DaySamples | null }).day_samples;
  return samples && samples.days.length > 0 ? samples : null;
}

/** Adds the opt-in flag to a request when the tenant has enabled the day view. */
export function withDaySamples(
  request: SimulationRequest,
  catalog: TenantCatalog,
): SimulationRequest {
  return (catalog as TenantCatalog & { day_view?: boolean }).day_view
    ? ({ ...request, include_day_samples: true } as SimulationRequest)
    : request;
}
