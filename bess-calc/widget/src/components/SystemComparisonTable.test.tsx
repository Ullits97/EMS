import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { SystemComparisonTable } from "./SystemComparisonTable";
import type { StrategyEconomics } from "../types";

const totals = (baseline: number, withBattery: number) => ({
  baseline_cost_dkk: baseline,
  cost_with_battery_dkk: withBattery,
});
const strategyB = {
  year1: totals(9000, 7000),
  lifetime: totals(15 * 9500, 15 * 7400),
  lifetime_upper: totals(15 * 9500, 15 * 7200),
} as unknown as StrategyEconomics;

const render = (costWithoutPvAvg?: number) =>
  renderToStaticMarkup(
    <SystemComparisonTable
      costWithoutPv={12000}
      costWithoutPvAvg={costWithoutPvAvg}
      strategyB={strategyB}
      lifetimeYears={15}
      avgLabel="Gns. besparelse pr. år"
      year1Label="år 1"
    />,
  );

describe("SystemComparisonTable", () => {
  it("shows the lifetime-average savings when the field is present", () => {
    const html = render(12500);
    expect(html).toContain("3.000 kr."); // 12500 - 9500
    expect(html).not.toContain("NaN");
  });
  it("falls back to a dash, never NaN, for older results without the average", () => {
    for (const html of [render(undefined), render(Number.NaN)]) {
      expect(html).not.toContain("NaN");
      expect(html).toContain("–");
      expect(html).toContain("3.000 kr."); // year-1 savings still shown: 12000 - 9000
    }
  });
});
