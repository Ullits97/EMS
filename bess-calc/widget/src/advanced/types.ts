// Advanced-mode types; mirror engine/src/besscalc/advanced.py. Kept separate
// from ../types.ts so the consumer types stay untouched.

import type { SimulationRequest, SimulationResult } from "../types";

export type AdvancedOverrides = Partial<{
  battery: Record<string, number>;
  pv: Record<string, number | boolean>;
  ev: Record<string, number | boolean>;
  heat_pump: { annual_kwh: number };
  household: Record<string, number | string>;
  grid: Record<string, unknown>;
  economics: Record<string, number | string>;
}>;

export interface AdvancedSimulationRequest extends SimulationRequest {
  advanced?: AdvancedOverrides;
}

export interface AdvancedParam {
  key: string;
  label_da: string;
  label?: string; // in the requested language
  value: number | string | boolean;
  unit: string; // in the requested language
}

export interface AdvancedSimulationResult extends SimulationResult {
  advanced_used?: AdvancedParam[];
  effective_input?: AdvancedSimulationRequest;
}

export interface InstallerStatus {
  enabled: boolean;
  available: boolean;
  message: string | null;
}
