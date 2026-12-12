import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { buildCustomLoad, defaultRoles, describePoints } from "./align";
import { REFERENCE_YEAR, dstEndUtc, dstStartUtc, fromWallClock, toWallClock } from "./calendar";
import { EloverblikError, csvRows, parseAmount, parseMeterFile, parseTime, rowsToPoints } from "./parse";
import { customLoadFields, pvHandling } from "./request";

// Synthetic files in the Eloverblik format (ingestion/build_eloverblik_samples.py).
const sample = (name: string) =>
  new Uint8Array(readFileSync(new URL(`../../../data/samples/eloverblik/${name}`, import.meta.url)));

const HEADER = "MålepunktsID;Fra_dato;Til_dato;Mængde;Måleenhed;Kvalitet;Type";

/** A synthetic export of `days` days from 1 Dec 2025 (local), `res` minutes. */
function synthetic(days: number, res = 60, value = (h: number) => 0.2 + (h >= 17 && h < 21 ? 0.8 : 0)): string {
  const lines = [HEADER];
  let t = fromWallClock({ y: 2025, m: 12, d: 1, h: 0, mi: 0 });
  const end = t + days * 86_400_000 + 3_600_000; // DST-safe upper bound, trimmed below
  const stopWall = toWallClock(t + days * 86_400_000);
  const pad = (n: number) => String(n).padStart(2, "0");
  const fmt = (ms: number) => {
    const w = toWallClock(ms);
    return `${pad(w.d)}-${pad(w.m)}-${w.y} ${pad(w.h)}:${pad(w.mi)}:00`;
  };
  while (t < end) {
    const w = toWallClock(t);
    if (w.y === stopWall.y && w.m === stopWall.m && w.d === stopWall.d) break;
    const kwh = (value(w.h) * res) / 60;
    lines.push(`571234500000000017;${fmt(t)};${fmt(t + res * 60_000)};${kwh.toFixed(3).replace(".", ",")};KWH;Målt;Tidsserie`);
    t += res * 60_000;
  }
  return lines.join("\n");
}

describe("calendar", () => {
  it("knows Danish DST", () => {
    expect(new Date(dstStartUtc(2025)).toISOString()).toBe("2025-03-30T01:00:00.000Z");
    expect(new Date(dstEndUtc(2026)).toISOString()).toBe("2026-10-25T01:00:00.000Z");
    // The repeated autumn hour: first CEST, then CET.
    const w = { y: 2026, m: 10, d: 25, h: 2, mi: 0 };
    expect(fromWallClock(w, true) - fromWallClock(w, false)).toBe(3_600_000);
    expect(toWallClock(Date.UTC(2026, 6, 1, 10))).toMatchObject({ h: 12 });
  });
});

describe("parse", () => {
  it("reads Danish numbers and dates", () => {
    expect(parseAmount("0,42")).toBe(0.42);
    expect(parseAmount("1.234,5")).toBe(1234.5);
    expect(parseAmount("0.42")).toBe(0.42);
    expect(parseAmount("")).toBeNull();
    expect(parseTime("01-02-2021 00:00:00")).toEqual({ wall: { y: 2021, m: 2, d: 1, h: 0, mi: 0 } });
    expect(parseTime("2026-01-01T00:00:00Z")).toEqual({ utc: Date.UTC(2026, 0, 1) });
    // Excel serial 45658.5 = 2025-01-01 12:00 wall clock
    expect(parseTime(45658.5)).toEqual({ wall: { y: 2025, m: 1, d: 1, h: 12, mi: 0 } });
  });

  it("parses the sample CSV incl. DST days", async () => {
    const parsed = await parseMeterFile(sample("eloverblik_forbrug_time.csv"));
    expect(parsed.format).toBe("csv");
    expect(parsed.points).toHaveLength(1);
    const r = parsed.points[0].readings;
    // 365 days = 8760 hours minus the missing day and 3 missing hours.
    expect(r.length).toBe(8760 - 24 - 3);
    const starts = new Set(r.map((x) => x.startMs));
    expect(starts.size).toBe(r.length); // the repeated 02:00 hour maps to two instants
    expect(r.filter((x) => x.estimated)).toHaveLength(6);
  });

  it("reads Meterdata.xlsx with the same values as the CSV", async () => {
    const csv = await parseMeterFile(sample("eloverblik_forbrug_time.csv"));
    const xlsx = await parseMeterFile(sample("eloverblik_forbrug_time.xlsx"));
    expect(xlsx.format).toBe("xlsx");
    expect(xlsx.points[0].readings).toEqual(csv.points[0].readings);
  });

  it("accepts the English header, BOM, comma separator and Windows-1252", async () => {
    const text = "﻿Metering_point_ID,From_date,To_date,Volume,Measuring_unit\n" +
      "\t571000000000000000,2026-01-01 00:00,2026-01-01 01:00,0.5,KWH\n";
    const points = rowsToPoints(csvRows(text));
    expect(points[0].id).toBe("571000000000000000");
    expect(points[0].readings[0].kwh).toBe(0.5);
    // Windows-1252 bytes (å = 0xE5, æ = 0xE6) instead of UTF-8.
    const text1252 = `${HEADER}\n5712;01-01-2026 00:00:00;01-01-2026 01:00:00;0,7;KWH;Målt;Tidsserie`;
    const bytes = new Uint8Array([...text1252].map((c) => c.charCodeAt(0)));
    const parsed = await parseMeterFile(bytes);
    expect(parsed.points[0].readings[0].kwh).toBe(0.7);
  });

  it("rejects other files with a Danish message", async () => {
    await expect(parseMeterFile(new TextEncoder().encode("a;b;c\n1;2;3"))).rejects.toThrow(EloverblikError);
    await expect(
      parseMeterFile(new TextEncoder().encode(`${HEADER}\n5712;01-01-2026 00:00:00;01-01-2026 01:00:00;1;MWH;Målt;Tidsserie`)),
    ).rejects.toThrow(/kWh/);
  });
});

describe("align", () => {
  it("builds 8760 hourly values on the reference calendar, gaps filled", async () => {
    const { points } = await parseMeterFile(sample("eloverblik_forbrug_time.csv"));
    const load = buildCustomLoad(points, defaultRoles(describePoints(points)));
    expect(load.resolutionMinutes).toBe(60);
    expect(load.seriesKwh).toHaveLength(8760);
    expect(load.exportSeriesKwh).toBeNull();
    const s = load.summary;
    expect(s.annualKwh).toBeGreaterThan(4500);
    expect(s.annualKwh).toBeLessThan(4900);
    expect(s.missingDays).toBe(1);
    expect(s.filledHours).toBe(27);
    expect(s.estimatedHours).toBe(6);
    expect(s.netLikely).toBe(false);
    expect(s.avgByHour).toHaveLength(24);
    expect(s.avgByHour[19]).toBeGreaterThan(s.avgByHour[3]); // evening peak
    expect(s.periodFrom).toMatchObject({ y: 2025, m: 12, d: 1 });
    expect(s.periodTo).toMatchObject({ y: 2026, m: 11, d: 30 });
    expect(load.seriesKwh.every((v) => v >= 0 && Number.isFinite(v))).toBe(true);
  });

  it("keeps weekdays: a weekend shape stays on reference weekends", async () => {
    // Weekend days (by source weekday) get a marker value.
    const lines = synthetic(365).split("\n");
    const marked = [lines[0], ...lines.slice(1).map((l) => {
      const [d, m, y] = l.split(";")[1].slice(0, 10).split("-").map(Number);
      const wd = new Date(Date.UTC(y, m - 1, d)).getUTCDay();
      return wd === 0 || wd === 6 ? l.replace(/;[0-9,]+;KWH/, ";2,000;KWH") : l;
    })];
    const points = rowsToPoints(csvRows(marked.join("\n")));
    const load = buildCustomLoad(points, { [points[0].id]: "consumption" });
    const refStart = fromWallClock({ y: REFERENCE_YEAR, m: 1, d: 1, h: 0, mi: 0 });
    for (let i = 0; i < load.seriesKwh.length; i += 24 * 7 + 5) {
      const w = toWallClock(refStart + i * 3_600_000);
      const wd = new Date(Date.UTC(w.y, w.m - 1, w.d)).getUTCDay();
      expect(load.seriesKwh[i] === 2, `${w.y}-${w.m}-${w.d}`).toBe(wd === 0 || wd === 6);
    }
  });

  it("handles 15-minute data and the reference DST days", () => {
    const points = rowsToPoints(csvRows(synthetic(365, 15)));
    const load = buildCustomLoad(points, { [points[0].id]: "consumption" });
    expect(load.resolutionMinutes).toBe(15);
    expect(load.seriesKwh).toHaveLength(35040);
    expect(load.summary.filledHours).toBe(0);
    expect(load.summary.peakKw).toBeCloseTo(1.0, 3);
  });

  it("requires about 11 months", () => {
    const points = rowsToPoints(csvRows(synthetic(300)));
    expect(() => buildCustomLoad(points, { [points[0].id]: "consumption" })).toThrow(/11 måneder/);
    const ok = rowsToPoints(csvRows(synthetic(340)));
    expect(buildCustomLoad(ok, { [ok[0].id]: "consumption" }).seriesKwh).toHaveLength(8760);
  });

  it("recognises a PV owner's production point and net import", async () => {
    const { points } = await parseMeterFile(sample("eloverblik_solceller_time.csv"));
    const infos = describePoints(points);
    expect(infos.map((i) => i.productionLike)).toEqual([false, true]);
    const roles = defaultRoles(infos);
    expect(Object.values(roles).sort()).toEqual(["consumption", "export"]);
    const load = buildCustomLoad(points, roles);
    expect(load.exportSeriesKwh).toHaveLength(8760);
    expect(load.summary.netLikely).toBe(true);
    expect(load.summary.annualExportKwh).toBeGreaterThan(1500);
    // Net import alone is also recognised as measured after own PV.
    const importOnly = buildCustomLoad(points, { [infos[0].id]: "consumption", [infos[1].id]: "ignore" });
    expect(importOnly.summary.netLikely).toBe(true);
  });

  it("rejects daily resolution", () => {
    const lines = [HEADER];
    for (let d = 1; d <= 28; d++) {
      lines.push(`5712;${String(d).padStart(2, "0")}-02-2026 00:00:00;x;12,5;KWH;Målt;Tidsserie`);
    }
    const points = rowsToPoints(csvRows(lines.join("\n")));
    expect(() => describePoints(points)).toThrow(/Time/);
  });
});

describe("request fields", () => {
  const base = { seriesKwh: [1], exportSeriesKwh: null, resolutionMinutes: 60 as const, summary: {} as never };
  const withExport = { ...base, exportSeriesKwh: [0.5] };

  it("uses net data only when the customer has PV", () => {
    expect(pvHandling(base, "none", true)).toBe("gross");
    expect(pvHandling(base, "considering", true)).toBe("gross");
    expect(pvHandling(withExport, "none", true)).toBe("export_ignored");
    expect(pvHandling(withExport, "existing", true)).toBe("net_with_export");
    expect(pvHandling(base, "existing", true)).toBe("net_without_export");
    expect(pvHandling(base, "existing", false)).toBe("gross");
  });

  it("maps to the engine's consumption fields", () => {
    expect(customLoadFields(withExport, "net_with_export")).toEqual({ series_kwh: [1], export_series_kwh: [0.5] });
    expect(customLoadFields(base, "net_without_export")).toEqual({ series_kwh: [1], series_net_of_pv: true });
    expect(customLoadFields(withExport, "export_ignored")).toEqual({ series_kwh: [1] });
  });
});
