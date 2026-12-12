// The customer's electricity contract ("Din elaftale"), optional in Overblik
// and Avanceret. Mirrors engine/src/besscalc/contract.py: the engine takes
// DKK/kWh ex VAT for buy-side prices, the customer enters øre/kWh incl. VAT
// as printed on the bill and on suppliers' price pages. Sales carry no VAT
// for private sellers, so sell-side figures are taken as entered.
//
// Nothing entered -> no contract fields in the request, so results are
// identical to a calculation without the section.

export type ContractType = "spot" | "fixed";
export type SellMode = "spot" | "fixed";

/** Contract fields of the engine's SiteSpec (all optional on the wire). */
export interface SiteContract {
  supplier_markup_dkk_kwh?: number;
  contract?: ContractType;
  fixed_price_dkk_kwh?: number;
  sell_fee_dkk_kwh?: number;
  sell_price_fixed_dkk_kwh?: number;
  subscription_dkk_month?: number;
}

/** Raw text inputs, as typed. Empty = not stated. */
export interface ContractDraft {
  type: ContractType;
  markupOre: string; // øre/kWh incl. VAT (timepris)
  fixedOre: string; // øre/kWh incl. VAT (fastpris, energy only)
  subscriptionKr: string; // kr./md.
  sellMode: SellMode;
  sellFeeOre: string; // øre/kWh, deducted from spot
  sellFixedOre: string; // øre/kWh, fixed payment
}

export const EMPTY_CONTRACT: ContractDraft = {
  type: "spot",
  markupOre: "",
  fixedOre: "",
  subscriptionKr: "",
  sellMode: "spot",
  sellFeeOre: "",
  sellFixedOre: "",
};

/** Danish VAT on the buy side (taxes.yaml vat_rate); 100 øre x 1.25. */
const ORE_INCL_VAT_PER_DKK_EX_VAT = 125;

/** The engine's default supplier markup (SiteSpec), shown as a placeholder. */
export const DEFAULT_MARKUP_ORE_INCL_VAT = 5; // 0.04 DKK/kWh ex VAT

export const LIMITS = {
  markupOre: { min: 0, max: 100 },
  fixedOre: { min: 0, max: 600 },
  subscriptionKr: { min: 0, max: 1000 },
  sellFeeOre: { min: 0, max: 100 },
  sellFixedOre: { min: 0, max: 500 },
} as const;

/** "5,5" / "5.5" -> 5.5; NaN when not a number; null when blank. */
export function parseOre(text: string): number | null {
  const t = text.trim().replace(/\s/g, "").replace(",", ".");
  if (t === "") return null;
  return /^\d*\.?\d+$/.test(t) ? Number(t) : NaN;
}

/** øre/kWh incl. VAT -> DKK/kWh ex VAT (5 -> 0.04). */
export const oreInclVatToDkk = (ore: number): number => ore / ORE_INCL_VAT_PER_DKK_EX_VAT;
/** DKK/kWh ex VAT -> øre/kWh incl. VAT (0.04 -> 5). */
export const dkkToOreInclVat = (dkk: number): number =>
  Math.round(dkk * ORE_INCL_VAT_PER_DKK_EX_VAT * 1000) / 1000;

type DraftKey = keyof typeof LIMITS;

/** Which inputs apply to the chosen contract (the rest are ignored). */
export function activeKeys(d: ContractDraft, hasPv = true): DraftKey[] {
  const keys: DraftKey[] = [d.type === "fixed" ? "fixedOre" : "markupOre", "subscriptionKr"];
  if (hasPv) keys.push(d.sellMode === "fixed" ? "sellFixedOre" : "sellFeeOre");
  return keys;
}

const fmt = (v: number): string => v.toLocaleString("da-DK", { maximumFractionDigits: 2 });

/** Danish messages per draft key; empty when valid. */
export function contractErrors(d: ContractDraft, hasPv = true): Partial<Record<DraftKey, string>> {
  const errors: Partial<Record<DraftKey, string>> = {};
  for (const key of activeKeys(d, hasPv)) {
    const v = parseOre(d[key]);
    const { min, max } = LIMITS[key];
    if (v === null) continue;
    if (Number.isNaN(v)) errors[key] = "Skal være et tal.";
    else if (v < min || v > max) errors[key] = `Skal være mellem ${fmt(min)} og ${fmt(max)}.`;
  }
  if (d.type === "fixed" && parseOre(d.fixedOre) === null) {
    errors.fixedOre = "Angiv fastprisen — eller vælg timepris.";
  }
  if (hasPv && d.sellMode === "fixed" && parseOre(d.sellFixedOre) === null) {
    errors.sellFixedOre = "Angiv prisen — eller vælg spotpris.";
  }
  return errors;
}

/**
 * Site fields for a draft: only what the customer stated. Throws nothing;
 * call contractErrors first. `hasPv` false drops the sell-side terms (no
 * surplus to sell).
 */
export function contractSite(d: ContractDraft | undefined, hasPv = true): SiteContract {
  if (!d) return {};
  const out: SiteContract = {};
  const num = (text: string): number | null => {
    const v = parseOre(text);
    return v === null || Number.isNaN(v) ? null : v;
  };
  if (d.type === "fixed") {
    const fixed = num(d.fixedOre);
    if (fixed !== null) {
      out.contract = "fixed";
      out.fixed_price_dkk_kwh = oreInclVatToDkk(fixed);
    }
  } else {
    const markup = num(d.markupOre);
    if (markup !== null) out.supplier_markup_dkk_kwh = oreInclVatToDkk(markup);
  }
  if (hasPv) {
    if (d.sellMode === "fixed") {
      const v = num(d.sellFixedOre);
      if (v !== null) out.sell_price_fixed_dkk_kwh = v / 100;
    } else {
      const v = num(d.sellFeeOre);
      if (v !== null) out.sell_fee_dkk_kwh = v / 100;
    }
  }
  const sub = num(d.subscriptionKr);
  if (sub !== null) out.subscription_dkk_month = sub;
  return out;
}

/** True when the draft states anything (for the section summary). */
export function contractStated(d: ContractDraft | undefined, hasPv = true): boolean {
  return Object.keys(contractSite(d, hasPv)).length > 0;
}

export const FIXED_PRICE_NOTE =
  "Med fastpris koster strømmen det samme hver time. Batteriet kan derfor ikke tjene " +
  "penge på at lade, når strømmen er billig, og bruge den, når den er dyr. Det sparer " +
  "kun ved at gemme din egen solstrøm og ved at undgå nettariffens dyre timer (kl. 17–21).";

export const SUBSCRIPTION_NOTE =
  "Abonnementet påvirker ikke besparelsen — du betaler det både med og uden batteri. " +
  "Det vises kun i forudsætningerne.";

export const MARKUP_HINT =
  "Står på elregningen eller elselskabets prisside. Eksempler fra 2026 ligger fra ca. " +
  "4 til 18 øre. Tomt = 5 øre (standard).";

export const SELL_FEE_HINT =
  "Elselskabets gebyr for at købe din overskudsstrøm. Netselskabets og Energinets " +
  "indfødningstarif trækkes altid fra og er allerede med. Tomt = 0 øre.";

/** Plain Danish summary of the contract in a result's input echo, or null. */
export function contractSummary(site: SiteContract & { contract?: string }): string | null {
  const parts: string[] = [];
  const hasTerms =
    site.contract === "fixed" ||
    (site.supplier_markup_dkk_kwh != null && site.supplier_markup_dkk_kwh !== oreInclVatToDkk(DEFAULT_MARKUP_ORE_INCL_VAT)) ||
    site.sell_fee_dkk_kwh != null ||
    site.sell_price_fixed_dkk_kwh != null ||
    site.subscription_dkk_month != null;
  if (!hasTerms) return null;
  if (site.contract === "fixed" && site.fixed_price_dkk_kwh != null) {
    parts.push(`Fastpris ${fmt(dkkToOreInclVat(site.fixed_price_dkk_kwh))} øre/kWh inkl. moms`);
  } else if (site.supplier_markup_dkk_kwh != null) {
    parts.push(
      `Timepris: spotpris + ${fmt(dkkToOreInclVat(site.supplier_markup_dkk_kwh))} øre/kWh inkl. moms`,
    );
  }
  if (site.sell_price_fixed_dkk_kwh != null) {
    parts.push(`salg til fast ${fmt(site.sell_price_fixed_dkk_kwh * 100)} øre/kWh`);
  } else if (site.sell_fee_dkk_kwh != null) {
    parts.push(`salg til spotpris minus ${fmt(site.sell_fee_dkk_kwh * 100)} øre/kWh`);
  }
  if (site.subscription_dkk_month != null) {
    parts.push(`abonnement ${fmt(site.subscription_dkk_month)} kr./md. (ikke medregnet)`);
  }
  return parts.join(" · ");
}
