// "Elaftale" section of the Avanceret form. The contract travels in the base
// request's `site` (engine SiteSpec, contract.py), not as an advanced
// override, so Overblik and Avanceret send it the same way. Only fields that
// differ from the form defaults are sent: an untouched section adds nothing.

import {
  type ContractDraft,
  contractSite,
  DEFAULT_MARKUP_ORE_INCL_VAT,
  dkkToOreInclVat,
  FIXED_PRICE_NOTE,
  parseOre,
  SELL_FEE_HINT,
  SUBSCRIPTION_NOTE,
  type SiteContract,
} from "../contract";
import type { FieldDef, FieldValue, FormValues } from "./fields";

export const CONTRACT_SECTION = "contract" as const;

const ID = {
  type: "contract.type",
  markup: "contract.markup_ore",
  fixed: "contract.fixed_price_ore",
  subscription: "contract.subscription_dkk",
  sellMode: "contract.sell_mode",
  sellFee: "contract.sell_fee_ore",
  sellFixed: "contract.sell_fixed_ore",
} as const;

export const CONTRACT_FIELDS: FieldDef[] = [
  {
    id: ID.type, section: CONTRACT_SECTION, kind: "select", label: "Aftaletype",
    options: [
      { value: "spot", label: "Timepris (spotpris + tillæg)" },
      { value: "fixed", label: "Fastpris" },
    ],
    help: FIXED_PRICE_NOTE,
  },
  { id: ID.markup, section: CONTRACT_SECTION, kind: "number", label: "Tillæg til spotprisen", unit: "øre/kWh inkl. moms", min: 0, max: 100, step: 0.1, help: "Elselskabets tillæg ved timepris; standard 5 øre inkl. moms (4 øre ekskl.)." },
  { id: ID.fixed, section: CONTRACT_SECTION, kind: "number", label: "Fastpris (kun selve elen)", unit: "øre/kWh inkl. moms", min: 0, max: 600, step: 0.1, optional: true, help: "Uden nettarif, Energinets tariffer og elafgift — de lægges til som for alle." },
  { id: ID.subscription, section: CONTRACT_SECTION, kind: "number", label: "Abonnement", unit: "kr./md.", min: 0, max: 1000, step: 1, optional: true, help: SUBSCRIPTION_NOTE },
  {
    id: ID.sellMode, section: CONTRACT_SECTION, kind: "select", label: "Betaling for solgt strøm",
    options: [
      { value: "spot", label: "Spotpris minus gebyr" },
      { value: "fixed", label: "Fast pris" },
    ],
  },
  { id: ID.sellFee, section: CONTRACT_SECTION, kind: "number", label: "Gebyr på solgt strøm", unit: "øre/kWh", min: 0, max: 100, step: 0.1, optional: true, help: SELL_FEE_HINT },
  { id: ID.sellFixed, section: CONTRACT_SECTION, kind: "number", label: "Fast pris for solgt strøm", unit: "øre/kWh", min: 0, max: 500, step: 0.1, optional: true, help: "Netselskabets og Energinets indfødningstarif trækkes stadig fra." },
];

export const CONTRACT_DEFAULTS: FormValues = {
  [ID.type]: "spot",
  [ID.markup]: String(DEFAULT_MARKUP_ORE_INCL_VAT),
  [ID.fixed]: "",
  [ID.subscription]: "",
  [ID.sellMode]: "spot",
  [ID.sellFee]: "",
  [ID.sellFixed]: "",
};

export const isContractField = (id: string): boolean => id.startsWith("contract.");

/** Fields that do not apply to the chosen options (shown disabled, never sent). */
export function contractFieldDisabled(id: string, values: FormValues): boolean {
  const fixed = values[ID.type] === "fixed";
  const sellFixed = values[ID.sellMode] === "fixed";
  const pvOn = values["pv.enabled"] === true;
  if (id === ID.markup) return fixed;
  if (id === ID.fixed) return !fixed;
  if (id === ID.sellMode) return !pvOn;
  if (id === ID.sellFee) return !pvOn || sellFixed;
  if (id === ID.sellFixed) return !pvOn || !sellFixed;
  return false;
}

export function contractDisabledNote(id: string, values: FormValues): string | undefined {
  if (!contractFieldDisabled(id, values)) return undefined;
  if (id === ID.markup) return "Bruges kun ved timepris.";
  if (id === ID.fixed) return "Bruges kun ved fastpris.";
  if (values["pv.enabled"] !== true) return "Kun med solceller (salg af overskud).";
  return id === ID.sellFee ? "Bruges kun ved spotpris minus gebyr." : "Bruges kun ved fast pris.";
}

/** Cross-field rules (Danish), keyed by field id. */
export function contractFormErrors(values: FormValues): Record<string, string> {
  const errors: Record<string, string> = {};
  if (values[ID.type] === "fixed" && String(values[ID.fixed] ?? "").trim() === "") {
    errors[ID.fixed] = "Angiv fastprisen — eller vælg timepris.";
  }
  if (
    values["pv.enabled"] === true &&
    values[ID.sellMode] === "fixed" &&
    String(values[ID.sellFixed] ?? "").trim() === ""
  ) {
    errors[ID.sellFixed] = "Angiv prisen — eller vælg spotpris minus gebyr.";
  }
  return errors;
}

const text = (v: FieldValue | undefined): string => (v === undefined ? "" : String(v));

/** Form values -> the draft shape shared with Overblik. */
export function draftFromValues(values: FormValues): ContractDraft {
  // The standard markup is not "stated": the engine default applies.
  const markup = text(values[ID.markup]);
  return {
    type: values[ID.type] === "fixed" ? "fixed" : "spot",
    markupOre: parseOre(markup) === DEFAULT_MARKUP_ORE_INCL_VAT ? "" : markup,
    fixedOre: text(values[ID.fixed]),
    subscriptionKr: text(values[ID.subscription]),
    sellMode: values[ID.sellMode] === "fixed" ? "fixed" : "spot",
    sellFeeOre: text(values[ID.sellFee]),
    sellFixedOre: text(values[ID.sellFixed]),
  };
}

/** Site contract fields for the Avanceret base request. */
export function contractSiteFromForm(values: FormValues): SiteContract {
  return contractSite(draftFromValues(values), values["pv.enabled"] === true);
}

/** Overblik draft -> Avanceret seed values (only what was stated). */
export function seedFromDraft(d: ContractDraft | undefined): Partial<FormValues> {
  if (!d) return {};
  const out: Partial<FormValues> = {};
  if (d.type === "fixed" && d.fixedOre.trim()) {
    out[ID.type] = "fixed";
    out[ID.fixed] = d.fixedOre.trim();
  }
  if (d.type === "spot" && d.markupOre.trim()) out[ID.markup] = d.markupOre.trim();
  if (d.subscriptionKr.trim()) out[ID.subscription] = d.subscriptionKr.trim();
  if (d.sellMode === "fixed" && d.sellFixedOre.trim()) {
    out[ID.sellMode] = "fixed";
    out[ID.sellFixed] = d.sellFixedOre.trim();
  }
  if (d.sellMode === "spot" && d.sellFeeOre.trim()) out[ID.sellFee] = d.sellFeeOre.trim();
  return out;
}

/** Scenario files saved before the Elaftale section stored the markup as an
 * advanced override in kr./kWh ex VAT; map it onto the new field. */
export function legacyScenarioValue(id: string, v: unknown): [string, string] | null {
  if (id === "grid.supplier_markup_dkk_kwh" && (typeof v === "number" || typeof v === "string")) {
    const dkk = Number(String(v).replace(",", "."));
    if (Number.isFinite(dkk)) return [ID.markup, String(dkkToOreInclVat(dkk)).replace(".", ",")];
  }
  return null;
}
