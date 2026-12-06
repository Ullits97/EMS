// In-browser parser for household meter data (Eloverblik "Måledata" CSV).
//
// The raw file never leaves the browser: this module turns it into a compact
// series aligned to the engine's reference year (8760 hourly or 35040 15-min
// kWh values, same local-time slot order and DST structure as the reference
// index), which is the only thing sent to /simulate.
//
// Handles: delimiter detection (; , tab), quoted cells, decimal comma and
// Danish thousand separators, Danish/ISO timestamps (optionally with UTC
// offset), DST (23/25-hour days), duplicates, hourly vs 15-min resolution,
// gaps (profile-shape interpolation; rejected above 20 % missing) and periods
// not aligned to a calendar year (mapped onto the reference year by month/day,
// shifted at most 3 days so weekdays line up).

export type Resolution = "hour" | "quarter";

export interface MeterSummary {
  series: number[];
  resolution: Resolution;
  periodStart: string; // YYYY-MM-DD, first day of the 12-month window used
  periodEnd: string; // YYYY-MM-DD, last day of the window
  totalKwh: number;
  missingHours: number;
  missingFraction: number; // 0-1, of the slots expected in the window
  duplicates: number;
  monthlyKwh: number[]; // 12 values, reference-year months Jan..Dec
  warnings: string[]; // Danish, shown to the user
}

export class MeterDataError extends Error {}

export const MAX_MISSING_FRACTION = 0.2;
export const WARN_MISSING_FRACTION = 0.05;
const MAX_PLAUSIBLE_KW = 50; // mirrors engine meter_data.MAX_PLAUSIBLE_KW
const MAX_ANNUAL_KWH = 100_000;
const DAY_MS = 86_400_000;

// --- calendar helpers (all "local" dates are naive day numbers) -------------

/** Days since 1970-01-01 for a naive calendar date. */
function dayNum(y: number, m: number, d: number): number {
  return Math.round(Date.UTC(y, m - 1, d) / DAY_MS);
}

function fromDayNum(n: number): { y: number; m: number; d: number } {
  const dt = new Date(n * DAY_MS);
  return { y: dt.getUTCFullYear(), m: dt.getUTCMonth() + 1, d: dt.getUTCDate() };
}

/** 0 = Sunday … 6 = Saturday. */
function weekday(n: number): number {
  return (((n + 4) % 7) + 7) % 7;
}

function lastSunday(y: number, month: number): number {
  const last = dayNum(y, month + 1, 0); // day 0 of next month = last day of month
  return last - weekday(last);
}

/** Local day numbers of the spring-forward (02:00 skipped) and fall-back
 * (02:00 repeated) days in Europe/Copenhagen. */
function dstDays(y: number): { spring: number; fall: number } {
  return { spring: lastSunday(y, 3), fall: lastSunday(y, 10) };
}

function isoDate(n: number): string {
  const { y, m, d } = fromDayNum(n);
  return `${y}-${String(m).padStart(2, "0")}-${String(d).padStart(2, "0")}`;
}

/** Local slots of one day as [minuteOfDay, occurrence] in chronological order. */
function daySlots(day: number, step: number): [number, number][] {
  const { y } = fromDayNum(day);
  const { spring, fall } = dstDays(y);
  const out: [number, number][] = [];
  for (let min = 0; min < 1440; min += step) {
    const hour = Math.floor(min / 60);
    if (day === spring && hour === 2) continue;
    out.push([min, 0]);
    if (day === fall && hour === 2 && (min + step) % 60 === 0) {
      // after the last CEST slot of 02:xx, repeat the hour in CET
      for (let m2 = 120; m2 < 180; m2 += step) out.push([m2, 1]);
    }
  }
  return out;
}

// --- CSV / value / timestamp parsing ----------------------------------------

function splitLine(line: string, delim: string): string[] {
  const cells: string[] = [];
  let cur = "";
  let quoted = false;
  for (let i = 0; i < line.length; i++) {
    const ch = line[i];
    if (quoted) {
      if (ch === '"') {
        if (line[i + 1] === '"') {
          cur += '"';
          i++;
        } else quoted = false;
      } else cur += ch;
    } else if (ch === '"') quoted = true;
    else if (ch === delim) {
      cells.push(cur.trim());
      cur = "";
    } else cur += ch;
  }
  cells.push(cur.trim());
  return cells;
}

function detectDelimiter(lines: string[]): string {
  const sample = lines.slice(0, 5).join("\n");
  if (sample.includes(";")) return ";";
  if (sample.includes("\t")) return "\t";
  return ",";
}

/** Parses "0,123", "1.234,5", "0.123", "1,234.5" → number, else NaN. */
export function parseDanishNumber(raw: string): number {
  let s = raw.replace(/[\s ]/g, "");
  if (!/^-?[\d.,]+$/.test(s) || !/\d/.test(s)) return NaN;
  const lastComma = s.lastIndexOf(",");
  const lastDot = s.lastIndexOf(".");
  if (lastComma >= 0 && lastDot >= 0) {
    // the later separator is the decimal one
    s = lastComma > lastDot ? s.replace(/\./g, "").replace(",", ".") : s.replace(/,/g, "");
  } else if (lastComma >= 0) {
    s = s.replace(",", ".");
  }
  return Number(s);
}

interface LocalStamp {
  day: number; // local day number
  minute: number; // minute of day
  occurrence: number | null; // 0/1 when known (from an explicit UTC offset)
}

function cphFromUtc(utcMs: number): LocalStamp {
  const y = new Date(utcMs).getUTCFullYear();
  const { spring, fall } = dstDays(y);
  const dstStart = spring * DAY_MS + 3_600_000; // 01:00 UTC
  const dstEnd = fall * DAY_MS + 3_600_000;
  const dst = utcMs >= dstStart && utcMs < dstEnd;
  const local = utcMs + (dst ? 2 : 1) * 3_600_000;
  const day = Math.floor(local / DAY_MS);
  const minute = Math.round((local - day * DAY_MS) / 60_000);
  const occurrence = day === fall && minute >= 120 && minute < 180 ? (dst ? 0 : 1) : null;
  return { day, minute, occurrence };
}

const ISO_RE =
  /^(\d{4})-(\d{1,2})-(\d{1,2})(?:[T ](\d{1,2})[:.](\d{2})(?::(\d{2}))?(?:\.\d+)?\s*(Z|[+-]\d{2}:?\d{2})?)?$/i;
const DK_RE =
  /^(\d{1,2})[-./](\d{1,2})[-./](\d{4})(?:[ T]+(?:kl\.?\s*)?(\d{1,2})[:.](\d{2})(?:[:.](\d{2}))?)?$/i;

/** Parses Danish (dd-mm-yyyy, dd.mm.yyyy, dd/mm/yyyy) and ISO timestamps. */
export function parseTimestamp(raw: string): LocalStamp | null {
  // "2024-01-01 00:00 - 01:00" style intervals: keep the start
  const s = raw.split(/\s+-\s+/)[0].trim();
  let y: number, mo: number, d: number, h: number, mi: number;
  let offset: string | undefined;
  let m = ISO_RE.exec(s);
  if (m) {
    [y, mo, d] = [+m[1], +m[2], +m[3]];
    [h, mi] = [m[4] ? +m[4] : 0, m[5] ? +m[5] : 0];
    offset = m[7];
  } else {
    m = DK_RE.exec(s);
    if (!m) return null;
    [d, mo, y] = [+m[1], +m[2], +m[3]];
    [h, mi] = [m[4] ? +m[4] : 0, m[5] ? +m[5] : 0];
  }
  if (mo < 1 || mo > 12 || d < 1 || d > 31 || h > 24 || mi > 59) return null;
  const day = dayNum(y, mo, d);
  if (fromDayNum(day).m !== mo) return null; // e.g. 31-02
  if (offset) {
    let offMin = 0;
    if (offset.toUpperCase() !== "Z") {
      const sign = offset[0] === "-" ? -1 : 1;
      const digits = offset.slice(1).replace(":", "");
      offMin = sign * (+digits.slice(0, 2) * 60 + +digits.slice(2, 4));
    }
    const utc = day * DAY_MS + (h * 60 + mi - offMin) * 60_000;
    return cphFromUtc(utc);
  }
  // "24:00" end-of-day notation
  if (h === 24) return { day: day + 1, minute: mi, occurrence: null };
  return { day, minute: h * 60 + mi, occurrence: null };
}

// --- column detection ------------------------------------------------------

const TS_HEADER_PREFERRED = /(fra|start|from|begin)/i;
const TS_HEADER = /(dato|tid|time|date|periode|timestamp)/i;
const TS_HEADER_END = /(til|slut|\bto\b|end)/i;
const VALUE_HEADER = /(mængde|maengde|forbrug|kwh|værdi|vaerdi|quantity|amount|value|consumption)/i;

interface Columns {
  ts: number;
  value: number;
  headerRows: number;
  unitScale: number; // 0.001 when values are in Wh
}

function detectColumns(rows: string[][]): Columns {
  // header = leading rows without any timestamp-looking cell
  let headerRows = 0;
  while (headerRows < Math.min(rows.length, 10) && !rows[headerRows].some((c) => parseTimestamp(c))) {
    headerRows++;
  }
  const data = rows.slice(headerRows, headerRows + 50);
  if (data.length === 0) throw new MeterDataError("Filen indeholder ingen måleværdier.");
  const header = headerRows > 0 ? rows[headerRows - 1] : [];
  const width = Math.max(...data.map((r) => r.length));

  const isTsCol = (i: number) => data.every((r) => r[i] !== undefined && parseTimestamp(r[i]));
  const tsCandidates = [...Array(width).keys()].filter(isTsCol);
  if (tsCandidates.length === 0) {
    throw new MeterDataError("Kunne ikke finde en kolonne med dato og tidspunkt.");
  }
  const named = (re: RegExp) => tsCandidates.find((i) => re.test(header[i] ?? ""));
  const ts =
    named(TS_HEADER_PREFERRED) ??
    tsCandidates.find((i) => TS_HEADER.test(header[i] ?? "") && !TS_HEADER_END.test(header[i] ?? "")) ??
    tsCandidates[0];

  const isNumCol = (i: number) =>
    !tsCandidates.includes(i) &&
    data.every((r) => {
      const v = parseDanishNumber(r[i] ?? "");
      // meter point ids are 18-digit integers, never consumption values
      return Number.isFinite(v) && Math.abs(v) < 1e7;
    });
  const numCandidates = [...Array(width).keys()].filter(isNumCol);
  if (numCandidates.length === 0) {
    throw new MeterDataError("Kunne ikke finde en kolonne med forbrug i kWh.");
  }
  const value =
    numCandidates.find((i) => VALUE_HEADER.test(header[i] ?? "")) ??
    numCandidates[numCandidates.length - 1];

  const whUnit =
    /\(wh\)|\bwh\b/i.test(header[value] ?? "") && !/kwh/i.test(header[value] ?? "")
      ? true
      : data.some((r) => r.some((c) => /^wh$/i.test(c)));
  return { ts, value, headerRows, unitScale: whUnit ? 0.001 : 1 };
}

// --- main entry point --------------------------------------------------------

function slotKey(day: number, minute: number): number {
  return day * 1440 + minute;
}

/** Parse an Eloverblik-style CSV into a reference-year aligned series. */
export function parseMeterCsv(text: string, referenceYear: number): MeterSummary {
  const lines = text
    .replace(/^﻿/, "")
    .split(/\r?\n/)
    .filter((l) => l.trim() !== "");
  if (lines.length < 2) throw new MeterDataError("Filen er tom.");
  const delim = detectDelimiter(lines);
  const rows = lines.map((l) => splitLine(l, delim));
  const cols = detectColumns(rows);

  // local slot -> values by occurrence
  const values = new Map<number, number[]>();
  let duplicates = 0;
  let skipped = 0;
  let quarter = false;
  for (const row of rows.slice(cols.headerRows)) {
    const stamp = parseTimestamp(row[cols.ts] ?? "");
    const v = parseDanishNumber(row[cols.value] ?? "") * cols.unitScale;
    if (!stamp || !Number.isFinite(v)) {
      skipped++;
      continue;
    }
    if (v < 0) throw new MeterDataError("Filen indeholder negative værdier (produktion?).");
    if (stamp.minute % 60 !== 0) quarter = true;
    if (stamp.minute % 15 !== 0) throw new MeterDataError("Ukendt tidsopløsning i filen.");
    const { y } = fromDayNum(stamp.day);
    const { spring, fall } = dstDays(y);
    const hour = Math.floor(stamp.minute / 60);
    if (stamp.day === spring && hour === 2) {
      skipped++; // non-existent local hour
      continue;
    }
    const key = slotKey(stamp.day, stamp.minute);
    const list = values.get(key) ?? [];
    const repeatable = stamp.day === fall && hour === 2;
    if (stamp.occurrence !== null && repeatable) {
      if (list[stamp.occurrence] !== undefined) duplicates++;
      else list[stamp.occurrence] = v;
    } else if (list.length >= (repeatable ? 2 : 1)) {
      duplicates++; // keep the first value
    } else {
      list.push(v);
    }
    values.set(key, list);
  }
  if (values.size === 0) throw new MeterDataError("Filen indeholder ingen gyldige måleværdier.");
  if (skipped > Math.max(5, rows.length * 0.05)) {
    throw new MeterDataError("Mange linjer i filen kunne ikke læses — er det den rigtige fil?");
  }

  const step = quarter ? 15 : 60;
  const sph = 60 / step;
  // hourly rows in a 15-min file would be misread; require consistent grid
  const keys = [...values.keys()];
  const firstDay = Math.floor(Math.min(...keys) / 1440);
  const lastDay = Math.floor(Math.max(...keys) / 1440);

  // 12-month window ending on the last day with data
  const windowEnd = lastDay;
  const windowStart = windowEnd - 364;
  const warnings: string[] = [];
  if (firstDay < windowStart) {
    warnings.push("Filen dækker mere end 12 måneder — kun de seneste 12 måneder bruges.");
  }

  let expected = 0;
  let present = 0;
  for (let day = windowStart; day <= windowEnd; day++) {
    for (const [min, occ] of daySlots(day, step)) {
      expected++;
      if (values.get(slotKey(day, min))?.[occ] !== undefined) present++;
    }
  }
  const missingSlots = expected - present;
  const missingFraction = missingSlots / expected;
  if (missingFraction > MAX_MISSING_FRACTION) {
    throw new MeterDataError(
      `Der mangler for mange måleværdier (${Math.round(missingFraction * 100)} % af de seneste ` +
        "12 måneder). Hent timedata for et helt år og prøv igen.",
    );
  }

  // map every reference-year day onto a source day (same season and weekday)
  const refStart = dayNum(referenceYear, 1, 1);
  const refEnd = dayNum(referenceYear, 12, 31);
  const endYear = fromDayNum(windowEnd).y;
  const series: number[] = [];
  const slotOfDay: number[] = [];
  const dayType: number[] = [];
  const refMonth: number[] = [];
  for (let ref = refStart; ref <= refEnd; ref++) {
    const { m, d } = fromDayNum(ref);
    let src = NaN;
    for (const y of [endYear, endYear - 1]) {
      let cand = dayNum(y, m, d);
      if (fromDayNum(cand).m !== m) cand = dayNum(y, m, 28); // Feb 29 in a common year
      if (cand >= windowStart && cand <= windowEnd) src = cand;
    }
    if (Number.isNaN(src)) src = windowStart; // unreachable for a 365-day window
    let shift = (weekday(ref) - weekday(src) + 7) % 7;
    if (shift > 3) shift -= 7;
    src += shift;
    if (src > windowEnd) src -= 7;
    if (src < windowStart) src += 7;
    const wk = weekday(ref) === 0 || weekday(ref) === 6 ? 1 : 0;
    for (const [min, occ] of daySlots(ref, step)) {
      const list = values.get(slotKey(src, min));
      const v = list?.[occ] ?? list?.[0];
      series.push(v === undefined ? NaN : v);
      slotOfDay.push(min / step);
      dayType.push(wk);
      refMonth.push(m - 1);
    }
  }

  fillGaps(series, slotOfDay, dayType, 24 * sph);

  // compact + plausibility (mirrors the engine's validation)
  const maxSlot = MAX_PLAUSIBLE_KW / sph;
  const monthlyKwh = new Array(12).fill(0);
  let total = 0;
  for (let i = 0; i < series.length; i++) {
    const v = Math.round(series[i] * 10_000) / 10_000;
    if (v > maxSlot) {
      throw new MeterDataError(
        "Filen indeholder urealistisk høje værdier — er enheden kWh (ikke Wh)?",
      );
    }
    series[i] = v;
    total += v;
    monthlyKwh[refMonth[i]] += v;
  }
  if (total <= 0) throw new MeterDataError("Forbruget i filen summerer til 0 kWh.");
  if (total > MAX_ANNUAL_KWH) {
    throw new MeterDataError("Årsforbruget i filen er urealistisk højt — er enheden kWh?");
  }

  const missingHours = missingSlots / sph;
  if (missingSlots > 0) {
    const pct = (missingFraction * 100).toLocaleString("da-DK", { maximumFractionDigits: 1 });
    warnings.push(
      missingFraction <= WARN_MISSING_FRACTION
        ? `${formatHours(missingHours)} manglede (${pct} %) og er udfyldt ud fra dit typiske døgnforbrug.`
        : `Bemærk: ${pct} % af måleværdierne mangler (${formatHours(missingHours)}). De er ` +
            "udfyldt ud fra dit typiske døgnforbrug, men resultatet bliver mere usikkert.",
    );
  }
  if (duplicates > 0) {
    warnings.push(`${duplicates} dublerede måleværdier blev ignoreret.`);
  }

  return {
    series,
    resolution: quarter ? "quarter" : "hour",
    periodStart: isoDate(Math.max(windowStart, firstDay)),
    periodEnd: isoDate(windowEnd),
    totalKwh: total,
    missingHours,
    missingFraction,
    duplicates,
    monthlyKwh,
    warnings,
  };
}

function formatHours(h: number): string {
  const r = Math.round(h * 10) / 10;
  return `${r.toLocaleString("da-DK")} ${r === 1 ? "time" : "timer"}`;
}

/**
 * Fill NaN gaps in place by profile-shape interpolation: the gap follows the
 * household's typical value for that slot of the day (weekday/weekend), scaled
 * by a factor interpolated linearly between the known neighbours' own ratios
 * to that typical value.
 */
export function fillGaps(
  series: number[],
  slotOfDay: number[],
  dayType: number[],
  slotsPerDay: number,
): void {
  const sum = [new Array(slotsPerDay).fill(0), new Array(slotsPerDay).fill(0)];
  const cnt = [new Array(slotsPerDay).fill(0), new Array(slotsPerDay).fill(0)];
  let allSum = 0;
  let allCnt = 0;
  series.forEach((v, i) => {
    if (Number.isNaN(v)) return;
    sum[dayType[i]][slotOfDay[i]] += v;
    cnt[dayType[i]][slotOfDay[i]]++;
    allSum += v;
    allCnt++;
  });
  if (allCnt === 0) throw new MeterDataError("Filen indeholder ingen brugbare måleværdier.");
  const mean = allSum / allCnt;
  const typical = (i: number): number => {
    const t = dayType[i];
    const s = slotOfDay[i];
    if (cnt[t][s] > 0) return sum[t][s] / cnt[t][s];
    const o = 1 - t;
    return cnt[o][s] > 0 ? sum[o][s] / cnt[o][s] : mean;
  };
  const ratio = (i: number): number => {
    const t = typical(i);
    return t > 0 ? series[i] / t : 1;
  };

  const n = series.length;
  let i = 0;
  while (i < n) {
    if (!Number.isNaN(series[i])) {
      i++;
      continue;
    }
    let j = i;
    while (j < n && Number.isNaN(series[j])) j++;
    const left = i > 0 ? ratio(i - 1) : null;
    const right = j < n ? ratio(j) : null;
    const span = j - i + 1;
    for (let k = i; k < j; k++) {
      let r: number;
      if (left !== null && right !== null) r = left + ((right - left) * (k - i + 1)) / span;
      else r = left ?? right ?? 1;
      // long gaps drift back to the plain typical shape
      series[k] = Math.max(0, typical(k) * (j - i > 48 ? 1 : r));
    }
    i = j;
  }
}

/** Short Danish month labels for the sparkline. */
export const MONTH_LABELS = ["J", "F", "M", "A", "M", "J", "J", "A", "S", "O", "N", "D"];
