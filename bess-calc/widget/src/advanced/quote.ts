// Installer quote builder math (advanced mode). Pure functions, unit tested.
//
// Conventions (documented for installers in docs/advanced-mode.md):
// - All component costs are the installer's own costs in kr. EX VAT.
// - Margin is "dækningsgrad": the share of the selling price (ex VAT) that is
//   margin, so sale = cost / (1 - margin). 25 % on a cost of 75.000 kr. gives
//   a selling price of 100.000 kr. ex VAT.
// - The optional discount is in kr. ex VAT and is subtracted from the
//   selling price before VAT.
// - VAT (25 %) is added at the end when enabled. Every money figure is
//   rounded to whole kroner; the customer total is rounded once, and the
//   battery/PV split always adds up to exactly the customer total.

import { DICTS, type Dict } from "../i18n";

type Adv = Dict["adv"];
const DA: Adv = DICTS.da.adv;

export const VAT_RATE = 0.25;
export const MAX_MARGIN_PCT = 90;

export interface QuoteInput {
  batteryCost: number;
  inverterCost: number;
  pvCost: number;
  mountingCost: number;
  installHours: number;
  hourlyRate: number;
  otherCost: number;
  marginPct: number;
  vatIncluded: boolean;
  discountDkk: number;
}

export const EMPTY_QUOTE: QuoteInput = {
  batteryCost: 0,
  inverterCost: 0,
  pvCost: 0,
  mountingCost: 0,
  installHours: 0,
  hourlyRate: 0,
  otherCost: 0,
  marginPct: 25,
  vatIncluded: true,
  discountDkk: 0,
};

export interface QuoteLine {
  key: string;
  label: string;
  costDkk: number;
}

export interface QuoteResult {
  lines: QuoteLine[];
  laborDkk: number;
  costTotalDkk: number;
  saleExVatDkk: number; // before discount
  discountDkk: number; // actually applied (capped at the selling price)
  netExVatDkk: number; // after discount
  vatDkk: number;
  customerTotalDkk: number;
  marginDkk: number; // net ex VAT minus cost, after discount
  marginPctEffective: number; // of net ex VAT, after discount (0 when net is 0)
  batteryShareDkk: number; // customer price allocated to the battery
  pvShareDkk: number; // customer price allocated to PV (0 when PV is not included)
}

export const roundKr = (v: number): number => Math.round(v);

function clean(v: number): number {
  return Number.isFinite(v) && v > 0 ? v : 0;
}

export function quoteErrors(q: QuoteInput, t: Adv = DA): string[] {
  const errors: string[] = [];
  if (!(q.marginPct >= 0 && q.marginPct <= MAX_MARGIN_PCT)) {
    errors.push(t.marginRange(String(MAX_MARGIN_PCT)));
  }
  for (const key of [
    "batteryCost",
    "inverterCost",
    "pvCost",
    "mountingCost",
    "installHours",
    "hourlyRate",
    "otherCost",
    "discountDkk",
  ] as const) {
    const v = q[key];
    if (!Number.isFinite(v) || v < 0) errors.push(t.notNegative(t.quoteErrLabels[key]));
  }
  return errors;
}

/**
 * Compute the customer price. `includePv` decides whether PV-related lines
 * (panels + mounting) are allocated to a separate PV price; when false they
 * are still part of the total but allocated to the battery price.
 */
export function computeQuote(q: QuoteInput, includePv = true, t: Adv = DA): QuoteResult {
  const margin = Math.min(Math.max(clean(q.marginPct), 0), MAX_MARGIN_PCT) / 100;
  const labor = roundKr(clean(q.installHours) * clean(q.hourlyRate));
  const lines: QuoteLine[] = [
    { key: "battery", label: t.quoteLines.battery, costDkk: roundKr(clean(q.batteryCost)) },
    { key: "inverter", label: t.quoteLines.inverter, costDkk: roundKr(clean(q.inverterCost)) },
    { key: "pv", label: t.quoteLines.pv, costDkk: roundKr(clean(q.pvCost)) },
    { key: "mounting", label: t.quoteLines.mounting, costDkk: roundKr(clean(q.mountingCost)) },
    { key: "labor", label: t.quoteLines.labor, costDkk: labor },
    { key: "other", label: t.quoteLines.other, costDkk: roundKr(clean(q.otherCost)) },
  ];
  const costTotal = lines.reduce((s, l) => s + l.costDkk, 0);
  const saleExVat = roundKr(costTotal / (1 - margin));
  const discount = Math.min(roundKr(clean(q.discountDkk)), saleExVat);
  const netExVat = saleExVat - discount;
  const customerTotal = q.vatIncluded ? roundKr(netExVat * (1 + VAT_RATE)) : netExVat;
  const vat = customerTotal - netExVat;
  const marginDkk = netExVat - costTotal;

  // Allocation: battery = battery + inverter, PV = panels + mounting; shared
  // lines (labor, other) pro rata to those direct costs.
  const batteryDirect = lines[0].costDkk + lines[1].costDkk;
  const pvDirect = includePv ? lines[2].costDkk + lines[3].costDkk : 0;
  const direct = batteryDirect + pvDirect;
  const pvFraction = direct > 0 ? pvDirect / direct : 0;
  const pvShare = roundKr(customerTotal * pvFraction);

  return {
    lines,
    laborDkk: labor,
    costTotalDkk: costTotal,
    saleExVatDkk: saleExVat,
    discountDkk: discount,
    netExVatDkk: netExVat,
    vatDkk: vat,
    customerTotalDkk: customerTotal,
    marginDkk,
    marginPctEffective: netExVat > 0 ? (marginDkk / netExVat) * 100 : 0,
    batteryShareDkk: customerTotal - pvShare,
    pvShareDkk: pvShare,
  };
}
