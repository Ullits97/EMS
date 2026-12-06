import { DICTS, type Lang } from "./i18n";

// Number/currency formatting. Always DKK; only the locale changes
// ("52.000 kr." in Danish vs "DKK 52,000" in English). The active language is
// module-level (set by App on every render via setFormatLanguage) so call
// sites keep the simple `dkk(v)` / `num(v)` signatures.
//
// Typography: a non-breaking space between amount and unit, and a typographic
// minus (U+2212) for negative values.
const LOCALES: Record<Lang, string> = { da: "da-DK", en: "en-GB" };
const MINUS = "−";
const NBSP = " ";

let current: Lang = "da";

export function setFormatLanguage(lang: Lang): void {
  current = lang;
}

export function formatLanguage(): Lang {
  return current;
}

function signed(text: string): string {
  return text.replace(/^-/, MINUS);
}

/** Plain number in the active locale (e.g. kWh, chart ticks). */
export const num = (v: number, maxDecimals = 0): string =>
  signed(v.toLocaleString(LOCALES[current], { maximumFractionDigits: maxDecimals }));

// `|| 0` folds -0 (e.g. Math.round(-0.3)) into 0 so it never renders as "−0 kr.".
export const dkk = (v: number): string => {
  const rounded = Math.round(v) || 0;
  if (current === "da") return `${num(rounded)}${NBSP}kr.`;
  const amount = `DKK${NBSP}${num(Math.abs(rounded))}`;
  return rounded < 0 ? `${MINUS}${amount}` : amount;
};

export const years = (v: number): string => num(v, 1);

export const kwh = (v: number): string => `${num(v, 1)}${NBSP}kWh`;

export const kwp = (v: number): string => `${num(v, 1)}${NBSP}kWp`;

export function dkkInterval(low: number, high: number): string {
  const l = Math.round(Math.min(low, high));
  const h = Math.round(Math.max(low, high));
  if (Math.abs(h - l) < 50) return `${DICTS[current].approx} ${dkk(l)}`;
  return `${dkk(l)} – ${dkk(h)}`;
}

export function dkkPerYearInterval(low: number, high: number): string {
  return `${dkkInterval(low, high)}${DICTS[current].perYear}`;
}

export function paybackYearsText(
  low: number | null,
  high: number | null,
  neverText: string,
): string {
  const t = DICTS[current];
  if (low == null && high == null) return neverText;
  if (low != null && high != null) {
    return Math.abs(high - low) < 0.3
      ? `${t.approx} ${years(low)} ${t.yearsUnit}`
      : `${years(low)}–${years(high)} ${t.yearsUnit}`;
  }
  return `${years((low ?? high) as number)} ${t.yearsUnit} ${t.orMore}`;
}

/** PV orientation code (S, SE_SW, E_W) in the active language. */
export const orientationText = (code: string): string =>
  DICTS[current].orientations[code as keyof (typeof DICTS)["da"]["orientations"]] ?? code;

/** Engine consumption profile code in the active language. */
export const profileText = (code: string): string =>
  DICTS[current].profiles[code as keyof (typeof DICTS)["da"]["profiles"]] ?? code;

/** Tax scenario code in the active language. */
export const taxScenarioText = (code: string): string =>
  DICTS[current].taxScenarios[code as keyof (typeof DICTS)["da"]["taxScenarios"]] ?? code;
