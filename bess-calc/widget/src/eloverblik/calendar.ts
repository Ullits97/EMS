// Danish local time (Europe/Copenhagen) without a time-zone library: CET (UTC+1)
// with CEST (UTC+2) from the last Sunday of March 01:00 UTC to the last Sunday
// of October 01:00 UTC (EU rule since 1996).

// The engine's reference year (data/reference/meta.json). Uploaded data is moved
// onto this calendar; engine/tests/test_custom_load.py checks the two agree.
export const REFERENCE_YEAR = 2025;

export const HOUR_MS = 3_600_000;
export const DAY_MS = 86_400_000;

export interface WallClock {
  y: number;
  m: number; // 1-12
  d: number;
  h: number;
  mi: number;
}

function lastSundayUtc(year: number, month: number): number {
  const last = new Date(Date.UTC(year, month, 0)); // last day of `month` (1-based)
  const day = last.getUTCDate() - last.getUTCDay();
  return Date.UTC(year, month - 1, day, 1, 0);
}

export function dstStartUtc(year: number): number {
  return lastSundayUtc(year, 3);
}

export function dstEndUtc(year: number): number {
  return lastSundayUtc(year, 10);
}

/** UTC offset of Copenhagen at a UTC instant [minutes]. */
export function offsetMinutes(utcMs: number): number {
  const y = new Date(utcMs).getUTCFullYear();
  return utcMs >= dstStartUtc(y) && utcMs < dstEndUtc(y) ? 120 : 60;
}

export function toWallClock(utcMs: number): WallClock {
  const t = new Date(utcMs + offsetMinutes(utcMs) * 60_000);
  return {
    y: t.getUTCFullYear(),
    m: t.getUTCMonth() + 1,
    d: t.getUTCDate(),
    h: t.getUTCHours(),
    mi: t.getUTCMinutes(),
  };
}

/**
 * UTC instant of a Danish wall-clock time. In the repeated autumn hour
 * (02:00-02:59 on the last Sunday of October) `second` selects the later
 * (CET) occurrence; a time in the skipped spring hour maps as CET.
 */
export function fromWallClock(w: WallClock, second = false): number {
  const naive = Date.UTC(w.y, w.m - 1, w.d, w.h, w.mi);
  const summer = naive - 120 * 60_000;
  const winter = naive - 60 * 60_000;
  const summerOk = offsetMinutes(summer) === 120;
  const winterOk = offsetMinutes(winter) === 60;
  if (summerOk && winterOk) return second ? winter : summer; // ambiguous
  if (summerOk) return summer;
  return winter;
}

/** Local midnight (as UTC ms) of the wall-clock date. */
export function localMidnight(y: number, m: number, d: number): number {
  return fromWallClock({ y, m, d, h: 0, mi: 0 });
}

/** Day of year 0..364 on a non-leap calendar (29 February counts as 28 February). */
export function seasonDay(m: number, d: number): number {
  const before = [0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334];
  return before[m - 1] + Math.min(d, m === 2 ? 28 : 31) - 1;
}

/** Weekday 0 = Monday … 6 = Sunday of a calendar date. */
export function weekday(y: number, m: number, d: number): number {
  return (new Date(Date.UTC(y, m - 1, d)).getUTCDay() + 6) % 7;
}

export function fmtDate(w: { y: number; m: number; d: number }): string {
  return `${String(w.d).padStart(2, "0")}.${String(w.m).padStart(2, "0")}.${w.y}`;
}
