// Year-1 operation series ("Drift over året"): payload of
// POST /api/v1/simulate/timeseries (engine: besscalc/timeseries.py) and its
// decoding into typed arrays plus the local-time lookups the charts need.

export type StrategyKey = "self_consumption" | "price_optimized" | "optimal";

export const SERIES_KEYS = [
  "charge_pv_kwh",
  "charge_grid_kwh",
  "discharge_kwh",
  "import_kwh",
  "export_kwh",
  "soc_kwh",
] as const;
export type StrategySeriesKey = (typeof SERIES_KEYS)[number];

export interface StrategySummary {
  charge_kwh: number;
  charge_pv_kwh: number;
  charge_grid_kwh: number;
  discharge_kwh: number;
  import_kwh: number;
  export_kwh: number;
  losses_kwh: number;
  equivalent_full_cycles: number;
  soc_end_kwh: number;
}

export interface TimeseriesPayload {
  format: number;
  encoding: "delta-int";
  units: { energy_kwh: number; price_dkk_kwh: number };
  start: string;
  timezone: string;
  step_minutes: number;
  n: number;
  day_starts: number[];
  reference_year: number;
  year: number;
  battery: {
    capacity_kwh: number;
    soc_min_kwh: number;
    soc_max_kwh: number;
    charge_power_kw: number;
    discharge_power_kw: number;
    roundtrip_efficiency: number;
  };
  totals: { pv_kwh: number; load_kwh: number };
  series: Record<"pv_kwh" | "load_kwh" | "buy_dkk_kwh" | "sell_dkk_kwh", number[]>;
  strategies: Partial<
    Record<
      StrategyKey,
      { label_da: string; summary: StrategySummary; series: Record<StrategySeriesKey, number[]> }
    >
  >;  /** ancillary hook: present when the series show the dispatch with a reservation. */
  ancillary?: {
    reserved_kw: number;
    reserved_hours: number;
    activation_up_kwh: number;
    activation_down_kwh: number;
  };
}

/** One strategy's decoded series: kWh per 15-min step (SoC: stored kWh). */
export interface StrategyData {
  key: StrategyKey;
  label: string;
  summary: StrategySummary;
  chargePv: Float64Array;
  chargeGrid: Float64Array;
  discharge: Float64Array;
  imp: Float64Array;
  exp: Float64Array;
  soc: Float64Array;
}

export interface OperationData {
  n: number;
  stepHours: number;
  startMs: number; // UTC epoch ms of step 0
  year: number; // simulation year 1 (prices/taxes)
  referenceYear: number; // calendar of the PV/load/spot data
  dayStarts: number[]; // first step of each local day (+ n at the end)
  /** Local (Danish) clock per step: minutes since local midnight. */
  minuteOfDay: Int16Array;
  /** Local day index (0-based) per step. */
  dayOf: Int16Array;
  /** Local month (0-11) of each day. */
  monthOfDay: Int8Array;
  /** Local weekday (0 = Monday) of each day. */
  weekdayOfDay: Int8Array;
  /** Local day of month (1-31) of each day. */
  dateOfDay: Int8Array;
  pv: Float64Array;
  load: Float64Array;
  buy: Float64Array;
  sell: Float64Array;
  capacityKwh: number;
  socMinKwh: number;
  socMaxKwh: number;
  roundtripEfficiency: number;
  /** ancillary hook: reserved kW and hours/year when the dispatch has a reservation. */
  ancillary: { reservedKw: number; reservedHours: number } | null;
  strategies: Partial<Record<StrategyKey, StrategyData>>;
}

/** Delta-int decoding: running sum of the integers, times `unit`. */
export function decodeDelta(values: number[], unit: number): Float64Array {
  const out = new Float64Array(values.length);
  let acc = 0;
  for (let i = 0; i < values.length; i++) {
    acc += values[i];
    out[i] = acc * unit;
  }
  return out;
}

// --- Danish local time (Europe/Copenhagen: CET/CEST, EU rules) ---------------

function lastSundayUtc(year: number, month: number): number {
  const last = new Date(Date.UTC(year, month + 1, 0));
  return Date.UTC(year, month, last.getUTCDate() - last.getUTCDay(), 1); // 01:00 UTC
}

/** UTC offset of Danish local time in minutes (60 or 120) at an instant. */
export function copenhagenOffsetMinutes(utcMs: number): number {
  const year = new Date(utcMs).getUTCFullYear();
  const dstStart = lastSundayUtc(year, 2);
  const dstEnd = lastSundayUtc(year, 9);
  return utcMs >= dstStart && utcMs < dstEnd ? 120 : 60;
}

/** Local wall-clock parts of an instant (via a UTC-shifted Date). */
export function localParts(utcMs: number): {
  year: number;
  month: number;
  date: number;
  weekday: number;
  hour: number;
  minute: number;
  offset: number;
} {
  const offset = copenhagenOffsetMinutes(utcMs);
  const d = new Date(utcMs + offset * 60_000);
  return {
    year: d.getUTCFullYear(),
    month: d.getUTCMonth(),
    date: d.getUTCDate(),
    weekday: (d.getUTCDay() + 6) % 7,
    hour: d.getUTCHours(),
    minute: d.getUTCMinutes(),
    offset,
  };
}

export function decodePayload(p: TimeseriesPayload): OperationData {
  const n = p.n;
  const e = p.units.energy_kwh;
  const pr = p.units.price_dkk_kwh;
  const stepMs = p.step_minutes * 60_000;
  const startMs = Date.parse(p.start);
  const minuteOfDay = new Int16Array(n);
  const dayOf = new Int16Array(n);
  const dayStarts = [...p.day_starts, n];
  const days = p.day_starts.length;
  const monthOfDay = new Int8Array(days);
  const weekdayOfDay = new Int8Array(days);
  const dateOfDay = new Int8Array(days);
  for (let d = 0; d < days; d++) {
    const lp = localParts(startMs + dayStarts[d] * stepMs);
    monthOfDay[d] = lp.month;
    weekdayOfDay[d] = lp.weekday;
    dateOfDay[d] = lp.date;
    for (let t = dayStarts[d]; t < dayStarts[d + 1]; t++) {
      const l = localParts(startMs + t * stepMs);
      minuteOfDay[t] = l.hour * 60 + l.minute;
      dayOf[t] = d;
    }
  }
  const strategies: OperationData["strategies"] = {};
  for (const [key, s] of Object.entries(p.strategies)) {
    if (!s) continue;
    strategies[key as StrategyKey] = {
      key: key as StrategyKey,
      label: s.label_da,
      summary: s.summary,
      chargePv: decodeDelta(s.series.charge_pv_kwh, e),
      chargeGrid: decodeDelta(s.series.charge_grid_kwh, e),
      discharge: decodeDelta(s.series.discharge_kwh, e),
      imp: decodeDelta(s.series.import_kwh, e),
      exp: decodeDelta(s.series.export_kwh, e),
      soc: decodeDelta(s.series.soc_kwh, e),
    };
  }
  return {
    n,
    stepHours: p.step_minutes / 60,
    startMs,
    year: p.year,
    referenceYear: p.reference_year,
    dayStarts,
    minuteOfDay,
    dayOf,
    monthOfDay,
    weekdayOfDay,
    dateOfDay,
    pv: decodeDelta(p.series.pv_kwh, e),
    load: decodeDelta(p.series.load_kwh, e),
    buy: decodeDelta(p.series.buy_dkk_kwh, pr),
    sell: decodeDelta(p.series.sell_dkk_kwh, pr),
    capacityKwh: p.battery.capacity_kwh,
    socMinKwh: p.battery.soc_min_kwh,
    socMaxKwh: p.battery.soc_max_kwh,
    roundtripEfficiency: p.battery.roundtrip_efficiency,
    ancillary: p.ancillary
      ? { reservedKw: p.ancillary.reserved_kw, reservedHours: p.ancillary.reserved_hours }
      : null,
    strategies,
  };
}
