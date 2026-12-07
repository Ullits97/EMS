// quotes hook: "Send tilbud" from the advanced tab (api/quotes.py).
// Pure payload builder (unit tested) + the create call. The payload is the
// customer view ONLY: never cost prices, margin or the raw quote lines. The
// server also rejects unknown fields (extra="forbid").

import type { Lang } from "../i18n";
import type { QuoteResult } from "./quote";
import { VAT_RATE } from "./quote";
import type { AdvancedSimulationRequest, AdvancedSimulationResult } from "./types";

export const DEFAULT_VALIDITY_DAYS = 30;
export const MAX_VALIDITY_DAYS = 365;
export const NOTE_MAX = 2000;

export interface QuotePricePayload {
  excl_vat_dkk: number;
  discount_dkk: number;
  vat_dkk: number;
  incl_vat_dkk: number;
}

export interface QuotePayload {
  customer_name?: string;
  lead_id?: number;
  valid_until: string;
  note: string;
  price: QuotePricePayload;
  products: { name: string; detail?: string }[];
  calculation: {
    inputs: {
      annual_kwh: number;
      battery_capacity_kwh: number;
      battery_power_kw: number;
      pv_kwp: number | null;
      price_area: "DK1" | "DK2";
      strategy_label: string;
      lifetime_years: number;
    };
    results: {
      annual_savings_dkk_low: number;
      annual_savings_dkk_high: number;
      payback_years_low: number | null;
      payback_years_high: number | null;
      npv_dkk: number;
    };
    reference_year?: number;
  };
}

export interface QuoteCreated {
  id: number;
  token: string;
  path: string;
  valid_until: string;
}

/** Local calendar date as YYYY-MM-DD (not UTC, so "today" is the user's day). */
export function isoDate(d: Date): string {
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

export function defaultValidUntil(today: Date = new Date(), days = DEFAULT_VALIDITY_DAYS): string {
  const d = new Date(today.getFullYear(), today.getMonth(), today.getDate() + days);
  return isoDate(d);
}

/** Customer price, always incl. 25 % VAT, from the installer quote (which may be ex VAT). */
export function customerPrice(q: QuoteResult): QuotePricePayload {
  const excl = Math.round(q.netExVatDkk);
  const incl = Math.round(excl * (1 + VAT_RATE));
  return { excl_vat_dkk: excl, discount_dkk: Math.round(q.discountDkk), vat_dkk: incl - excl, incl_vat_dkk: incl };
}

const da = (v: number, decimals = 1): string => v.toLocaleString("da-DK", { maximumFractionDigits: decimals });
const round = (v: number, step = 1): number => Math.round(v / step) * step;
const roundOrNull = (v: number | null | undefined): number | null =>
  v == null || !Number.isFinite(v) ? null : Math.round(v * 10) / 10;

export interface BuildArgs {
  productName: string;
  quote: QuoteResult;
  result: AdvancedSimulationResult;
  strategyKey: string;
  strategyLabel: string;
  includePv: boolean;
  customerName: string;
  leadId: string;
  validUntil: string;
  note: string;
}

/** Validation messages are keyed so the UI can translate them. */
export type BuildError = "price" | "leadId" | "validUntil" | "note" | "strategy";

export function validate(args: BuildArgs, today: Date = new Date()): BuildError[] {
  const errors: BuildError[] = [];
  if (!(args.quote.netExVatDkk > 0)) errors.push("price");
  if (args.leadId.trim() && !/^[1-9][0-9]{0,9}$/.test(args.leadId.trim())) errors.push("leadId");
  const min = isoDate(today);
  const max = defaultValidUntil(today, MAX_VALIDITY_DAYS);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(args.validUntil) || args.validUntil < min || args.validUntil > max) {
    errors.push("validUntil");
  }
  if (args.note.length > NOTE_MAX) errors.push("note");
  if (!args.result.strategies[args.strategyKey] && !args.result.strategies.price_optimized) errors.push("strategy");
  return errors;
}

export function buildQuotePayload(args: BuildArgs): QuotePayload {
  const r = args.result;
  const eff: AdvancedSimulationRequest = r.effective_input ?? r.input_echo;
  const s = r.strategies[args.strategyKey] ?? r.strategies.price_optimized;
  const pv = args.includePv && eff.pv ? eff.pv : null;
  const products: QuotePayload["products"] = [
    {
      name: args.productName,
      detail: `Batteri ${da(eff.battery.capacity_kwh)} kWh / ${da(eff.battery.power_kw)} kW inkl. installation`,
    },
  ];
  if (pv) products.push({ name: "Solcelleanlæg", detail: `${da(pv.kwp)} kWp inkl. montering` });
  const payload: QuotePayload = {
    valid_until: args.validUntil,
    note: args.note.trim(),
    price: customerPrice(args.quote),
    products,
    calculation: {
      inputs: {
        annual_kwh: round(eff.consumption.annual_kwh),
        battery_capacity_kwh: eff.battery.capacity_kwh,
        battery_power_kw: eff.battery.power_kw,
        pv_kwp: pv ? pv.kwp : null,
        price_area: eff.site.price_area,
        strategy_label: args.strategyLabel,
        lifetime_years: Math.round(eff.battery.lifetime_years),
      },
      results: {
        annual_savings_dkk_low: round(s.annual_savings_dkk_low, 10),
        annual_savings_dkk_high: round(s.annual_savings_dkk_high, 10),
        payback_years_low: roundOrNull(s.payback_years_low),
        payback_years_high: roundOrNull(s.payback_years_high),
        npv_dkk: round(s.npv_dkk, 100),
      },
    },
  };
  if (r.reference_year) payload.calculation.reference_year = r.reference_year;
  const name = args.customerName.trim();
  if (name) payload.customer_name = name;
  if (args.leadId.trim()) payload.lead_id = Number(args.leadId.trim());
  return payload;
}

export class QuoteSendError extends Error {
  constructor(
    message: string,
    public status: number,
  ) {
    super(message);
  }
}

export async function createQuote(
  base: string,
  tenant: string,
  token: string,
  payload: QuotePayload,
  fallback: string,
): Promise<QuoteCreated> {
  const resp = await fetch(`${base}/api/v1/tenants/${encodeURIComponent(tenant)}/quotes`, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Installer-Token": token },
    body: JSON.stringify(payload),
  });
  if (!resp.ok) {
    let message = `${fallback} (${resp.status})`;
    try {
      const body = await resp.json();
      if (typeof body?.detail === "string") message = body.detail;
    } catch {
      /* keep fallback */
    }
    throw new QuoteSendError(message, resp.status);
  }
  return resp.json();
}

/** Absolute customer link: the API origin (apiBase, or this page) + path. */
export function quoteLink(apiBase: string, path: string, origin: string = window.location.origin): string {
  const base = apiBase && /^https?:\/\//i.test(apiBase) ? apiBase.replace(/\/+$/, "") : origin + (apiBase || "");
  return base + path;
}

// --- UI texts (installer side; the customer page itself is always Danish) ----------

const DA = {
  open: "Send tilbud",
  title: "Send tilbud til kunden",
  intro:
    "Kunden får et personligt link til en side med prisen inkl. moms, de valgte produkter, beregningen, gyldighed og din besked. Kostpriser og avance sendes ikke.",
  customerName: "Kundens navn (valgfrit)",
  leadId: "Lead-ID (valgfrit)",
  leadIdHint: "Knytter tilbuddet til en henvendelse i indbakken.",
  validUntil: "Gyldigt til og med",
  note: "Besked til kunden (valgfri)",
  priceLine: (price: string) => `Kunden ser: ${price} inkl. moms`,
  send: "Opret link",
  sending: "Opretter …",
  cancel: "Annullér",
  needsQuote: "Udfyld tilbudsberegneren (og brug den i beregningen) for at kunne sende et tilbud.",
  created: "Tilbuddet er oprettet. Send linket til kunden – det vises kun her, så kopiér det nu.",
  copy: "Kopiér link",
  copied: "Kopieret ✓",
  openLink: "Åbn kundesiden",
  mail: "Send som e-mail",
  mailSubject: "Dit tilbud på batteri",
  mailBody: (link: string) => `Hej\n\nHer er dit tilbud:\n${link}\n\nVenlig hilsen`,
  another: "Send et nyt tilbud",
  failed: "Tilbuddet kunne ikke oprettes",
  errors: {
    price: "Prisen skal være større end 0 kr.",
    leadId: "Lead-ID skal være et helt tal.",
    validUntil: "Vælg en dato mellem i dag og 365 dage frem.",
    note: "Beskeden må højst være 2000 tegn.",
    strategy: "Beregningen mangler et resultat.",
  } as Record<BuildError, string>,
};

const EN: typeof DA = {
  open: "Send quote",
  title: "Send quote to the customer",
  intro:
    "The customer gets a personal link to a page (in Danish) with the price incl. VAT, the chosen products, the calculation, validity and your note. Cost prices and margin are not sent.",
  customerName: "Customer name (optional)",
  leadId: "Lead ID (optional)",
  leadIdHint: "Links the quote to an enquiry in the inbox.",
  validUntil: "Valid until (inclusive)",
  note: "Note to the customer (optional)",
  priceLine: (price: string) => `The customer sees: ${price} incl. VAT`,
  send: "Create link",
  sending: "Creating …",
  cancel: "Cancel",
  needsQuote: "Fill in the quote builder (and use it in the calculation) to send a quote.",
  created: "The quote was created. Send the link to the customer – it is only shown here, so copy it now.",
  copy: "Copy link",
  copied: "Copied ✓",
  openLink: "Open customer page",
  mail: "Send as e-mail",
  mailSubject: "Dit tilbud på batteri",
  mailBody: (link: string) => `Hej\n\nHer er dit tilbud:\n${link}\n\nVenlig hilsen`,
  another: "Send another quote",
  failed: "The quote could not be created",
  errors: {
    price: "The price must be above 0.",
    leadId: "Lead ID must be a whole number.",
    validUntil: "Pick a date between today and 365 days ahead.",
    note: "The note can be at most 2000 characters.",
    strategy: "The calculation has no result.",
  },
};

export const SEND_QUOTE_TEXTS: Record<Lang, typeof DA> = { da: DA, en: EN };
