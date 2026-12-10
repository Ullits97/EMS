// Turns parsed Eloverblik readings into the engine's custom load series:
// picks the latest 12 months, fills gaps, and moves the data onto the
// reference year's calendar with matching weekdays and Danish DST, at hourly
// (8760) or quarter-hourly (35040) resolution. See docs/eloverblik.md.

import {
  DAY_MS,
  REFERENCE_YEAR,
  type WallClock,
  localMidnight,
  seasonDay,
  toWallClock,
  weekday,
} from "./calendar";
import { EloverblikError, type MeterPoint } from "./parse";

export type PointRole = "consumption" | "export" | "ignore";

export interface PointInfo {
  id: string;
  label: string; // masked id, e.g. "…0017"
  totalKwh: number;
  resolutionMinutes: number;
  productionLike: boolean; // ~no energy at night: an export/production point
  firstMs: number;
  lastMs: number;
}

export interface LoadSummary {
  annualKwh: number;
  peakKw: number;
  avgByHour: number[]; // average kWh per clock hour 0-23 over the year
  periodFrom: WallClock;
  periodTo: WallClock; // last day included
  days: number;
  missingDays: number; // days without any data in the window (filled)
  filledHours: number; // hours filled in total (incl. missing days)
  estimatedHours: number; // readings marked "Estimeret"
  annualExportKwh: number | null;
  netLikely: boolean; // looks measured after own PV
}

export interface CustomLoad {
  seriesKwh: number[];
  exportSeriesKwh: number[] | null;
  resolutionMinutes: 15 | 60;
  summary: LoadSummary;
}

export const MIN_DAYS = 335; // ~11 months
const MIN = 60_000;

function resolutionOf(p: MeterPoint): number {
  const counts = new Map<number, number>();
  const r = p.readings;
  for (let i = 1; i < r.length; i++) {
    const d = (r[i].startMs - r[i - 1].startMs) / MIN;
    if (d > 0) counts.set(d, (counts.get(d) ?? 0) + 1);
  }
  if (!counts.size) return 60;
  return [...counts].reduce((a, b) => (b[1] > a[1] ? b : a))[0];
}

function localHour(ms: number): number {
  return toWallClock(ms).h;
}

export function describePoints(points: MeterPoint[]): PointInfo[] {
  return points.map((p) => {
    let total = 0;
    let night = 0;
    for (const r of p.readings) {
      if (r.kwh === null) continue;
      total += r.kwh;
      const h = localHour(r.startMs);
      if (h >= 22 || h < 4) night += r.kwh;
    }
    const res = resolutionOf(p);
    if (res > 60) {
      throw new EloverblikError(
        "Filen har dags- eller månedsværdier. Hent filen igen med tidsopløsning “Time” (eller “Kvarter”).",
      );
    }
    return {
      id: p.id,
      label: p.id.length > 4 ? `…${p.id.slice(-4)}` : p.id,
      totalKwh: total,
      resolutionMinutes: res,
      productionLike: total > 0 && night / total < 0.01,
      firstMs: p.readings[0]?.startMs ?? 0,
      lastMs: p.readings[p.readings.length - 1]?.startMs ?? 0,
    };
  });
}

/** Default roles: the largest consumption-like point, all production-like points. */
export function defaultRoles(infos: PointInfo[]): Record<string, PointRole> {
  const roles: Record<string, PointRole> = {};
  const cons = infos.filter((i) => !i.productionLike).sort((a, b) => b.totalKwh - a.totalKwh);
  for (const i of infos) roles[i.id] = i.productionLike ? "export" : "ignore";
  if (cons.length) roles[cons[0].id] = "consumption";
  return roles;
}

function addDays(w: WallClock, days: number): WallClock {
  const t = new Date(Date.UTC(w.y, w.m - 1, w.d) + days * DAY_MS);
  return { y: t.getUTCFullYear(), m: t.getUTCMonth() + 1, d: t.getUTCDate(), h: 0, mi: 0 };
}

interface Grid {
  values: Float64Array; // NaN = missing
  estimated: number; // hours of readings marked estimated
}

/** Sum of the points on a UTC grid of `res` minutes from `start` (NaN where any point is missing). */
function gridOf(points: MeterPoint[], infos: Map<string, PointInfo>, start: number, n: number, res: number): Grid {
  const total = new Float64Array(n);
  let estimated = 0;
  for (const p of points) {
    const sum = new Float64Array(n);
    const cnt = new Uint8Array(n);
    const perSlot = res / Math.min(res, infos.get(p.id)!.resolutionMinutes);
    for (const r of p.readings) {
      const i = Math.floor((r.startMs - start) / (res * MIN));
      if (i < 0 || i >= n || r.kwh === null) continue;
      sum[i] += r.kwh;
      cnt[i]++;
      if (r.estimated) estimated += infos.get(p.id)!.resolutionMinutes / 60; // hours
    }
    for (let i = 0; i < n; i++) {
      total[i] += cnt[i] ? (sum[i] * perSlot) / Math.min(cnt[i], perSlot) : NaN;
    }
  }
  return { values: total, estimated };
}

/** Fill missing slots from the same time ±1..4 weeks, else the slot-of-day mean. */
function fillGaps(v: Float64Array, slotOfDay: Uint16Array, spd: number): number {
  const n = v.length;
  const week = 7 * spd;
  const mean = new Float64Array(spd);
  const cnt = new Float64Array(spd);
  for (let i = 0; i < n; i++) {
    if (!Number.isNaN(v[i])) {
      mean[slotOfDay[i]] += v[i];
      cnt[slotOfDay[i]]++;
    }
  }
  for (let k = 0; k < spd; k++) mean[k] = cnt[k] ? mean[k] / cnt[k] : 0;
  const src = v.slice();
  let filled = 0;
  for (let i = 0; i < n; i++) {
    if (!Number.isNaN(src[i])) continue;
    let val = NaN;
    for (let k = 1; k <= 4 && Number.isNaN(val); k++) {
      if (i - k * week >= 0 && !Number.isNaN(src[i - k * week])) val = src[i - k * week];
      else if (i + k * week < n && !Number.isNaN(src[i + k * week])) val = src[i + k * week];
    }
    v[i] = Number.isNaN(val) ? mean[slotOfDay[i]] : val;
    filled++;
  }
  return filled;
}

interface DayProfile {
  season: number;
  wd: number;
  order: number; // days since window start (prefer recent on ties)
  load: Float64Array;
  exp: Float64Array | null;
}

/** Wall-clock day profiles: the repeated autumn hour averaged, the skipped spring hour interpolated. */
function dayProfiles(
  res: number,
  load: Float64Array,
  exp: Float64Array | null,
  walls: WallClock[],
): DayProfile[] {
  const spd = 1440 / res;
  const days = new Map<string, { w: WallClock; l: Float64Array; e: Float64Array; c: Uint8Array }>();
  for (let i = 0; i < load.length; i++) {
    const w = walls[i];
    const key = `${w.y}-${w.m}-${w.d}`;
    let day = days.get(key);
    if (!day) {
      day = { w, l: new Float64Array(spd), e: new Float64Array(spd), c: new Uint8Array(spd) };
      days.set(key, day);
    }
    const k = (w.h * 60 + w.mi) / res;
    day.l[k] += load[i];
    if (exp) day.e[k] += exp[i];
    day.c[k]++;
  }
  const first = Date.UTC(walls[0].y, walls[0].m - 1, walls[0].d);
  const out: DayProfile[] = [];
  for (const { w, l, e, c } of days.values()) {
    for (let k = 0; k < spd; k++) {
      if (c[k] > 1) {
        l[k] /= c[k];
        e[k] /= c[k];
      }
    }
    for (let k = 0; k < spd; k++) {
      if (c[k] > 0) continue;
      let a = k - 1;
      while (a >= 0 && c[a] === 0) a--;
      let b = k + 1;
      while (b < spd && c[b] === 0) b++;
      const pick = (arr: Float64Array) =>
        a >= 0 && b < spd ? arr[a] + ((arr[b] - arr[a]) * (k - a)) / (b - a) : a >= 0 ? arr[a] : arr[b];
      l[k] = pick(l);
      e[k] = pick(e);
    }
    out.push({
      season: seasonDay(w.m, w.d),
      wd: weekday(w.y, w.m, w.d),
      order: Math.round((Date.UTC(w.y, w.m - 1, w.d) - first) / DAY_MS),
      load: l,
      exp: exp ? e : null,
    });
  }
  return out;
}

const round4 = (v: number) => Math.round(v * 1e4) / 1e4;

/**
 * The custom load for the chosen points: latest ≤ 365 days, gaps filled,
 * moved onto REFERENCE_YEAR (each reference day takes the source day with the
 * same weekday nearest in season, ≤ 3 days away for a full year of data).
 */
export function buildCustomLoad(points: MeterPoint[], roles: Record<string, PointRole>): CustomLoad {
  const infoList = describePoints(points);
  const infos = new Map(infoList.map((i) => [i.id, i]));
  const cons = points.filter((p) => roles[p.id] === "consumption");
  const exps = points.filter((p) => roles[p.id] === "export");
  if (!cons.length) throw new EloverblikError("Vælg mindst ét målepunkt med forbrug.");
  const chosen = [...cons, ...exps];
  const res: 15 | 60 = chosen.some((p) => infos.get(p.id)!.resolutionMinutes > 15) ? 60 : 15;
  const spd = 1440 / res;

  // Window: whole local days, the latest 365 at most.
  const first = Math.min(...cons.map((p) => infos.get(p.id)!.firstMs));
  const last = Math.max(...cons.map((p) => infos.get(p.id)!.lastMs)) + res * MIN;
  const lastWall = toWallClock(last);
  const endMs = localMidnight(lastWall.y, lastWall.m, lastWall.d); // drops a partial last day
  const firstWall = toWallClock(first);
  let startMs = localMidnight(firstWall.y, firstWall.m, firstWall.d);
  if (startMs < first) {
    const next = addDays(firstWall, 1);
    startMs = localMidnight(next.y, next.m, next.d);
  }
  const yearBack = addDays(toWallClock(endMs), -365);
  startMs = Math.max(startMs, localMidnight(yearBack.y, yearBack.m, yearBack.d));
  const n = Math.max(0, Math.round((endMs - startMs) / (res * MIN)));

  const loadGrid = gridOf(cons, infos, startMs, n, res);
  const present = loadGrid.values.reduce((a, v) => a + (Number.isNaN(v) ? 0 : 1), 0);
  const coveredDays = present / spd;
  if (coveredDays < MIN_DAYS) {
    throw new EloverblikError(
      `Filen dækker kun ca. ${Math.floor(coveredDays)} dage med målinger. Hent mindst 11 måneder ` +
        "(helst de seneste 12 måneder) for at bruge dit eget forbrug.",
    );
  }

  const walls: WallClock[] = new Array(n);
  const slotOfDay = new Uint16Array(n);
  for (let i = 0; i < n; i++) {
    walls[i] = toWallClock(startMs + i * res * MIN);
    slotOfDay[i] = (walls[i].h * 60 + walls[i].mi) / res;
  }
  const missingDaySet = new Set<string>();
  const daySeen = new Map<string, boolean>();
  for (let i = 0; i < n; i++) {
    const key = `${walls[i].y}-${walls[i].m}-${walls[i].d}`;
    daySeen.set(key, (daySeen.get(key) ?? false) || !Number.isNaN(loadGrid.values[i]));
  }
  for (const [k, seen] of daySeen) if (!seen) missingDaySet.add(k);

  const filled = fillGaps(loadGrid.values, slotOfDay, spd);
  let expValues: Float64Array | null = null;
  if (exps.length) {
    expValues = gridOf(exps, infos, startMs, n, res).values;
    fillGaps(expValues, slotOfDay, spd);
  }

  // Net metering with PV: midday import in summer is mostly ~0.
  let mid = 0;
  let midLow = 0;
  for (let i = 0; i < n; i++) {
    const w = walls[i];
    if (w.m >= 4 && w.m <= 8 && w.h >= 11 && w.h <= 14) {
      mid++;
      if ((loadGrid.values[i] * 60) / res < 0.05) midLow++;
    }
  }
  const netLikely = exps.length > 0 || (mid > 0 && midLow / mid > 0.3);

  const profiles = dayProfiles(res, loadGrid.values, expValues, walls);
  const byWeekday: DayProfile[][] = [[], [], [], [], [], [], []];
  for (const p of profiles) byWeekday[p.wd].push(p);

  const series: number[] = [];
  const exportSeries: number[] | null = expValues ? [] : null;
  const refStart = localMidnight(REFERENCE_YEAR, 1, 1);
  const refEnd = localMidnight(REFERENCE_YEAR + 1, 1, 1);
  const chosenFor = new Map<string, DayProfile>();
  for (let t = refStart; t < refEnd; t += res * MIN) {
    const w = toWallClock(t);
    const key = `${w.m}-${w.d}`;
    let day = chosenFor.get(key);
    if (!day) {
      const r = seasonDay(w.m, w.d);
      let best: DayProfile | null = null;
      let bestDist = Infinity;
      for (const p of byWeekday[weekday(w.y, w.m, w.d)]) {
        const d = Math.abs(p.season - r);
        const dist = Math.min(d, 365 - d);
        if (dist < bestDist || (dist === bestDist && best !== null && p.order > best.order)) {
          best = p;
          bestDist = dist;
        }
      }
      day = best!;
      chosenFor.set(key, day);
    }
    const k = (w.h * 60 + w.mi) / res;
    series.push(round4(Math.max(day.load[k], 0)));
    if (exportSeries) exportSeries.push(round4(Math.max(day.exp![k], 0)));
  }

  const hourSum = new Array(24).fill(0);
  let annual = 0;
  let peak = 0;
  for (let i = 0; i < series.length; i++) {
    const v = series[i];
    annual += v;
    if (v > peak) peak = v;
    hourSum[toWallClock(refStart + i * res * MIN).h] += v;
  }
  const lastDay = addDays(toWallClock(endMs), -1);
  return {
    seriesKwh: series,
    exportSeriesKwh: exportSeries,
    resolutionMinutes: res,
    summary: {
      annualKwh: annual,
      peakKw: (peak * 60) / res,
      avgByHour: hourSum.map((s) => s / 365),
      periodFrom: toWallClock(startMs),
      periodTo: lastDay,
      days: daySeen.size,
      missingDays: missingDaySet.size,
      filledHours: (filled * res) / 60,
      estimatedHours: loadGrid.estimated,
      annualExportKwh: exportSeries ? exportSeries.reduce((a, v) => a + v, 0) : null,
      netLikely,
    },
  };
}
