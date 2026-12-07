/// <reference types="vite/client" />
import { describe, expect, it } from "vitest";
import hourlyCsv from "./__fixtures__/eloverblik_hourly_2024_2025.csv?raw";
import quarterCsv from "./__fixtures__/quarter_2025_iso_offset.csv?raw";
import shortCsv from "./__fixtures__/hourly_two_months.csv?raw";
import {
  MeterDataError,
  fillGaps,
  parseDanishNumber,
  parseMeterCsv,
  parseTimestamp,
} from "./meterData";
import { setFormatLanguage } from "./format";
import { DICTS } from "./i18n";

const REF_YEAR = 2025;

function sumOf(xs: number[]): number {
  return xs.reduce((a, b) => a + b, 0);
}

describe("parseDanishNumber", () => {
  it("handles decimal comma, thousand separators and decimal point", () => {
    expect(parseDanishNumber("0,158")).toBeCloseTo(0.158);
    expect(parseDanishNumber("1.234,5")).toBeCloseTo(1234.5);
    expect(parseDanishNumber("1,234.5")).toBeCloseTo(1234.5);
    expect(parseDanishNumber("0.25")).toBeCloseTo(0.25);
    expect(parseDanishNumber("KWH")).toBeNaN();
  });
});

describe("parseTimestamp", () => {
  it("parses Danish and ISO formats", () => {
    const a = parseTimestamp("01-07-2024 13:00:00")!;
    const b = parseTimestamp("2024-07-01T13:00")!;
    const c = parseTimestamp("01.07.2024 13:00")!;
    expect(a).toEqual(b);
    expect(c).toEqual(b);
    expect(a.minute).toBe(13 * 60);
    expect(parseTimestamp("31-02-2024 00:00")).toBeNull();
  });

  it("resolves the repeated DST hour from explicit offsets", () => {
    const first = parseTimestamp("2025-10-26T02:15+02:00")!;
    const second = parseTimestamp("2025-10-26T02:15+01:00")!;
    expect(first.minute).toBe(second.minute);
    expect(first.occurrence).toBe(0);
    expect(second.occurrence).toBe(1);
    // UTC input is converted to Copenhagen local time
    expect(parseTimestamp("2025-07-01T10:00Z")!.minute).toBe(12 * 60);
  });
});

describe("parseMeterCsv — Eloverblik hourly fixture", () => {
  const r = parseMeterCsv(hourlyCsv, REF_YEAR);

  it("produces 8760 hourly values for the reference year", () => {
    expect(r.resolution).toBe("hour");
    expect(r.series).toHaveLength(8760);
    expect(r.series.every((v) => Number.isFinite(v) && v >= 0)).toBe(true);
  });

  it("reads the decimal-comma Mængde column (not the meter id) and the Fra dato", () => {
    expect(r.periodStart).toBe("2024-07-01");
    expect(r.periodEnd).toBe("2025-06-30");
    expect(r.totalKwh).toBeGreaterThan(2500);
    expect(r.totalKwh).toBeLessThan(6000);
    expect(Math.abs(sumOf(r.series) - r.totalKwh)).toBeLessThan(1e-6);
  });

  it("handles DST days without counting them as gaps", () => {
    // the only gap is the fabricated 7-day hole (168 h)
    expect(r.missingHours).toBe(168);
    expect(r.missingFraction).toBeLessThan(0.05);
  });

  it("drops duplicates and fills small gaps with a warning", () => {
    expect(r.duplicates).toBe(2);
    expect(r.warnings.some((w) => w.includes("dublerede"))).toBe(true);
    expect(r.warnings.some((w) => w.includes("udfyldt"))).toBe(true);
  });

  it("maps the non-calendar period onto the reference year by season", () => {
    // winter months clearly above summer months for this synthetic house
    expect(r.monthlyKwh).toHaveLength(12);
    expect(r.monthlyKwh[0]).toBeGreaterThan(r.monthlyKwh[6]);
    expect(Math.abs(sumOf(r.monthlyKwh) - r.totalKwh)).toBeLessThan(1e-6);
  });
});

describe("parseMeterCsv — 15-min fixture with offsets and a larger gap", () => {
  const r = parseMeterCsv(quarterCsv, REF_YEAR);

  it("keeps 15-min resolution (35040 values)", () => {
    expect(r.resolution).toBe("quarter");
    expect(r.series).toHaveLength(35040);
    expect(r.duplicates).toBe(0); // the repeated 02:xx hour is not a duplicate
  });

  it("accepts 5-20 % missing with a stronger warning", () => {
    expect(r.missingFraction).toBeGreaterThan(0.05);
    expect(r.missingFraction).toBeLessThan(0.2);
    expect(r.warnings.some((w) => w.startsWith("Bemærk"))).toBe(true);
    expect(r.series.every((v) => Number.isFinite(v))).toBe(true);
  });
});

describe("parseMeterCsv — English messages", () => {
  it("phrases warnings and errors with the given dictionary", () => {
    setFormatLanguage("en");
    try {
      const r = parseMeterCsv(hourlyCsv, REF_YEAR, DICTS.en);
      expect(r.warnings.some((w) => w.includes("duplicate meter readings"))).toBe(true);
      expect(r.warnings.some((w) => w.includes("filled in"))).toBe(true);
      expect(r.warnings.join(" ")).not.toMatch(/[æøå]/);
      expect(() => parseMeterCsv(shortCsv, REF_YEAR, DICTS.en)).toThrow(/Too many/);
    } finally {
      setFormatLanguage("da");
    }
    // Danish stays the default (and the module dictionary is restored)
    expect(() => parseMeterCsv(shortCsv, REF_YEAR)).toThrow(/for mange/);
  });
});

describe("parseMeterCsv — rejection and small inputs", () => {
  it("rejects a file with only two months of data (>20 % missing)", () => {
    expect(() => parseMeterCsv(shortCsv, REF_YEAR)).toThrow(MeterDataError);
    expect(() => parseMeterCsv(shortCsv, REF_YEAR)).toThrow(/for mange/);
  });

  it("rejects files without timestamps", () => {
    expect(() => parseMeterCsv("a;b\n1;2\n3;4\n", REF_YEAR)).toThrow(MeterDataError);
  });

  it("produces 23/25-hour reference days in the right places", () => {
    // build a flat full-year 2025 hourly file in local time incl. DST days
    const lines = ["Fra dato;Mængde"];
    const start = Date.UTC(2024, 11, 31, 23); // 2025-01-01 00:00 CET
    for (let h = 0; h < 8760; h++) {
      const iso = new Date(start + h * 3_600_000).toISOString().slice(0, 16) + "Z";
      lines.push(`${iso};1,0`);
    }
    const r = parseMeterCsv(lines.join("\n"), REF_YEAR);
    expect(r.missingHours).toBe(0);
    expect(r.duplicates).toBe(0);
    expect(r.series).toHaveLength(8760);
    expect(r.totalKwh).toBeCloseTo(8760);
    expect(r.warnings).toEqual([]);
  });
});

describe("fillGaps", () => {
  it("follows the typical daily shape scaled to the neighbours", () => {
    // two-slot "days": typical shape [1, 3]
    const series = [1, 3, 1, 3, NaN, NaN, 2, 6];
    fillGaps(series, [0, 1, 0, 1, 0, 1, 0, 1], [0, 0, 0, 0, 0, 0, 0, 0], 2);
    expect(series[4]).toBeGreaterThan(0);
    expect(series[5]).toBeGreaterThan(series[4]); // shape preserved
  });
});
