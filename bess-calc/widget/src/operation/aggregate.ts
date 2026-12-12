// Aggregation of the 15-min operation series for the charts: view windows
// (year / month / week / day), buckets (day / hour / step), monthly totals and
// the text summary. Pure functions (unit-tested in aggregate.test.ts).
import type { OperationData, StrategyData } from "./data";

export type ZoomLevel = "year" | "month" | "week" | "day";
export const ZOOM_LEVELS: ZoomLevel[] = ["year", "month", "week", "day"];

export const MONTHS_DA = [
  "januar", "februar", "marts", "april", "maj", "juni",
  "juli", "august", "september", "oktober", "november", "december",
];
export const MONTHS_SHORT_DA = [
  "jan.", "feb.", "mar.", "apr.", "maj", "jun.", "jul.", "aug.", "sep.", "okt.", "nov.", "dec.",
];
export const WEEKDAYS_SHORT_DA = ["man.", "tir.", "ons.", "tor.", "fre.", "lør.", "søn."];

export interface View {
  level: ZoomLevel;
  /** First local day of the window (0-based day index). */
  day: number;
}

/** [first day, end day) of a view window. */
export function viewDays(data: OperationData, view: View): [number, number] {
  const days = data.dayStarts.length - 1;
  const clampDay = Math.max(0, Math.min(days - 1, view.day));
  switch (view.level) {
    case "year":
      return [0, days];
    case "month": {
      const m = data.monthOfDay[clampDay];
      let a = clampDay;
      while (a > 0 && data.monthOfDay[a - 1] === m) a--;
      let b = clampDay + 1;
      while (b < days && data.monthOfDay[b] === m) b++;
      return [a, b];
    }
    case "week": {
      const a = Math.max(0, clampDay - data.weekdayOfDay[clampDay]);
      return [a, Math.min(days, a + 7 - (a === 0 ? data.weekdayOfDay[0] : 0))];
    }
    case "day":
      return [clampDay, clampDay + 1];
  }
}

/** The view one unit earlier (-1) or later (+1), or null at the year's edge. */
export function panView(data: OperationData, view: View, dir: -1 | 1): View | null {
  if (view.level === "year") return null;
  const days = data.dayStarts.length - 1;
  const [a, b] = viewDays(data, view);
  const next = dir < 0 ? a - 1 : b;
  if (next < 0 || next >= days) return null;
  return { level: view.level, day: next };
}

/** Zoom one level in (towards `day`, default the window's first day) or out. */
export function zoomView(data: OperationData, view: View, dir: -1 | 1, day?: number): View {
  const i = ZOOM_LEVELS.indexOf(view.level) + (dir > 0 ? 1 : -1);
  const level = ZOOM_LEVELS[Math.max(0, Math.min(ZOOM_LEVELS.length - 1, i))];
  const [a] = viewDays(data, view);
  return { level, day: day ?? a };
}

export function viewTitle(data: OperationData, view: View): string {
  const [a, b] = viewDays(data, view);
  const d0 = `${data.dateOfDay[a]}. ${MONTHS_SHORT_DA[data.monthOfDay[a]]}`;
  switch (view.level) {
    case "year":
      return `Hele året`;
    case "month":
      return `${MONTHS_DA[data.monthOfDay[a]][0].toUpperCase()}${MONTHS_DA[data.monthOfDay[a]].slice(1)}`;
    case "week":
      return `${d0} – ${data.dateOfDay[b - 1]}. ${MONTHS_SHORT_DA[data.monthOfDay[b - 1]]}`;
    case "day":
      return `${WEEKDAYS_SHORT_DA[data.weekdayOfDay[a]]} ${d0}`;
  }
}

/** Bucket boundaries (step indices, ascending, first = window start, last =
 * window end) for a view: days for the year, hours for a month, steps else. */
export function bucketBounds(data: OperationData, view: View): number[] {
  const [a, b] = viewDays(data, view);
  const t0 = data.dayStarts[a];
  const t1 = data.dayStarts[b];
  if (view.level === "year") return data.dayStarts.slice(a, b + 1);
  const width = view.level === "month" ? 4 : 1;
  const out: number[] = [];
  for (let t = t0; t < t1; t += width) out.push(t);
  out.push(t1);
  return out;
}

export interface Buckets {
  bounds: number[]; // length k + 1
  /** Mean power [kW] per bucket. */
  pv: Float64Array;
  load: Float64Array;
  imp: Float64Array;
  exp: Float64Array;
  chargePv: Float64Array;
  chargeGrid: Float64Array;
  discharge: Float64Array;
  /** SoC [% of nominal capacity]: min / mean / max per bucket. */
  socMin: Float64Array;
  socMean: Float64Array;
  socMax: Float64Array;
  /** Buy price [kr./kWh]: min / mean / max; sell price: mean. */
  buyMin: Float64Array;
  buyMean: Float64Array;
  buyMax: Float64Array;
  sellMean: Float64Array;
}

export function aggregate(data: OperationData, s: StrategyData, bounds: number[]): Buckets {
  const k = bounds.length - 1;
  const f = () => new Float64Array(k);
  const out: Buckets = {
    bounds,
    pv: f(), load: f(), imp: f(), exp: f(), chargePv: f(), chargeGrid: f(), discharge: f(),
    socMin: f(), socMean: f(), socMax: f(), buyMin: f(), buyMean: f(), buyMax: f(), sellMean: f(),
  };
  const toKw = 1 / data.stepHours;
  const pct = 100 / data.capacityKwh;
  for (let i = 0; i < k; i++) {
    const a = bounds[i];
    const b = bounds[i + 1];
    const m = b - a;
    let pv = 0, load = 0, imp = 0, exp = 0, cpv = 0, cg = 0, dis = 0, soc = 0, buy = 0, sell = 0;
    let sMin = Infinity, sMax = -Infinity, bMin = Infinity, bMax = -Infinity;
    for (let t = a; t < b; t++) {
      pv += data.pv[t];
      load += data.load[t];
      imp += s.imp[t];
      exp += s.exp[t];
      cpv += s.chargePv[t];
      cg += s.chargeGrid[t];
      dis += s.discharge[t];
      const so = s.soc[t];
      soc += so;
      if (so < sMin) sMin = so;
      if (so > sMax) sMax = so;
      const bu = data.buy[t];
      buy += bu;
      if (bu < bMin) bMin = bu;
      if (bu > bMax) bMax = bu;
      sell += data.sell[t];
    }
    const kw = toKw / m;
    out.pv[i] = pv * kw;
    out.load[i] = load * kw;
    out.imp[i] = imp * kw;
    out.exp[i] = exp * kw;
    out.chargePv[i] = cpv * kw;
    out.chargeGrid[i] = cg * kw;
    out.discharge[i] = dis * kw;
    out.socMin[i] = sMin * pct;
    out.socMean[i] = (soc / m) * pct;
    out.socMax[i] = sMax * pct;
    out.buyMin[i] = bMin;
    out.buyMean[i] = buy / m;
    out.buyMax[i] = bMax;
    out.sellMean[i] = sell / m;
  }
  return out;
}

export interface MonthRow {
  month: number;
  pvKwh: number;
  loadKwh: number;
  chargeKwh: number;
  chargePvKwh: number;
  chargeGridKwh: number;
  dischargeKwh: number;
  cycles: number;
  pvSelfKwh: number; // PV used in the house or stored (PV - export)
  importKwh: number;
  exportKwh: number;
}

/** Energy totals per local month. Cycles = discharged energy (storage side)
 * / usable capacity, as the engine counts equivalent full cycles. */
export function monthly(data: OperationData, s: StrategyData, roundtripEfficiency: number): MonthRow[] {
  const rows: MonthRow[] = Array.from({ length: 12 }, (_, month) => ({
    month, pvKwh: 0, loadKwh: 0, chargeKwh: 0, chargePvKwh: 0, chargeGridKwh: 0, dischargeKwh: 0,
    cycles: 0, pvSelfKwh: 0, importKwh: 0, exportKwh: 0,
  }));
  for (let t = 0; t < data.n; t++) {
    const r = rows[data.monthOfDay[data.dayOf[t]]];
    r.pvKwh += data.pv[t];
    r.loadKwh += data.load[t];
    r.chargePvKwh += s.chargePv[t];
    r.chargeGridKwh += s.chargeGrid[t];
    r.dischargeKwh += s.discharge[t];
    r.importKwh += s.imp[t];
    r.exportKwh += s.exp[t];
  }
  const usable = data.socMaxKwh - data.socMinKwh;
  const eff = Math.sqrt(roundtripEfficiency);
  for (const r of rows) {
    r.chargeKwh = r.chargePvKwh + r.chargeGridKwh;
    r.pvSelfKwh = r.pvKwh - r.exportKwh;
    r.cycles = usable > 0 ? r.dischargeKwh / eff / usable : 0;
  }
  return rows;
}

const nf = (v: number, d = 0) =>
  v.toLocaleString("da-DK", { maximumFractionDigits: d, minimumFractionDigits: d });

/** Plain-language summary of a strategy's year (text alternative to the charts). */
export function summaryText(
  data: OperationData,
  s: StrategyData,
  rows: MonthRow[],
  yearLabel: string,
): string {
  const sum = s.summary;
  const pvShare = sum.charge_kwh > 0 ? (100 * sum.charge_pv_kwh) / sum.charge_kwh : 0;
  const busiest = rows.reduce((a, b) => (b.dischargeKwh > a.dischargeKwh ? b : a));
  const quietest = rows.reduce((a, b) => (b.dischargeKwh < a.dischargeKwh ? b : a));
  let socSum = 0;
  let full = 0;
  const top = data.socMaxKwh - 0.01;
  for (let t = 0; t < data.n; t++) {
    socSum += s.soc[t];
    if (s.soc[t] >= top) full++;
  }
  const avgPct = (100 * socSum) / data.n / data.capacityKwh;
  const parts = [
    `${s.label}, ${yearLabel}: batteriet lader ${nf(sum.charge_kwh)} kWh op` +
      (sum.charge_kwh > 0
        ? ` (${nf(pvShare)} % fra solceller, ${nf(100 - pvShare)} % fra nettet)`
        : "") +
      ` og leverer ${nf(sum.discharge_kwh)} kWh til huset – ca. ${nf(sum.equivalent_full_cycles)} fulde cyklusser.`,
    `Tabet i batteriet er ${nf(sum.losses_kwh)} kWh.`,
  ];
  if (sum.discharge_kwh > 0) {
    parts.push(
      `Mest aktivt i ${MONTHS_DA[busiest.month]} (${nf(busiest.dischargeKwh)} kWh afladet), ` +
        `mindst i ${MONTHS_DA[quietest.month]} (${nf(quietest.dischargeKwh)} kWh).`,
    );
  }
  parts.push(
    `Gennemsnitlig ladetilstand ${nf(avgPct)} %; fuldt opladet ${nf((100 * full) / data.n)} % af tiden.`,
    `Køb fra nettet ${nf(sum.import_kwh)} kWh, salg til nettet ${nf(sum.export_kwh)} kWh.`,
  );
  return parts.join(" ");
}
