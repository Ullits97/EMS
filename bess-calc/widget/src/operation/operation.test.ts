import { describe, expect, it } from "vitest";
import {
  copenhagenOffsetMinutes,
  decodeDelta,
  decodePayload,
  type TimeseriesPayload,
} from "./data";
import {
  aggregate,
  bucketBounds,
  monthly,
  panView,
  summaryText,
  viewDays,
  viewTitle,
  zoomView,
} from "./aggregate";
import { buildCsv, csvFileName, csvNumber, CSV_HEADER } from "./csv";
import { niceTicks } from "./canvas";
import { readoutFor, tickDecimals } from "./TimeChart";

const enc = (values: number[], unit: number) => {
  const q = values.map((v) => Math.round(v / unit));
  return q.map((v, i) => (i === 0 ? v : v - q[i - 1]));
};

// Three local days around the spring DST change: 29 Mar (96 steps),
// 30 Mar (92: 02:00 -> 03:00), 31 Mar (96).
const DAY_STARTS = [0, 96, 188];
const N = 284;

function fakePayload(): TimeseriesPayload {
  const pv: number[] = [];
  const load: number[] = [];
  const buy: number[] = [];
  const cpv: number[] = [];
  const cg: number[] = [];
  const dis: number[] = [];
  const imp: number[] = [];
  const exp: number[] = [];
  const soc: number[] = [];
  let s = 1;
  for (let t = 0; t < N; t++) {
    const p = t % 96 >= 40 && t % 96 < 60 ? 1.0 : 0; // kWh per step
    const l = 0.25;
    let c = 0;
    let d = 0;
    if (p > l && s < 9.5) c = Math.min(p - l, 0.5);
    else if (p < l && s > 1.2) d = 0.2;
    s += c * 0.95 - d / 0.95;
    pv.push(p);
    load.push(l);
    buy.push(t < 96 ? 1.5 : -0.05);
    cpv.push(c);
    cg.push(0);
    dis.push(d);
    imp.push(Math.max(l - p, 0) - d);
    exp.push(Math.max(p - l, 0) - c);
    soc.push(s);
  }
  return {
    format: 1,
    encoding: "delta-int",
    units: { energy_kwh: 0.001, price_dkk_kwh: 0.0001 },
    start: "2025-03-29T00:00:00+01:00",
    timezone: "Europe/Copenhagen",
    step_minutes: 15,
    n: N,
    day_starts: DAY_STARTS,
    reference_year: 2025,
    year: 2026,
    battery: {
      capacity_kwh: 10,
      soc_min_kwh: 1,
      soc_max_kwh: 10,
      charge_power_kw: 5,
      discharge_power_kw: 5,
      roundtrip_efficiency: 0.9025,
    },
    totals: { pv_kwh: pv.reduce((a, b) => a + b, 0), load_kwh: N * 0.25 },
    series: {
      pv_kwh: enc(pv, 0.001),
      load_kwh: enc(load, 0.001),
      buy_dkk_kwh: enc(buy, 0.0001),
      sell_dkk_kwh: enc(buy.map((b) => b - 1), 0.0001),
    },
    strategies: {
      price_optimized: {
        label_da: "Prisoptimeret styring",
        summary: {
          charge_kwh: cpv.reduce((a, b) => a + b, 0),
          charge_pv_kwh: cpv.reduce((a, b) => a + b, 0),
          charge_grid_kwh: 0,
          discharge_kwh: dis.reduce((a, b) => a + b, 0),
          import_kwh: imp.reduce((a, b) => a + b, 0),
          export_kwh: exp.reduce((a, b) => a + b, 0),
          losses_kwh: 1.5,
          equivalent_full_cycles: 0.5,
          soc_end_kwh: s,
        },
        series: {
          charge_pv_kwh: enc(cpv, 0.001),
          charge_grid_kwh: enc(cg, 0.001),
          discharge_kwh: enc(dis, 0.001),
          import_kwh: enc(imp, 0.001),
          export_kwh: enc(exp, 0.001),
          soc_kwh: enc(soc, 0.001),
        },
      },
    },
  };
}

describe("decoding", () => {
  it("delta-int round trip", () => {
    const v = [0.25, 0.5, 0.125, 0, 3.999];
    expect(Array.from(decodeDelta(enc(v, 0.001), 0.001)).map((x) => +x.toFixed(6))).toEqual(v);
  });

  it("Danish UTC offset follows the EU DST rule", () => {
    expect(copenhagenOffsetMinutes(Date.UTC(2025, 2, 30, 0, 59))).toBe(60);
    expect(copenhagenOffsetMinutes(Date.UTC(2025, 2, 30, 1, 0))).toBe(120);
    expect(copenhagenOffsetMinutes(Date.UTC(2025, 9, 26, 0, 59))).toBe(120);
    expect(copenhagenOffsetMinutes(Date.UTC(2025, 9, 26, 1, 0))).toBe(60);
    expect(copenhagenOffsetMinutes(Date.UTC(2025, 0, 1))).toBe(60);
  });

  it("maps steps to local clock, day and month across the DST jump", () => {
    const d = decodePayload(fakePayload());
    expect(d.n).toBe(N);
    expect(d.dayStarts).toEqual([0, 96, 188, 284]);
    expect(d.minuteOfDay[96 + 7]).toBe(105); // 01:45
    expect(d.minuteOfDay[96 + 8]).toBe(180); // 03:00 (02:xx skipped)
    expect(d.dayOf[187]).toBe(1);
    expect(d.dayOf[188]).toBe(2);
    expect(Array.from(d.monthOfDay)).toEqual([2, 2, 2]);
    expect(Array.from(d.dateOfDay)).toEqual([29, 30, 31]);
    expect(d.weekdayOfDay[0]).toBe(5); // Saturday
    expect(d.strategies.price_optimized?.soc[N - 1]).toBeCloseTo(
      fakePayload().strategies.price_optimized!.summary.soc_end_kwh,
      2,
    );
  });
});

describe("aggregation and views", () => {
  const data = decodePayload(fakePayload());
  const s = data.strategies.price_optimized!;

  it("year view buckets by local day and conserves energy", () => {
    const bounds = bucketBounds(data, { level: "year", day: 0 });
    expect(bounds).toEqual([0, 96, 188, 284]);
    const b = aggregate(data, s, bounds);
    let pvKwh = 0;
    for (let i = 0; i < 3; i++) pvKwh += b.pv[i] * (bounds[i + 1] - bounds[i]) * 0.25;
    expect(pvKwh).toBeCloseTo(data.pv.reduce((a, v) => a + v, 0), 6);
    // kW = kWh per step * 4: a constant 0.25 kWh load is 1 kW.
    expect(b.load[1]).toBeCloseTo(1, 9);
    expect(b.buyMax[0]).toBeCloseTo(1.5, 6);
    expect(b.buyMin[2]).toBeCloseTo(-0.05, 6);
    expect(b.socMax[0]).toBeGreaterThanOrEqual(b.socMean[0]);
    expect(b.socMin[0]).toBeLessThanOrEqual(b.socMean[0]);
  });

  it("month view uses hours, week and day views use 15-min steps", () => {
    expect(bucketBounds(data, { level: "month", day: 1 }).length - 1).toBe(Math.ceil(N / 4));
    expect(bucketBounds(data, { level: "day", day: 1 })).toHaveLength(93);
    const week = bucketBounds(data, { level: "week", day: 1 });
    expect(week[0]).toBe(0);
    expect(week[week.length - 1]).toBe(188);
    expect(bucketBounds(data, { level: "week", day: 2 })[0]).toBe(188);
  });

  it("windows, pan and zoom", () => {
    expect(viewDays(data, { level: "day", day: 1 })).toEqual([1, 2]);
    // 31 Mar 2025 is a Monday: a new week starts there.
    expect(viewDays(data, { level: "week", day: 2 })).toEqual([2, 3]);
    expect(viewDays(data, { level: "week", day: 1 })).toEqual([0, 2]);
    expect(panView(data, { level: "day", day: 1 }, 1)).toEqual({ level: "day", day: 2 });
    expect(panView(data, { level: "day", day: 2 }, 1)).toBeNull();
    expect(panView(data, { level: "year", day: 0 }, 1)).toBeNull();
    expect(zoomView(data, { level: "year", day: 0 }, 1, 2)).toEqual({ level: "month", day: 2 });
    expect(zoomView(data, { level: "day", day: 2 }, -1)).toEqual({ level: "week", day: 2 });
    expect(viewTitle(data, { level: "day", day: 1 })).toBe("søn. 30. mar.");
    expect(viewTitle(data, { level: "month", day: 1 })).toBe("Marts");
  });

  it("monthly totals and cycles", () => {
    const rows = monthly(data, s, 0.9025);
    const mar = rows[2];
    expect(mar.dischargeKwh).toBeCloseTo(s.summary.discharge_kwh, 2);
    expect(mar.pvSelfKwh).toBeCloseTo(mar.pvKwh - mar.exportKwh, 9);
    expect(mar.cycles).toBeCloseTo(mar.dischargeKwh / 0.95 / 9, 9);
    expect(rows[0].chargeKwh).toBe(0);
  });

  it("text summary is Danish and complete", () => {
    const text = summaryText(data, s, monthly(data, s, 0.9025), "2026 (år 1)");
    expect(text).toMatch(/^Prisoptimeret styring, 2026 \(år 1\): batteriet lader/);
    expect(text).toMatch(/100 % fra solceller/);
    expect(text).toMatch(/Køb fra nettet .* kWh, salg til nettet .* kWh\./);
    expect(text).not.toMatch(/NaN|undefined/);
  });

  it("readout shows window totals, or one bucket's mean power", () => {
    const view = { level: "day" as const, day: 0 };
    const b = aggregate(data, s, bucketBounds(data, view));
    const toggles = { pv: true, load: true, net: true, battery: true, soc: true, price: true };
    const total = readoutFor(data, view, b, null, toggles);
    expect(total.title).toMatch(/I alt i perioden/);
    expect(total.rows.find((r) => r.label === "Forbrug")?.value).toBe("24,0 kWh");
    const one = readoutFor(data, view, b, 50, toggles);
    expect(one.title).toBe("lør. 29. mar. kl. 12.30–12.45:");
    expect(one.rows.find((r) => r.label === "Solceller")?.value).toBe("4,00 kW");
    expect(one.rows.find((r) => r.label === "købspris")?.value).toBe("1,50 kr./kWh");
    const noPrice = readoutFor(data, view, b, 50, { ...toggles, price: false, pv: false });
    expect(noPrice.rows.map((r) => r.label)).not.toContain("købspris");
    expect(noPrice.rows.map((r) => r.label)).not.toContain("Solceller");
  });

  it("axis ticks", () => {
    expect(niceTicks(-2.6, 3.1, 5)).toEqual([-2, -1, 0, 1, 2, 3]);
    expect(tickDecimals([0, 0.5, 1])).toBe(1);
    expect(tickDecimals([0, 0.25, 0.5])).toBe(2);
    expect(tickDecimals([-2, 0, 2])).toBe(0);
  });
});

describe("Danish CSV", () => {
  const data = decodePayload(fakePayload());
  const s = data.strategies.price_optimized!;
  const csv = buildCsv(data, s);
  const lines = csv.slice(1).split("\r\n");

  it("BOM, semicolons, CRLF, one line per step", () => {
    expect(csv.charCodeAt(0)).toBe(0xfeff);
    expect(lines[0]).toBe(CSV_HEADER.join(";"));
    expect(lines).toHaveLength(N + 2); // header + steps + trailing empty
    expect(lines[N + 1]).toBe("");
    for (const line of lines.slice(1, N + 1)) expect(line.split(";")).toHaveLength(CSV_HEADER.length);
  });

  it("local timestamps with UTC offset across the DST jump", () => {
    expect(lines[1].startsWith("2025-03-29 00:00;+01:00;")).toBe(true);
    expect(lines[1 + 96 + 7].startsWith("2025-03-30 01:45;+01:00;")).toBe(true);
    expect(lines[1 + 96 + 8].startsWith("2025-03-30 03:00;+02:00;")).toBe(true);
  });

  it("decimal comma, no thousands separator, no negative zero", () => {
    const row = lines[1 + 50].split(";");
    expect(row[2]).toBe("1,000"); // PV kWh
    expect(row[3]).toBe("0,250"); // load kWh
    expect(row[11]).toBe("1,5000"); // buy price
    expect(csvNumber(1234.5, 1)).toBe("1234,5");
    expect(csvNumber(-0.0000001, 3)).toBe("0,000");
    expect(csvNumber(-0.05, 4)).toBe("-0,0500");
    expect(csv).not.toMatch(/NaN|undefined/);
  });

  it("file name names year and strategy", () => {
    expect(csvFileName(s, 2026)).toBe("batteridrift-2026-prisoptimeret.csv");
  });
});
