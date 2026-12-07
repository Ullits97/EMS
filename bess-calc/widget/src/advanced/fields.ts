// Field catalogue for the "Avanceret" tab: one entry per engine override
// (engine/src/besscalc/advanced.py), with unit code, range and the wire path.
// Ranges mirror the engine's pydantic bounds. Labels, help texts, option
// labels, units and messages come from the i18n `adv` block (Danish default).

import { num } from "../format";
import { DICTS, type Dict } from "../i18n";
import type { BatterySpec, SimulationRequest } from "../types";
import type { AdvancedOverrides } from "./types";

type Adv = Dict["adv"];
const DA: Adv = DICTS.da.adv;

export type SectionId =
  | "battery"
  | "pv"
  | "ev"
  | "heat_pump"
  | "household"
  | "grid"
  | "economics";

export const SECTIONS: SectionId[] = [
  "battery",
  "pv",
  "ev",
  "heat_pump",
  "household",
  "grid",
  "economics",
];

export type FieldValue = string | boolean;
export type FormValues = Record<string, FieldValue>;

interface BaseField {
  id: string; // "<group>.<key>" or "grid.tariff.<band>"; label/help: adv.fields/adv.help
  section: SectionId;
}

export type UnitCode = keyof Adv["units"];

export interface NumberField extends BaseField {
  kind: "number";
  unit: UnitCode;
  min: number;
  max: number;
  step?: number;
  integer?: boolean;
  optional?: boolean; // blank = not set
  exclusiveMin?: boolean;
}

export interface SelectField extends BaseField {
  kind: "select";
  options: string[]; // values; labels: adv.options["<id>:<value>"] (hours: adv.hour)
}

export interface BoolField extends BaseField {
  kind: "bool";
}

export type FieldDef = NumberField | SelectField | BoolField;

const HOURS = Array.from({ length: 24 }, (_, h) => String(h));

export const fieldLabel = (t: Adv, f: FieldDef): string => t.fields[f.id] ?? f.id;
export const fieldHelp = (t: Adv, f: FieldDef): string | undefined => t.help[f.id];
export const unitText = (t: Adv, f: NumberField): string => t.units[f.unit];

export function optionLabel(t: Adv, f: SelectField, value: string): string {
  if (f.options === HOURS) return t.hour(value.padStart(2, "0"));
  return t.options[`${f.id}:${value}`] ?? DSO_NAMES[value] ?? value;
}

const DSO_NAMES: Record<string, string> = { n1: "N1", radius: "Radius", cerius: "Cerius" };

export const FIELDS: FieldDef[] = [
  { id: "battery.usable_capacity_kwh", section: "battery", kind: "number", unit: "kwh", min: 0.5, max: 200, step: 0.1 },
  { id: "battery.charge_power_kw", section: "battery", kind: "number", unit: "kw", min: 0.1, max: 50, step: 0.1 },
  { id: "battery.discharge_power_kw", section: "battery", kind: "number", unit: "kw", min: 0.1, max: 50, step: 0.1 },
  { id: "battery.roundtrip_efficiency_pct", section: "battery", kind: "number", unit: "pct", min: 50, max: 100, step: 0.5 },
  { id: "battery.min_soc_pct", section: "battery", kind: "number", unit: "pct", min: 0, max: 50, step: 1 },
  { id: "battery.max_soc_pct", section: "battery", kind: "number", unit: "pct", min: 50, max: 100, step: 1 },
  { id: "battery.cycle_life", section: "battery", kind: "number", unit: "cycles", min: 500, max: 20000, step: 100, integer: true },
  { id: "battery.calendar_degradation_pct_yr", section: "battery", kind: "number", unit: "pct_yr", min: 0, max: 10, step: 0.1 },
  { id: "battery.end_of_life_pct", section: "battery", kind: "number", unit: "pct", min: 40, max: 95, step: 1, optional: true },
  { id: "battery.price_dkk", section: "battery", kind: "number", unit: "dkk", min: 1, max: 2000000, step: 100 },
  { id: "battery.installation_cost_dkk", section: "battery", kind: "number", unit: "dkk", min: 0, max: 500000, step: 100, optional: true },
  { id: "battery.warranty_years", section: "battery", kind: "number", unit: "years", min: 0, max: 30, integer: true, optional: true },
  { id: "pv.enabled", section: "pv", kind: "bool" },
  { id: "pv.kwp", section: "pv", kind: "number", unit: "kwp", min: 0.5, max: 50, step: 0.1 },
  { id: "pv.azimuth_deg", section: "pv", kind: "number", unit: "deg", min: 0, max: 360, step: 1 },
  { id: "pv.tilt_deg", section: "pv", kind: "number", unit: "deg", min: 0, max: 90, step: 1 },
  { id: "pv.inverter_limit_kw", section: "pv", kind: "number", unit: "kw", min: 0.5, max: 50, step: 0.1, optional: true },
  { id: "pv.export_allowed", section: "pv", kind: "bool" },
  { id: "pv.price_dkk", section: "pv", kind: "number", unit: "dkk", min: 1, max: 2000000, step: 100, optional: true },
  { id: "ev.has_ev", section: "ev", kind: "bool" },
  { id: "ev.km_per_year", section: "ev", kind: "number", unit: "km_yr", min: 0, max: 100000, step: 500 },
  { id: "ev.kwh_per_km", section: "ev", kind: "number", unit: "kwh_km", min: 0.08, max: 0.4, step: 0.01 },
  { id: "ev.charger_kw", section: "ev", kind: "number", unit: "kw", min: 1.4, max: 22, step: 0.1 },
  { id: "ev.charge_start_hour", section: "ev", kind: "select", options: HOURS },
  { id: "ev.charge_end_hour", section: "ev", kind: "select", options: HOURS },
  { id: "heat_pump.annual_kwh", section: "heat_pump", kind: "number", unit: "kwh_yr", min: 0, max: 30000, step: 100 },
  { id: "household.annual_kwh", section: "household", kind: "number", unit: "kwh_yr", min: 500, max: 50000, step: 100 },
  { id: "household.profile", section: "household", kind: "select", options: ["base", "base_ev", "base_hp", "base_ev_hp"] },
  { id: "grid.price_area", section: "grid", kind: "select", options: ["DK1", "DK2"] },
  { id: "grid.dso", section: "grid", kind: "select", options: ["n1", "radius", "cerius"] },
  { id: "grid.tax_scenario", section: "grid", kind: "select", options: ["low_2026_27", "normalized_post_2027"] },
  { id: "grid.supplier_markup_dkk_kwh", section: "grid", kind: "number", unit: "dkk_kwh", min: 0, max: 2, step: 0.01 },
  { id: "grid.tariff.winter_low", section: "grid", kind: "number", unit: "dkk_kwh", min: 0, max: 5, step: 0.01, optional: true },
  { id: "grid.tariff.winter_high", section: "grid", kind: "number", unit: "dkk_kwh", min: 0, max: 5, step: 0.01, optional: true },
  { id: "grid.tariff.winter_peak", section: "grid", kind: "number", unit: "dkk_kwh", min: 0, max: 5, step: 0.01, optional: true },
  { id: "grid.tariff.summer_low", section: "grid", kind: "number", unit: "dkk_kwh", min: 0, max: 5, step: 0.01, optional: true },
  { id: "grid.tariff.summer_high", section: "grid", kind: "number", unit: "dkk_kwh", min: 0, max: 5, step: 0.01, optional: true },
  { id: "grid.tariff.summer_peak", section: "grid", kind: "number", unit: "dkk_kwh", min: 0, max: 5, step: 0.01, optional: true },
  { id: "economics.discount_rate_pct", section: "economics", kind: "number", unit: "pct", min: 0, max: 20, step: 0.1 },
  { id: "economics.lifetime_years", section: "economics", kind: "number", unit: "years", min: 1, max: 30, integer: true },
  { id: "economics.spot_escalation_pct_yr", section: "economics", kind: "number", unit: "pct_yr", min: -10, max: 15, step: 0.1 },
  { id: "economics.tariff_escalation_pct_yr", section: "economics", kind: "number", unit: "pct_yr", min: -10, max: 15, step: 0.1 },
  { id: "economics.realism_factor", section: "economics", kind: "number", unit: "none", min: 0.3, max: 1, step: 0.01 },
  { id: "economics.strategy", section: "economics", kind: "select", options: ["price_optimized", "self_consumption"] },
];

export const FIELD_BY_ID: Record<string, FieldDef> = Object.fromEntries(
  FIELDS.map((f) => [f.id, f]),
);

const round = (v: number, digits = 2): number => {
  const f = 10 ** digits;
  return Math.round(v * f) / f;
};

/** Defaults: engine behavior for the chosen catalog battery (no override). */
export function defaultValues(product: BatterySpec): FormValues {
  return {
    "battery.usable_capacity_kwh": String(round(product.capacity_kwh * product.depth_of_discharge)),
    "battery.charge_power_kw": String(product.power_kw),
    "battery.discharge_power_kw": String(product.power_kw),
    "battery.roundtrip_efficiency_pct": String(round(product.roundtrip_efficiency * 100, 1)),
    "battery.min_soc_pct": String(round((1 - product.depth_of_discharge) * 100, 1)),
    "battery.max_soc_pct": "100",
    "battery.cycle_life": String(product.cycle_life),
    "battery.calendar_degradation_pct_yr": String(product.calendar_degradation_pct_yr),
    "battery.end_of_life_pct": "",
    "battery.price_dkk": String(product.price_dkk_installed),
    "battery.installation_cost_dkk": "",
    "battery.warranty_years": "",
    "pv.enabled": false,
    "pv.kwp": "6",
    "pv.azimuth_deg": "180",
    "pv.tilt_deg": "35",
    "pv.inverter_limit_kw": "",
    "pv.export_allowed": true,
    "pv.price_dkk": "",
    "ev.has_ev": false,
    "ev.km_per_year": "15000",
    "ev.kwh_per_km": "0.18",
    "ev.charger_kw": "11",
    "ev.charge_start_hour": "23",
    "ev.charge_end_hour": "6",
    "heat_pump.annual_kwh": "0",
    "household.annual_kwh": "4500",
    "household.profile": "base",
    "grid.price_area": "DK1",
    "grid.dso": "n1",
    "grid.tax_scenario": "low_2026_27",
    "grid.supplier_markup_dkk_kwh": "0.04",
    "grid.tariff.winter_low": "",
    "grid.tariff.winter_high": "",
    "grid.tariff.winter_peak": "",
    "grid.tariff.summer_low": "",
    "grid.tariff.summer_high": "",
    "grid.tariff.summer_peak": "",
    "economics.discount_rate_pct": "4",
    "economics.lifetime_years": String(product.lifetime_years),
    "economics.spot_escalation_pct_yr": "0",
    "economics.tariff_escalation_pct_yr": "0",
    "economics.realism_factor": "0.9",
    "economics.strategy": "price_optimized",
  };
}

/** Parse a Danish or English decimal ("0,18" or "0.18"); NaN if invalid. */
export function parseNumber(text: string): number {
  const t = text.trim().replace(/\s/g, "");
  if (t === "") return NaN;
  // "15.000" is read as Danish thousands separators; "0,18" as a decimal comma.
  const normalized = /^-?[1-9]\d{0,2}(\.\d{3})+$/.test(t) ? t.replace(/\./g, "") : t.replace(",", ".");
  return /^-?\d*\.?\d+$/.test(normalized) ? Number(normalized) : NaN;
}

/** Number in the active widget language, up to 3 decimals. */
export const fmtNum = (v: number): string => num(v, 3);

const withUnit = (t: Adv, f: NumberField): string => (t.units[f.unit] ? ` ${t.units[f.unit]}` : "");

export function rangeHint(f: NumberField, t: Adv = DA): string {
  return `${fmtNum(f.min)}–${fmtNum(f.max)}${withUnit(t, f)}${f.optional ? t.optionalHint : ""}`;
}

/** Validation message for one field (active language), or null when valid. */
export function validateField(f: FieldDef, value: FieldValue, t: Adv = DA): string | null {
  if (f.kind !== "number") return null;
  const text = String(value);
  if (text.trim() === "") return f.optional ? null : t.required;
  const v = parseNumber(text);
  if (Number.isNaN(v)) return t.notNumber;
  if (f.integer && !Number.isInteger(v)) return t.notInteger;
  if (v < f.min || v > f.max) return t.between(fmtNum(f.min), fmtNum(f.max), withUnit(t, f));
  return null;
}

export function validateAll(values: FormValues, t: Adv = DA): Record<string, string> {
  const errors: Record<string, string> = {};
  for (const f of FIELDS) {
    const msg = validateField(f, values[f.id], t);
    if (msg) errors[f.id] = msg;
  }
  const lo = parseNumber(String(values["battery.min_soc_pct"]));
  const hi = parseNumber(String(values["battery.max_soc_pct"]));
  if (!errors["battery.max_soc_pct"] && !errors["battery.min_soc_pct"] && hi - lo < 10) {
    errors["battery.max_soc_pct"] = t.socGap;
  }
  if (values["ev.has_ev"] && values["ev.charge_start_hour"] === values["ev.charge_end_hour"]) {
    errors["ev.charge_end_hour"] = t.evWindowSame;
  }
  return errors;
}

function sameValue(f: FieldDef, a: FieldValue, b: FieldValue): boolean {
  if (f.kind === "number") {
    const x = parseNumber(String(a));
    const y = parseNumber(String(b));
    if (Number.isNaN(x) && Number.isNaN(y)) return true;
    return x === y;
  }
  return a === b;
}

export function isChanged(id: string, values: FormValues, defaults: FormValues): boolean {
  return !sameValue(FIELD_BY_ID[id], values[id], defaults[id]);
}

/** True when EV/HP are modelled as separate load components. */
export function composedLoad(values: FormValues): boolean {
  const hp = parseNumber(String(values["heat_pump.annual_kwh"]));
  return values["ev.has_ev"] === true || (Number.isFinite(hp) && hp > 0);
}

export interface PriceOverrides {
  batteryPriceDkk: number;
  pvPriceDkk: number | null;
}

/**
 * Overrides block: only fields that differ from the defaults are sent, so the
 * engine's assumption list names exactly what the installer changed. A quote
 * price (when used) replaces the battery/PV price fields.
 */
export function buildOverrides(
  values: FormValues,
  defaults: FormValues,
  prices: PriceOverrides | null,
): AdvancedOverrides {
  const out: Record<string, Record<string, unknown>> = {};
  const set = (group: string, key: string, v: unknown) => {
    (out[group] ??= {})[key] = v;
  };
  const evOn = values["ev.has_ev"] === true;
  const composed = composedLoad(values);
  for (const f of FIELDS) {
    if (prices && (f.id === "battery.price_dkk" || f.id === "battery.installation_cost_dkk" || f.id === "pv.price_dkk")) {
      continue;
    }
    if (f.section === "ev" && f.id !== "ev.has_ev" && !evOn) continue;
    if (f.section === "pv" && f.id !== "pv.enabled" && values["pv.enabled"] !== true) continue;
    if (f.id === "household.profile" && composed) continue;
    if (!isChanged(f.id, values, defaults)) continue;
    const raw = values[f.id];
    if (f.kind === "number" && String(raw).trim() === "") continue;
    const value =
      f.kind === "number"
        ? parseNumber(String(raw))
        : f.kind === "select" && f.id.startsWith("ev.charge_")
          ? Number(raw)
          : raw;
    const parts = f.id.split(".");
    if (parts[0] === "grid" && parts[1] === "tariff") {
      const grid = (out.grid ??= {});
      ((grid.tariff_rates_dkk_kwh as Record<string, number>) ??= {})[parts[2]] = value as number;
      continue;
    }
    if (f.id === "heat_pump.annual_kwh") {
      out.heat_pump = { annual_kwh: value };
      continue;
    }
    set(parts[0], parts[1], value);
  }
  if (evOn) {
    out.ev = { ...(out.ev ?? {}), has_ev: true };
  } else {
    delete out.ev;
  }
  if (prices) {
    set("battery", "price_dkk", prices.batteryPriceDkk);
    if (values["pv.enabled"] === true && prices.pvPriceDkk && prices.pvPriceDkk > 0) {
      set("pv", "price_dkk", prices.pvPriceDkk);
    }
  }
  return out as AdvancedOverrides;
}

/** Base (consumer-shaped) request the overrides apply on top of. */
export function buildBaseRequest(product: BatterySpec): SimulationRequest {
  return {
    battery: product,
    pv: null,
    consumption: { annual_kwh: 4500, profile: "base" },
    site: { price_area: "DK1", dso: "n1" },
    scenario: { tax_scenario: "low_2026_27" },
  };
}

export function displayValue(f: FieldDef, value: FieldValue, t: Adv = DA): string {
  if (f.kind === "bool") return value ? t.yes : t.no;
  if (f.kind === "select") return optionLabel(t, f, String(value));
  const text = String(value).trim();
  if (text === "") return t.notSet;
  const v = parseNumber(text);
  return Number.isNaN(v) ? text : `${fmtNum(v)}${withUnit(t, f)}`;
}
