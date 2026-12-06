// Pure helpers for the optional battery size comparison (SizeComparison.tsx).
// Kept free of React so they can be unit-tested with vitest.

import type { BatterySpec, SimulationResult } from "./types";

export interface SizedResult {
  product: BatterySpec;
  result: SimulationResult;
}

function cheapestFirst(a: BatterySpec, b: BatterySpec): number {
  return a.price_dkk_installed - b.price_dkk_installed || a.name.localeCompare(b.name);
}

/**
 * The selected battery plus its nearest catalog neighbours: the largest
 * capacity strictly below it and the smallest strictly above it (the
 * cheapest product when several share that capacity). Sorted by capacity.
 *
 * - smallest/largest in the catalog -> 2 entries (selected + one neighbour)
 * - only one package (or no other capacities) -> just [selected]
 *
 * The selected spec is returned as given (it may carry a user price
 * override), not the catalog copy.
 */
export function selectNeighbourSizes(
  products: BatterySpec[],
  selected: BatterySpec,
): BatterySpec[] {
  const others = products.filter((p) => p.name !== selected.name);
  const smaller = others.filter((p) => p.capacity_kwh < selected.capacity_kwh);
  const larger = others.filter((p) => p.capacity_kwh > selected.capacity_kwh);

  const below = smaller.length
    ? Math.max(...smaller.map((p) => p.capacity_kwh))
    : null;
  const above = larger.length ? Math.min(...larger.map((p) => p.capacity_kwh)) : null;

  const result: BatterySpec[] = [];
  if (below != null) {
    result.push(smaller.filter((p) => p.capacity_kwh === below).sort(cheapestFirst)[0]);
  }
  result.push(selected);
  if (above != null) {
    result.push(larger.filter((p) => p.capacity_kwh === above).sort(cheapestFirst)[0]);
  }
  return result;
}

/** Lifetime (nominal, undiscounted) savings interval, price-optimised strategy. */
export function lifetimeSavings(result: SimulationResult): { low: number; high: number } {
  const s = result.strategies.price_optimized;
  const a = s.lifetime.savings_total_dkk;
  const b = s.lifetime_upper.savings_total_dkk;
  return { low: Math.min(a, b), high: Math.max(a, b) };
}

export type MarginalVerdict = "pays_off" | "maybe" | "does_not_pay_off";

export interface MarginalValue {
  fromName: string;
  toName: string;
  extraKwh: number;
  extraPriceDkk: number;
  extraSavingsLowDkk: number;
  extraSavingsHighDkk: number;
  extraNpvDkk: number;
  verdict: MarginalVerdict;
}

/** What upgrading from `from` to the larger `to` costs and saves extra. */
export function marginalValue(from: SizedResult, to: SizedResult): MarginalValue {
  const a = lifetimeSavings(from.result);
  const b = lifetimeSavings(to.result);
  const d1 = b.low - a.low;
  const d2 = b.high - a.high;
  const extraSavingsLowDkk = Math.min(d1, d2);
  const extraSavingsHighDkk = Math.max(d1, d2);
  const extraPriceDkk = to.product.price_dkk_installed - from.product.price_dkk_installed;

  let verdict: MarginalVerdict = "maybe";
  if (extraSavingsLowDkk >= extraPriceDkk) verdict = "pays_off";
  else if (extraSavingsHighDkk < extraPriceDkk) verdict = "does_not_pay_off";

  return {
    fromName: from.product.name,
    toName: to.product.name,
    extraKwh: to.product.capacity_kwh - from.product.capacity_kwh,
    extraPriceDkk,
    extraSavingsLowDkk,
    extraSavingsHighDkk,
    extraNpvDkk:
      to.result.strategies.price_optimized.npv_dkk -
      from.result.strategies.price_optimized.npv_dkk,
    verdict,
  };
}

/** Marginal values between consecutive sizes (input sorted small -> large). */
export function marginalSteps(rows: SizedResult[]): MarginalValue[] {
  return rows.slice(1).map((row, i) => marginalValue(rows[i], row));
}

const round100 = (v: number): number => Math.round(v / 100) * 100;
const kr = (v: number): string => `${round100(v).toLocaleString("da-DK")} kr.`;
const kwh = (v: number): string =>
  `${v.toLocaleString("da-DK", { maximumFractionDigits: 1 })} kWh`;

/** Danish one-liner, e.g. "De ekstra 5 kWh koster 20.000 kr. og sparer 14.000–18.000 kr. over levetiden." */
export function marginalSentence(m: MarginalValue): string {
  const cost =
    m.extraPriceDkk > 0
      ? `koster ${kr(m.extraPriceDkk)}`
      : m.extraPriceDkk < 0
        ? `koster ${kr(-m.extraPriceDkk)} mindre`
        : "koster det samme";

  const low = round100(m.extraSavingsLowDkk);
  const high = round100(m.extraSavingsHighDkk);
  let saves: string;
  if (high <= 0) saves = "giver ingen ekstra besparelse over levetiden";
  else if (low === high) saves = `sparer ca. ${kr(low)} over levetiden`;
  else if (low <= 0) saves = `sparer op til ${kr(high)} over levetiden`;
  else saves = `sparer ${low.toLocaleString("da-DK")}–${kr(high)} over levetiden`;

  return `De ekstra ${kwh(m.extraKwh)} ${cost} og ${saves}.`;
}

export const VERDICT_TEXT: Record<MarginalVerdict, string> = {
  pays_off: "Merbesparelsen dækker merprisen.",
  maybe: "Merbesparelsen dækker måske merprisen.",
  does_not_pay_off: "Merbesparelsen dækker ikke merprisen.",
};
