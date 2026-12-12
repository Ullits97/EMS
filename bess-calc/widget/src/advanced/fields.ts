// Field catalogue for the "Avanceret" tab: one entry per engine override
// (engine/src/besscalc/advanced.py), with Danish label, unit, range and the
// wire path. Ranges mirror the engine's pydantic bounds.

import { mapPostcode } from "../postcode";
import type { BatterySpec, PVSpec, SimulationRequest } from "../types";
import type { AdvancedOverrides } from "./types";
import { // electricity-contract hook
  CONTRACT_DEFAULTS,
  CONTRACT_FIELDS,
  contractFormErrors,
  contractSiteFromForm,
  isContractField,
} from "./contractFields";

export type SectionId =
  | "battery"
  | "pv"
  | "ev"
  | "heat_pump"
  | "household"
  | "grid"
  | "contract" // electricity-contract hook (contractFields.ts)
  | "economics";

export const SECTIONS: { id: SectionId; title: string }[] = [
  { id: "battery", title: "Batteri" },
  { id: "pv", title: "Solceller" },
  { id: "ev", title: "Elbil" },
  { id: "heat_pump", title: "Varmepumpe" },
  { id: "household", title: "Husstand" },
  { id: "grid", title: "Net og afgifter" },
  { id: "contract", title: "Elaftale" }, // electricity-contract hook
  { id: "economics", title: "Økonomi" },
];

export type FieldValue = string | boolean;
export type FormValues = Record<string, FieldValue>;

interface BaseField {
  id: string; // "<group>.<key>" or "grid.tariff.<band>"
  section: SectionId;
  label: string;
  help?: string;
}

export interface NumberField extends BaseField {
  kind: "number";
  unit: string;
  min: number;
  max: number;
  step?: number;
  integer?: boolean;
  optional?: boolean; // blank = not set
  exclusiveMin?: boolean;
}

export interface SelectField extends BaseField {
  kind: "select";
  options: { value: string; label: string }[];
}

export interface BoolField extends BaseField {
  kind: "bool";
}

/** Free text (digits only in practice), e.g. the postcode. */
export interface TextField extends BaseField {
  kind: "text";
  maxLength?: number;
}

export type FieldDef = NumberField | SelectField | BoolField | TextField;

/** Pseudo-fields that are part of the form but never sent as engine overrides. */
export const POSTCODE_ID = "site.postcode";
export const PV_OWNERSHIP_ID = "pv.ownership";

const HOURS = Array.from({ length: 24 }, (_, h) => ({
  value: String(h),
  label: `kl. ${String(h).padStart(2, "0")}`,
}));

export const FIELDS: FieldDef[] = [
  // Batteri
  { id: "battery.usable_capacity_kwh", section: "battery", kind: "number", label: "Brugbar kapacitet", unit: "kWh", min: 0.5, max: 200, step: 0.1 },
  { id: "battery.charge_power_kw", section: "battery", kind: "number", label: "Ladeeffekt", unit: "kW", min: 0.1, max: 50, step: 0.1 },
  { id: "battery.discharge_power_kw", section: "battery", kind: "number", label: "Afladeeffekt", unit: "kW", min: 0.1, max: 50, step: 0.1 },
  { id: "battery.roundtrip_efficiency_pct", section: "battery", kind: "number", label: "Virkningsgrad (round-trip)", unit: "%", min: 50, max: 100, step: 0.5 },
  { id: "battery.min_soc_pct", section: "battery", kind: "number", label: "Min. ladetilstand", unit: "%", min: 0, max: 50, step: 1 },
  { id: "battery.max_soc_pct", section: "battery", kind: "number", label: "Maks. ladetilstand", unit: "%", min: 50, max: 100, step: 1 },
  { id: "battery.cycle_life", section: "battery", kind: "number", label: "Cykluslevetid", unit: "cykler", min: 500, max: 20000, step: 100, integer: true, help: "Fulde cyklusser til 80 % restkapacitet; styrer cyklusaldringen i hver styring." },
  { id: "battery.calendar_degradation_pct_yr", section: "battery", kind: "number", label: "Kalenderdegradering", unit: "%/år", min: 0, max: 10, step: 0.1 },
  { id: "battery.end_of_life_pct", section: "battery", kind: "number", label: "Levetidsgrænse (restkapacitet)", unit: "%", min: 40, max: 95, step: 1, optional: true, help: "Under denne restkapacitet giver batteriet ingen besparelse." },
  { id: "battery.cycle_life_eol_pct", section: "battery", kind: "number", label: "Cykluslevetid gælder til", unit: "% restkapacitet", min: 50, max: 90, step: 1, optional: true, help: "Hvis databladet eller garantien angiver cyklusser til fx 70 % restkapacitet. Tom = 80 %." },
  { id: "battery.wear_cost_dkk_kwh", section: "battery", kind: "number", label: "Slidomkostning i styringen", unit: "kr./kWh", min: 0, max: 5, step: 0.01, optional: true, help: "Tom = beregnes for batteriet ud fra værdien af den kapacitet, sliddet koster. Bruges kun til at afgøre, hvornår det kan betale sig at lade fra nettet – trækkes ikke fra besparelsen." },
  { id: "battery.price_dkk", section: "battery", kind: "number", label: "Batteripris (installeret, inkl. moms)", unit: "kr.", min: 1, max: 2000000, step: 100 },
  { id: "battery.installation_cost_dkk", section: "battery", kind: "number", label: "Ekstra installationsomkostning", unit: "kr.", min: 0, max: 500000, step: 100, optional: true },
  { id: "battery.warranty_years", section: "battery", kind: "number", label: "Garanti", unit: "år", min: 0, max: 30, integer: true, optional: true },
  // Solceller
  { id: "pv.enabled", section: "pv", kind: "bool", label: "Solceller med i beregningen" },
  { id: PV_OWNERSHIP_ID, section: "pv", kind: "select", label: "Har kunden solceller?", options: [{ value: "existing", label: "Ja, jeg har solceller" }, { value: "considering", label: "Jeg overvejer solceller" }], help: "Eksisterende solceller er allerede betalt: kun batteriets pris regnes som investering." },
  { id: "pv.kwp", section: "pv", kind: "number", label: "Anlægsstørrelse", unit: "kWp", min: 0.5, max: 50, step: 0.1 },
  { id: "pv.azimuth_deg", section: "pv", kind: "number", label: "Orientering (azimut)", unit: "°", min: 0, max: 360, step: 1, help: "Kompasretning: 90 = øst, 180 = syd, 270 = vest. Afrundes til nærmeste profil (syd, sydøst/sydvest, øst/vest)." },
  { id: "pv.tilt_deg", section: "pv", kind: "number", label: "Hældning", unit: "°", min: 0, max: 90, step: 1, help: "Skalerer årsudbyttet tilnærmet i forhold til 35°." },
  { id: "pv.inverter_limit_kw", section: "pv", kind: "number", label: "Inverterbegrænsning", unit: "kW", min: 0.5, max: 50, step: 0.1, optional: true },
  { id: "pv.export_allowed", section: "pv", kind: "bool", label: "Eksport til nettet tilladt" },
  { id: "pv.price_dkk", section: "pv", kind: "number", label: "Solcellepris (installeret, inkl. moms)", unit: "kr.", min: 1, max: 2000000, step: 100, optional: true },
  // Elbil
  { id: "ev.has_ev", section: "ev", kind: "bool", label: "Husstanden har elbil" },
  { id: "ev.km_per_year", section: "ev", kind: "number", label: "Kørsel", unit: "km/år", min: 0, max: 100000, step: 500 },
  { id: "ev.kwh_per_km", section: "ev", kind: "number", label: "Forbrug", unit: "kWh/km", min: 0.08, max: 0.4, step: 0.01 },
  { id: "ev.charger_kw", section: "ev", kind: "number", label: "Ladeboks", unit: "kW", min: 1.4, max: 22, step: 0.1 },
  { id: "ev.charge_start_hour", section: "ev", kind: "select", label: "Ladevindue start", options: HOURS },
  { id: "ev.charge_end_hour", section: "ev", kind: "select", label: "Ladevindue slut", options: HOURS },
  // Varmepumpe
  { id: "heat_pump.annual_kwh", section: "heat_pump", kind: "number", label: "Varmepumpens årsforbrug", unit: "kWh/år", min: 0, max: 30000, step: 100, help: "0 = ingen varmepumpe." },
  // Husstand
  { id: "household.annual_kwh", section: "household", kind: "number", label: "Årsforbrug (uden elbil og varmepumpe)", unit: "kWh/år", min: 500, max: 50000, step: 100 },
  {
    id: "household.profile", section: "household", kind: "select", label: "Forbrugsprofil",
    options: [
      { value: "base", label: "Standard husstand" },
      { value: "base_ev", label: "Standard + elbil (indbygget)" },
      { value: "base_hp", label: "Standard + varmepumpe (indbygget)" },
      { value: "base_ev_hp", label: "Standard + elbil + varmepumpe (indbygget)" },
    ],
    help: "Når elbil eller varmepumpe angives ovenfor, bruges standardprofilen, og de lægges til separat.",
  },
  // Net og afgifter
  { id: POSTCODE_ID, section: "grid", kind: "text", label: "Postnummer", maxLength: 4, help: "Sætter elområde og netselskab nedenfor." },
  { id: "grid.price_area", section: "grid", kind: "select", label: "Elområde", options: [{ value: "DK1", label: "DK1 (Jylland/Fyn)" }, { value: "DK2", label: "DK2 (Sjælland/øerne)" }] },
  { id: "grid.dso", section: "grid", kind: "select", label: "Netselskab", options: [{ value: "n1", label: "N1" }, { value: "radius", label: "Radius" }, { value: "cerius", label: "Cerius" }] },
  { id: "grid.tax_scenario", section: "grid", kind: "select", label: "Afgiftsscenarie", options: [{ value: "low_2026_27", label: "Lav elafgift 2026-27, derefter normal" }, { value: "normalized_post_2027", label: "Normal elafgift alle år" }] },
  { id: "grid.tariff.winter_low", section: "grid", kind: "number", label: "Nettarif vinter lav", unit: "kr./kWh", min: 0, max: 5, step: 0.01, optional: true },
  { id: "grid.tariff.winter_high", section: "grid", kind: "number", label: "Nettarif vinter høj", unit: "kr./kWh", min: 0, max: 5, step: 0.01, optional: true },
  { id: "grid.tariff.winter_peak", section: "grid", kind: "number", label: "Nettarif vinter spids", unit: "kr./kWh", min: 0, max: 5, step: 0.01, optional: true },
  { id: "grid.tariff.summer_low", section: "grid", kind: "number", label: "Nettarif sommer lav", unit: "kr./kWh", min: 0, max: 5, step: 0.01, optional: true },
  { id: "grid.tariff.summer_high", section: "grid", kind: "number", label: "Nettarif sommer høj", unit: "kr./kWh", min: 0, max: 5, step: 0.01, optional: true },
  { id: "grid.tariff.summer_peak", section: "grid", kind: "number", label: "Nettarif sommer spids", unit: "kr./kWh", min: 0, max: 5, step: 0.01, optional: true },
  // Økonomi
  { id: "economics.discount_rate_pct", section: "economics", kind: "number", label: "Diskonteringsrente", unit: "%", min: 0, max: 20, step: 0.1 },
  { id: "economics.lifetime_years", section: "economics", kind: "number", label: "Levetid / beregningsperiode", unit: "år", min: 1, max: 30, integer: true },
  { id: "economics.spot_escalation_pct_yr", section: "economics", kind: "number", label: "Spotprisudvikling", unit: "%/år", min: -10, max: 15, step: 0.1 },
  { id: "economics.tariff_escalation_pct_yr", section: "economics", kind: "number", label: "Tarifudvikling", unit: "%/år", min: -10, max: 15, step: 0.1 },
  { id: "economics.realism_factor", section: "economics", kind: "number", label: "Realismefaktor", unit: "", min: 0.3, max: 1, step: 0.01, help: "Andel af den prisoptimerede gevinst, der regnes som realistisk." },
  { id: "economics.strategy", section: "economics", kind: "select", label: "Styring i overblikket", options: [{ value: "price_optimized", label: "Prisoptimeret styring" }, { value: "self_consumption", label: "Standardstyring (egetforbrug)" }, { value: "optimal", label: "Optimal styring (beta)" }], help: "Optimal styring (beta) beregnes altid, når den vælges her (ellers kun med solceller)." },
  ...CONTRACT_FIELDS, // electricity-contract hook: Elaftale (sent in `site`, not as overrides)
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
    "battery.cycle_life_eol_pct": "",
    "battery.wear_cost_dkk_kwh": "",
    "battery.price_dkk": String(product.price_dkk_installed),
    "battery.installation_cost_dkk": "",
    "battery.warranty_years": "",
    "pv.enabled": false,
    "pv.ownership": "considering",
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
    "site.postcode": "",
    "grid.price_area": "DK1",
    "grid.dso": "n1",
    "grid.tax_scenario": "low_2026_27",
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
    ...CONTRACT_DEFAULTS, // electricity-contract hook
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

export const fmtNum = (v: number): string =>
  v.toLocaleString("da-DK", { maximumFractionDigits: 3 });

export function rangeHint(f: NumberField): string {
  const unit = f.unit ? ` ${f.unit}` : "";
  return `${fmtNum(f.min)}–${fmtNum(f.max)}${unit}${f.optional ? " · kan stå tom" : ""}`;
}

/** Danish validation message for one field, or null when valid. */
export function validateField(f: FieldDef, value: FieldValue): string | null {
  if (f.id === POSTCODE_ID) return validatePostcode(String(value));
  if (f.kind !== "number") return null;
  const text = String(value);
  if (text.trim() === "") return f.optional ? null : "Skal udfyldes.";
  const v = parseNumber(text);
  if (Number.isNaN(v)) return "Skal være et tal.";
  if (f.integer && !Number.isInteger(v)) return "Skal være et helt tal.";
  if (v < f.min || v > f.max) {
    return `Skal være mellem ${fmtNum(f.min)} og ${fmtNum(f.max)}${f.unit ? " " + f.unit : ""}.`;
  }
  return null;
}

/** Same rule as the Overblik form: a four-digit postcode must be a known one. Blank is allowed. */
export function validatePostcode(text: string): string | null {
  const t = text.trim();
  if (t === "") return null;
  return /^\d{4}$/.test(t) && mapPostcode(parseInt(t, 10)) ? null : "Ukendt postnummer.";
}

/** Setting a valid postcode also sets price area and DSO (as Overblik does). */
export function withPostcode(values: FormValues, text: string): FormValues {
  const out: FormValues = { ...values, [POSTCODE_ID]: text };
  const site = /^\d{4}$/.test(text) ? mapPostcode(parseInt(text, 10)) : null;
  if (site) {
    out["grid.price_area"] = site.price_area;
    out["grid.dso"] = site.dso;
  }
  return out;
}

export function validateAll(values: FormValues): Record<string, string> {
  const errors: Record<string, string> = {};
  for (const f of FIELDS) {
    const msg = validateField(f, values[f.id]);
    if (msg) errors[f.id] = msg;
  }
  const lo = parseNumber(String(values["battery.min_soc_pct"]));
  const hi = parseNumber(String(values["battery.max_soc_pct"]));
  if (!errors["battery.max_soc_pct"] && !errors["battery.min_soc_pct"] && hi - lo < 10) {
    errors["battery.max_soc_pct"] = "Skal være mindst 10 procentpoint over min. ladetilstand.";
  }
  if (values["ev.has_ev"] && values["ev.charge_start_hour"] === values["ev.charge_end_hour"]) {
    errors["ev.charge_end_hour"] = "Ladevinduet skal have forskellig start og slut.";
  }
  return { ...contractFormErrors(values), ...errors }; // electricity-contract hook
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
  const pvExisting = values[PV_OWNERSHIP_ID] === "existing";
  for (const f of FIELDS) {
    // Postcode and ownership travel in the base request (site / pv.ownership), not as overrides.
    if (f.id === POSTCODE_ID || f.id === PV_OWNERSHIP_ID) continue;
    if (isContractField(f.id)) continue; // electricity-contract hook: sent in the base `site`
    if (f.id === "pv.price_dkk" && pvExisting) continue; // existing panels: sunk cost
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

const AZIMUTH_FOR: Record<PVSpec["orientation"], string> = { S: "180", SE_SW: "135", E_W: "90" };
export const azimuthForOrientation = (o: PVSpec["orientation"]): string => AZIMUTH_FOR[o];

/** Mirrors engine map_orientation: nearest bundled profile for a compass azimuth. */
export function orientationForAzimuth(azimuth: number): PVSpec["orientation"] {
  const dev = Math.abs((((azimuth - 180 + 180) % 360) + 360) % 360 - 180);
  return dev <= 22.5 ? "S" : dev <= 67.5 ? "SE_SW" : "E_W";
}

/**
 * Base (consumer-shaped) request the overrides apply on top of. With
 * `defaults` (the Overblik-seeded baseline) the site, consumption, battery
 * price and PV come from the baseline, so a form with no edits sends the same
 * request as Overblik. PV ownership comes from the current `values`.
 */
export function buildBaseRequest(
  product: BatterySpec,
  defaults?: FormValues,
  values?: FormValues,
): SimulationRequest {
  if (!defaults) {
    return {
      battery: product,
      pv: null,
      consumption: { annual_kwh: 4500, profile: "base" },
      site: { price_area: "DK1", dso: "n1" },
      scenario: { tax_scenario: "low_2026_27" },
    };
  }
  const num = (id: string): number => parseNumber(String(defaults[id]));
  const cur = values ?? defaults;
  const pvOn = defaults["pv.enabled"] === true || cur["pv.enabled"] === true;
  const price = num("pv.price_dkk");
  const kwp = num("pv.kwp");
  const pv: PVSpec | null = pvOn
    ? {
        kwp: Number.isFinite(kwp) ? kwp : 6,
        orientation: orientationForAzimuth(Number.isFinite(num("pv.azimuth_deg")) ? num("pv.azimuth_deg") : 180),
        tilt_deg: Number.isFinite(num("pv.tilt_deg")) ? Math.round(num("pv.tilt_deg")) : 35,
        price_dkk_installed: Number.isFinite(price) ? price : null,
        ownership: cur[PV_OWNERSHIP_ID] === "existing" ? "existing" : "considering",
      }
    : null;
  return {
    battery: Number.isFinite(num("battery.price_dkk"))
      ? { ...product, price_dkk_installed: num("battery.price_dkk") }
      : product,
    pv,
    consumption: {
      annual_kwh: Number.isFinite(num("household.annual_kwh")) ? num("household.annual_kwh") : 4500,
      profile: String(defaults["household.profile"]),
    },
    site: {
      price_area: defaults["grid.price_area"] === "DK2" ? "DK2" : "DK1",
      dso: String(defaults["grid.dso"]),
      ...contractSiteFromForm(cur), // electricity-contract hook
    },
    scenario: { tax_scenario: "low_2026_27" },
  };
}

export function displayValue(f: FieldDef, value: FieldValue): string {
  if (f.kind === "bool") return value ? "Ja" : "Nej";
  if (f.kind === "select") {
    return f.options.find((o) => o.value === value)?.label ?? String(value);
  }
  if (f.kind === "text") return String(value).trim() === "" ? "ikke sat" : String(value);
  const text = String(value).trim();
  if (text === "") return "ikke sat";
  const v = parseNumber(text);
  return Number.isNaN(v) ? text : `${fmtNum(v)}${f.unit ? " " + f.unit : ""}`;
}
