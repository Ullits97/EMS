// Prefill of the "Avanceret" form from what is currently entered in "Overblik".
// Pure functions: the Overblik form reports a draft, this turns it into a seed
// (values layered on the catalog defaults, plus a battery model to start from).

import type { ContractDraft } from "../contract"; // electricity-contract hook
import { seedFromDraft } from "./contractFields";
import { mapPostcode } from "../postcode";
import type { BatterySpec, PVProduct } from "../types";
import {
  POSTCODE_ID,
  PV_OWNERSHIP_ID,
  azimuthForOrientation,
  defaultValues,
  fmtNum,
  parseNumber,
  type FormValues,
} from "./fields";

/** The raw Overblik inputs (as typed), reported by InputStep on every change. */
export interface OverviewDraft {
  postcodeText: string;
  annualKwh: number;
  profile: string;
  pvChoice: "none" | "existing" | "considering";
  pvKwpText: string;
  pvOrientation: "S" | "SE_SW" | "E_W";
  /** Catalog PV selection ("auto" or a name); undefined in free-form kWp mode. */
  pvName?: string;
  pvPriceText: string;
  batteryName: string; // "auto" or a catalog name
  batteryPriceText: string;
  contract?: ContractDraft; // electricity-contract hook
}

export interface Seed {
  /** Battery model to start from; null = Overblik has none (keep the first catalog model). */
  productName: string | null;
  values: Partial<FormValues>;
  /** One-line description of what was carried over. */
  summary: string;
  /** Things Overblik could not decide (shown as a hint). */
  notes: string[];
}

export const EMPTY_SEED: Seed = { productName: null, values: {}, summary: "", notes: [] };

const PROFILES = ["base", "base_ev", "base_hp", "base_ev_hp"];

export function makeSeed(
  draft: OverviewDraft | null,
  catalog: { products: BatterySpec[]; pv_products: PVProduct[] },
): Seed {
  if (!draft) return EMPTY_SEED;
  const values: Partial<FormValues> = {};
  const parts: string[] = [];
  const notes: string[] = [];

  // Postcode -> price area + DSO (same mapping as Overblik).
  const pc = draft.postcodeText.trim();
  const site = /^\d{4}$/.test(pc) ? mapPostcode(parseInt(pc, 10)) : null;
  if (site) {
    values[POSTCODE_ID] = pc;
    values["grid.price_area"] = site.price_area;
    values["grid.dso"] = site.dso;
    parts.push(`postnummer ${pc} (${site.price_area})`);
  }

  // Household.
  if (Number.isFinite(draft.annualKwh) && draft.annualKwh > 0) {
    values["household.annual_kwh"] = String(Math.round(draft.annualKwh));
    parts.push(`${fmtNum(Math.round(draft.annualKwh))} kWh/år`);
  }
  if (PROFILES.includes(draft.profile)) values["household.profile"] = draft.profile;

  // Solar.
  if (draft.pvChoice !== "none") {
    values["pv.enabled"] = true;
    values[PV_OWNERSHIP_ID] = draft.pvChoice;
    values["pv.azimuth_deg"] = azimuthForOrientation(draft.pvOrientation);
    const product =
      draft.pvName && draft.pvName !== "auto"
        ? catalog.pv_products.find((p) => p.name === draft.pvName)
        : undefined;
    let kwpText: string | null = null;
    if (product) {
      kwpText = String(product.kwp).replace(".", ",");
    } else if (draft.pvName === "auto") {
      notes.push("Solcellestørrelsen er ikke valgt i Overblik (anbefal størrelse) — angiv den her.");
    } else {
      const k = parseNumber(draft.pvKwpText);
      if (k > 0 && k <= 50) kwpText = draft.pvKwpText.trim();
    }
    if (kwpText !== null) values["pv.kwp"] = kwpText;
    if (draft.pvChoice === "considering") {
      const price = draft.pvPriceText ? parseFloat(draft.pvPriceText) : product?.price_dkk_installed;
      if (price && price > 0) values["pv.price_dkk"] = String(price);
    }
    parts.push(
      (draft.pvChoice === "existing" ? "eksisterende solceller" : "overvejer solceller") +
        (kwpText ? ` ${kwpText} kWp` : ""),
    );
  } else {
    parts.push("ingen solceller");
  }

  // Battery.
  let productName: string | null = null;
  const battery =
    draft.batteryName !== "auto" ? catalog.products.find((p) => p.name === draft.batteryName) : undefined;
  if (battery) {
    productName = battery.name;
    const price = draft.batteryPriceText ? parseFloat(draft.batteryPriceText) : NaN;
    if (price > 0) values["battery.price_dkk"] = String(price);
    parts.push(battery.name);
  } else {
    notes.push("Batterimodellen er ikke valgt i Overblik (anbefal størrelse) — vælg den her.");
  }

  // Electricity contract ("Din elaftale"), when stated.
  const contract = seedFromDraft(draft.contract); // electricity-contract hook
  if (Object.keys(contract).length > 0) {
    Object.assign(values, contract);
    parts.push("elaftale");
  }

  return { productName, values, summary: parts.join(" · "), notes };
}

export function seedKey(seed: Seed): string {
  return JSON.stringify([seed.productName, Object.entries(seed.values).sort(([a], [b]) => (a < b ? -1 : 1))]);
}

/** The model the form starts from for a seed. */
export function seedProduct(seed: Seed, catalog: { products: BatterySpec[] }): BatterySpec {
  return catalog.products.find((p) => p.name === seed.productName) ?? catalog.products[0];
}

/**
 * Form defaults for a battery model with the Overblik seed layered on top.
 * The seeded battery price only applies to the model it was entered for.
 */
export function seededDefaults(product: BatterySpec, seed: Seed): FormValues {
  const out: FormValues = { ...defaultValues(product) };
  for (const [id, v] of Object.entries(seed.values)) {
    if (id === "battery.price_dkk" && product.name !== seed.productName) continue;
    if (v !== undefined) out[id] = v;
  }
  return out;
}
