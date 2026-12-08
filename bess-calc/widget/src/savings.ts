// Shared wording for the savings figures on the result page, so every number
// says whether it is the lifetime average or year 1 (calendar start year).
import type { SimulationResult, StrategyEconomics } from "./types";
import { num } from "./format";

export interface SavingsPeriod {
  /** null when the result has no (valid) start_year, e.g. an older stored result */
  startYear: number | null;
  endYear: number | null;
  /** "2026–2040" (fallback without start year: "15 år") */
  range: string;
  /** "Gns. besparelse pr. år (2026–2040)" */
  avgLabel: string;
  /** "2026 (år 1)" */
  year1Label: string;
}

/** The result's start year, or null when absent/invalid (older results). */
export function resultStartYear(result: SimulationResult): number | null {
  const y = result.start_year;
  return typeof y === "number" && Number.isFinite(y) ? y : null;
}

export function savingsPeriod(result: SimulationResult, lifetimeYears: number): SavingsPeriod {
  const startYear = resultStartYear(result);
  if (startYear === null) {
    // Graceful fallback: same wording without calendar years (never "NaN").
    return {
      startYear: null,
      endYear: null,
      range: `${lifetimeYears} år`,
      avgLabel: "Gns. besparelse pr. år",
      year1Label: "år 1",
    };
  }
  const endYear = startYear + lifetimeYears - 1;
  const range = `${startYear}–${endYear}`;
  return {
    startYear,
    endYear,
    range,
    avgLabel: `Gns. besparelse pr. år (${range})`,
    year1Label: `${startYear} (år 1)`,
  };
}

/** Lifetime-average annual savings interval of a strategy, e.g. "4.900–5.030 kr./år". */
export function avgSavingsText(s: StrategyEconomics): string {
  const low = Math.round(s.annual_savings_dkk_low);
  const high = Math.round(s.annual_savings_dkk_high);
  if (Math.abs(high - low) < 50) return `ca. ${low.toLocaleString("da-DK")} kr./år`;
  return `${low.toLocaleString("da-DK")}–${high.toLocaleString("da-DK")} kr./år`;
}

/** "2026–27" / "2026" for the leading run of years sharing the year-1 rate. */
function reducedSpan(start: number, end: number): string {
  return end > start ? `${start}–${String(end).slice(2)}` : `${start}`;
}

/**
 * Explains why year 1 differs from the lifetime average, derived from the
 * engine's per-year elafgift. Null when the scenario has no reduced period
 * (year 1 is not cheaper than the later years).
 */
export function elafgiftNote(result: SimulationResult): string | null {
  const rates = result.elafgift_dkk_kwh_by_year;
  const start = resultStartYear(result);
  if (start === null || !Array.isArray(rates) || rates.length < 2) return null;
  if (!rates.every((r) => typeof r === "number" && Number.isFinite(r))) return null;
  const first = rates[0];
  const later = rates[rates.length - 1];
  if (!(later - first > 0.01)) return null;
  let reducedYears = 1;
  while (reducedYears < rates.length && Math.abs(rates[reducedYears] - first) < 1e-9) reducedYears++;
  const fromYear = start + reducedYears;
  const ore = (v: number) => num(v * 100, 1);
  return (
    `Elafgiften er midlertidigt nedsat i ${reducedSpan(start, fromYear - 1)} (${ore(first)} øre/kWh). ` +
    `Fra ${fromYear} stiger den til ca. ${ore(later)} øre/kWh, og så stiger besparelsen.`
  );
}
