// usability hook: colour headline figures by what they mean, not by position.
// The brand colour reads as "good news", so a battery that never pays back
// within its lifetime, or a negative net present value, is shown in the
// neutral text colour instead (the same rule the NPV headline already used).

const BASE = "bc-stat-value";
const NEUTRAL = "bc-stat-value bc-stat-value--negative";

/** Class for a payback figure: neutral when it never pays back (both bounds null). */
export function paybackValueClass(low: number | null, high: number | null): string {
  return low == null && high == null ? NEUTRAL : BASE;
}

/** Class for a net present value figure: neutral when it is negative. */
export function npvValueClass(npvDkk: number): string {
  return npvDkk < 0 ? NEUTRAL : BASE;
}
