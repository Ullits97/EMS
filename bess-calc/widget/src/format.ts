export const dkk = (v: number): string => `${Math.round(v).toLocaleString("da-DK")} kr.`;

// Plain Danish number (decimal comma, thousands dot), e.g. 7.5 -> "7,5".
export const num = (v: number, maxDecimals = 1): string =>
  v.toLocaleString("da-DK", { maximumFractionDigits: maxDecimals });

// Python f"{v:.Nf}" with a decimal comma: exact binary ties round half-even
// (0.125 -> "0,12"), so a number matches the engine's own Danish text.
export function pyNum(v: number, decimals: number): string {
  const j = v * 2 ** (decimals + 1);
  const tie = Number.isInteger(j) && j % 2 !== 0 && Number.isSafeInteger(j * 5 ** decimals);
  let text = v.toFixed(decimals);
  if (tie) {
    let q = Math.floor(Math.abs(v) * 10 ** decimals);
    if (q % 2 === 1) q += 1;
    text = (v < 0 ? "-" : "") + (q / 10 ** decimals).toFixed(decimals);
  }
  return text.replace(".", ",");
}

export const years =(v: number): string =>
  v.toLocaleString("da-DK", { maximumFractionDigits: 1 });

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
  if (low == null && high == null) return neverText;
  if (low != null && high != null) {
    return Math.abs(high - low) < 0.3 ? `ca. ${years(low)} år` : `${years(low)}–${years(high)} år`;
  }
  return `${years((low ?? high) as number)} år eller mere`;
}
