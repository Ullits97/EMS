import { describe, expect, it } from "vitest";
import {
  activeWindows,
  dayCaption,
  hourRange,
  mainWindows,
  priceText,
  pvChargeShare,
  weightedPrice,
} from "./caption";
import type { SampleDay, StrategyDaySeries } from "./types";
import { DICTS } from "../i18n";

const N = 96;
const zeros = (): number[] => Array.from({ length: N }, () => 0);

/** Fill quarters [fromHour, toHour) with `value`. */
function fill(arr: number[], fromHour: number, toHour: number, value: number): number[] {
  for (let i = fromHour * 4; i < toHour * 4; i++) arr[i] = value;
  return arr;
}

function makeDay(opts: {
  pv?: number[];
  load?: number[];
  price?: number[];
  charge?: number[];
  discharge?: number[];
}): SampleDay {
  const series: StrategyDaySeries = {
    charge_kwh: opts.charge ?? zeros(),
    discharge_kwh: opts.discharge ?? zeros(),
    soc_pct: zeros(),
    grid_import_kwh: zeros(),
    grid_export_kwh: zeros(),
  };
  return {
    kind: "sunny_summer",
    label_da: "Solrig sommerdag",
    date: "2025-06-21",
    price_dkk_kwh: opts.price ?? Array.from({ length: N }, () => 2),
    load_kwh: opts.load ?? Array.from({ length: N }, () => 0.1),
    pv_kwh: opts.pv ?? zeros(),
    strategies: { price_optimized: series },
  };
}

describe("windows", () => {
  it("finds contiguous runs and merges short gaps", () => {
    const v = fill(fill(zeros(), 10, 12, 0.5), 12.5, 14, 0.5); // 30 min gap -> merged
    const w = activeWindows(v);
    expect(w).toHaveLength(1);
    expect(hourRange(w[0])).toBe("10–14");
  });

  it("keeps separate windows when the gap is long and orders by time", () => {
    const v = fill(fill(zeros(), 6, 8, 0.4), 17, 21, 0.5);
    expect(mainWindows(v).map(hourRange)).toEqual(["6–8", "17–21"]);
  });

  it("drops a minor second window", () => {
    const v = fill(fill(zeros(), 6, 7, 0.05), 17, 21, 0.5);
    expect(mainWindows(v).map(hourRange)).toEqual(["17–21"]);
  });

  it("rounds partial hours outward", () => {
    const v = zeros();
    v[41] = 1; // 10:15
    v[57] = 1; // 14:15 (separate run)
    expect(activeWindows(v).map(hourRange)).toEqual(["10–11", "14–15"]);
  });

  it("ignores small background discharge when naming the windows", () => {
    const discharge = fill(fill(zeros(), 0, 24, 0.05), 17, 21, 0.4);
    expect(mainWindows(discharge).map(hourRange)).toEqual(["17–21"]);
  });

  it("weights the price by energy", () => {
    const energy = fill(zeros(), 17, 18, 1);
    energy[72] = 3; // 18:00
    const price = fill(fill(zeros(), 17, 18, 2), 18, 19, 4);
    const windows = mainWindows(energy);
    expect(weightedPrice(energy, price, windows)).toBeCloseTo((4 * 2 + 3 * 4) / 7);
  });
});

describe("priceText", () => {
  it("uses Danish decimals", () => {
    expect(priceText(3.1)).toBe("3,10 kr./kWh");
  });
});

describe("dayCaption", () => {
  it("explains a solar day (the example from the brief)", () => {
    const day = makeDay({
      pv: fill(zeros(), 10, 14, 1.2),
      load: Array.from({ length: N }, () => 0.2),
      price: fill(Array.from({ length: N }, () => 1.5), 17, 21, 3.1),
      charge: fill(zeros(), 10, 14, 0.6),
      discharge: fill(zeros(), 17, 21, 0.5),
    });
    expect(pvChargeShare(day, day.strategies.price_optimized)).toBe(1);
    expect(dayCaption(day, "price_optimized")).toBe(
      "Batteriet lader fra solcellerne kl. 10–14 og bruger strømmen kl. 17–21, " +
        "hvor prisen er 3,10 kr./kWh.",
    );
  });

  it("explains a solar day in English with the English dictionary", () => {
    const day = makeDay({
      pv: fill(zeros(), 10, 14, 1.2),
      load: Array.from({ length: N }, () => 0.2),
      price: fill(Array.from({ length: N }, () => 1.5), 17, 21, 3.1),
      charge: fill(zeros(), 10, 14, 0.6),
      discharge: fill(zeros(), 17, 21, 0.5),
    });
    expect(dayCaption(day, "price_optimized", DICTS.en)).toBe(
      "The battery charges from the solar panels at 10–14 and uses the power at 17–21, " +
        "when the price is DKK 3.10/kWh.",
    );
  });

  it("explains grid charging at night", () => {
    const day = makeDay({
      price: fill(fill(Array.from({ length: N }, () => 2), 2, 5, 1.2), 17, 20, 3.45),
      charge: fill(zeros(), 2, 5, 1),
      discharge: fill(zeros(), 17, 20, 0.8),
    });
    expect(dayCaption(day, "price_optimized")).toBe(
      "Batteriet lader fra nettet kl. 2–5, hvor strømmen koster 1,20 kr./kWh, " +
        "og bruger strømmen kl. 17–20, hvor prisen er 3,45 kr./kWh.",
    );
  });

  it("mentions both sources when charging is mixed", () => {
    const day = makeDay({
      pv: fill(zeros(), 10, 12, 0.6),
      load: Array.from({ length: N }, () => 0.1),
      charge: fill(zeros(), 10, 12, 1),
      discharge: fill(zeros(), 18, 20, 0.8),
    });
    expect(dayCaption(day, "price_optimized")).toMatch(
      /^Batteriet lader fra solcellerne og nettet kl\. 10–12 og bruger strømmen kl\. 18–20/,
    );
  });

  it("says when the battery is idle without PV surplus", () => {
    expect(dayCaption(makeDay({}), "price_optimized")).toMatch(/^Batteriet står stille/);
  });

  it("handles discharge of energy stored the day before", () => {
    const day = makeDay({ discharge: fill(zeros(), 7, 9, 0.4) });
    expect(dayCaption(day, "price_optimized")).toBe(
      "Batteriet lader næsten ikke denne dag, men bruger den gemte strøm kl. 7–9, " +
        "hvor prisen er 2,00 kr./kWh.",
    );
  });

  it("handles charging without discharge", () => {
    const day = makeDay({
      pv: fill(zeros(), 11, 13, 2),
      charge: fill(zeros(), 11, 13, 1),
    });
    expect(dayCaption(day, "price_optimized")).toBe(
      "Batteriet lader fra solcellerne kl. 11–13 og gemmer strømmen til senere.",
    );
  });

  it("returns an empty string for an unknown strategy", () => {
    expect(dayCaption(makeDay({}), "nope")).toBe("");
  });
});
