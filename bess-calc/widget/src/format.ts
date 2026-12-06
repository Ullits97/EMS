import { DICTS, type Lang } from "./i18n";

// Number/currency formatting via Intl. Always DKK; only the locale changes
// ("52.000 kr." in da-DK vs "DKK 52,000" in en-GB). The active language is
// module-level (set by App on every render via setFormatLanguage) so call
// sites keep the simple `dkk(v)` / `num(v)` signatures.
const LOCALES: Record<Lang, string> = { da: "da-DK", en: "en-GB" };

let current: Lang = "da";
let numberFmt = new Intl.NumberFormat(LOCALES.da);
let currencyFmt = makeCurrencyFmt("da");

function makeCurrencyFmt(lang: Lang): Intl.NumberFormat {
  return new Intl.NumberFormat(LOCALES[lang], {
    style: "currency",
    currency: "DKK",
    currencyDisplay: lang === "da" ? "symbol" : "code",
    minimumFractionDigits: 0,
    maximumFractionDigits: 0,
  });
}

export function setFormatLanguage(lang: Lang): void {
  if (lang === current) return;
  current = lang;
  numberFmt = new Intl.NumberFormat(LOCALES[lang]);
  currencyFmt = makeCurrencyFmt(lang);
}

/** Plain number in the active locale (e.g. kWh, chart ticks). */
export const num = (v: number): string => numberFmt.format(v);

export const dkk = (v: number): string => currencyFmt.format(Math.round(v));

export const years = (v: number): string =>
  v.toLocaleString(LOCALES[current], { maximumFractionDigits: 1 });

export function dkkInterval(low: number, high: number): string {
  const l = Math.round(low);
  const h = Math.round(high);
  if (Math.abs(h - l) < 50) return dkk(l);
  return `${dkk(l)} – ${dkk(h)}`;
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
