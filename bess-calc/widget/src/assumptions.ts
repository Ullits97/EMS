// Best-effort presentational heuristics over the engine's free-text
// assumptions[] strings (see engine texts.py catalogue). Coupled to the
// current wording in both languages: if that copy changes, these silently
// stop matching and the affected line just loses its visual emphasis — it
// still renders in the full assumptions list either way.

const CRITICAL_PREFIXES = ["ADVARSEL", "WARNING"]; // da, en
const UNVERIFIED_MARKERS = ["ikke verificeret", "not verified"]; // da, en

const isCritical = (a: string): boolean => CRITICAL_PREFIXES.some((p) => a.startsWith(p));
const isUnverified = (a: string): boolean => UNVERIFIED_MARKERS.some((m) => a.includes(m));

export function hasSyntheticWarning(assumptions: string[]): string | null {
  return assumptions.find(isCritical) ?? null;
}

export function unverifiedNotes(assumptions: string[]): string[] {
  return assumptions.filter(isUnverified);
}

export type AssumptionSeverity = "critical" | "warning" | "neutral";

export function assumptionSeverity(assumption: string): AssumptionSeverity {
  if (isCritical(assumption)) return "critical";
  if (isUnverified(assumption)) return "warning";
  return "neutral";
}
