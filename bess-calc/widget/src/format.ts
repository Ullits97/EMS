const MINUS = "−";

function signed(text: string): string {
  return text.replace(/^-/, MINUS);
}

export const num = (v: number, maxDecimals = 0): string =>
  signed(v.toLocaleString("da-DK", { maximumFractionDigits: maxDecimals }));

// `|| 0` folds -0 (e.g. Math.round(-0.3)) into 0 so it never renders as "−0 kr.".
export const dkk = (v: number): string => `${num(Math.round(v) || 0)}\u00a0kr.`;

export const years = (v: number): string => num(v, 1);

export const kwh = (v: number): string => `${num(v, 1)}\u00a0kWh`;

export const kwp = (v: number): string => `${num(v, 1)}\u00a0kWp`;

export function dkkInterval(low: number, high: number): string {
  const l = Math.round(Math.min(low, high));
  const h = Math.round(Math.max(low, high));
  if (Math.abs(h - l) < 50) return `ca. ${dkk(l)}`;
  return `${dkk(l)} – ${dkk(h)}`;
}

export function dkkPerYearInterval(low: number, high: number): string {
  return `${dkkInterval(low, high)}/år`;
}

export function paybackYearsText(
  low: number | null,
  high: number | null,
  neverText: string,
): string {
  if (low == null && high == null) return neverText;
  if (low != null && high != null) {
    return Math.abs(high - low) < 0.3 ? `ca. ${years(low)} år` : `${years(low)}–${years(high)} år`;
  }
  return `${years((low ?? high) as number)} år eller mere`;
}

const ORIENTATION_DA: Record<string, string> = {
  S: "Syd",
  SE_SW: "Sydøst/Sydvest",
  E_W: "Øst/Vest",
};

export const orientationDa = (code: string): string => ORIENTATION_DA[code] ?? code;

const PROFILE_DA: Record<string, string> = {
  base: "almindelig husstand",
  base_ev: "husstand med elbil",
  base_hp: "husstand med varmepumpe",
  base_ev_hp: "husstand med elbil og varmepumpe",
};

export const profileDa = (code: string): string => PROFILE_DA[code] ?? code;

const TAX_SCENARIO_DA: Record<string, string> = {
  low_2026_27: "Nedsat elafgift 2026–27, derefter fuld sats",
  normalized_post_2027: "Fuld elafgift alle år",
};

export const taxScenarioDa = (code: string): string => TAX_SCENARIO_DA[code] ?? code;
