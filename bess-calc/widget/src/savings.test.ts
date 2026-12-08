import { describe, expect, it } from "vitest";
import { elafgiftNote, savingsPeriod } from "./savings";
import type { SimulationResult } from "./types";

const result = (rates: number[]) =>
  ({ start_year: 2026, elafgift_dkk_kwh_by_year: rates }) as unknown as SimulationResult;

const reduced = [0.008, 0.008, ...Array(13).fill(0.727)];

describe("savingsPeriod", () => {
  it("labels the lifetime average and year 1 with calendar years", () => {
    const p = savingsPeriod(result(reduced), 15);
    expect(p.range).toBe("2026–2040");
    expect(p.avgLabel).toBe("Gns. besparelse pr. år (2026–2040)");
    expect(p.year1Label).toBe("2026 (år 1)");
  });
});

describe("elafgiftNote", () => {
  it("explains the temporary reduction with Danish decimals from the data", () => {
    expect(elafgiftNote(result(reduced))).toBe(
      "Elafgiften er midlertidigt nedsat i 2026–27 (0,8 øre/kWh). " +
        "Fra 2028 stiger den til ca. 72,7 øre/kWh, og så stiger besparelsen.",
    );
  });
  it("is null when the rate is flat", () => {
    expect(elafgiftNote(result(Array(15).fill(0.727)))).toBeNull();
  });
  it("follows the data, not hardcoded years", () => {
    expect(elafgiftNote(result([0.008, ...Array(14).fill(0.5)]))).toContain("nedsat i 2026 (0,8");
  });
});
