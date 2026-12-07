// Mirrors engine/src/besscalc/flex_models.py (optional "Alternativer til et batteri").

export interface FlexOption {
  key:
    | "ev_smart_charging"
    | "heat_pump_smart_control"
    | "flex_total"
    | "battery_alone"
    | "battery_after_flex";
  label_da: string;
  label?: string; // in the requested language
  applicable: boolean;
  note_da: string;
  note?: string; // in the requested language
  cost_dkk: number;
  annual_savings_dkk_low: number;
  annual_savings_dkk_high: number;
  payback_years_low: number | null;
  payback_years_high: number | null;
  shifted_kwh_per_year?: number | null;
}

export interface FlexAlternativesResult {
  applicable: boolean;
  ev_smart_charging: FlexOption;
  heat_pump_smart_control: FlexOption;
  flex_total?: FlexOption | null;
  battery_alone: FlexOption;
  battery_after_flex?: FlexOption | null;
  battery_value_retained_pct?: number | null;
  flex_share_of_value_pct?: number | null;
  flex_captures_most_value: boolean;
  summary_da: string;
  summary?: string; // in the requested language
  assumptions: string[];
}
