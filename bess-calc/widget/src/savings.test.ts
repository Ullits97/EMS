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

describe("older results without the savings-clarity fields", () => {
  const old = {} as unknown as SimulationResult;
  it("labels without calendar years instead of NaN", () => {
    const p = savingsPeriod(old, 15);
    expect(p.startYear).toBeNull();
    expect(p.range).toBe("15 år");
    expect(p.avgLabel).toBe("Gns. besparelse pr. år");
    expect(p.year1Label).toBe("år 1");
    expect(JSON.stringify(p)).not.toContain("NaN");
  });
  it("treats a non-finite start year as absent", () => {
    const p = savingsPeriod({ start_year: Number.NaN } as unknown as SimulationResult, 15);
    expect(p.range).toBe("15 år");
  });
  it("has no elafgift note without start year or rates", () => {
    expect(elafgiftNote(old)).toBeNull();
    const noYear = { elafgift_dkk_kwh_by_year: reduced } as unknown as SimulationResult;
    expect(elafgiftNote(noYear)).toBeNull();
    expect(elafgiftNote({ start_year: 2026 } as unknown as SimulationResult)).toBeNull();
  });
});
