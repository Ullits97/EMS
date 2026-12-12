import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { StrategyCards, agingText, wearText } from "./StrategyCards";
import type { StrategyEconomics } from "../types";

const breakdown = (total: number) => ({
  savings_self_consumption_dkk: total / 2,
  savings_arbitrage_dkk: total / 4,
  savings_tariff_avoidance_dkk: total / 4,
  savings_total_dkk: total,
  baseline_cost_dkk: 9000,
  cost_with_battery_dkk: 9000 - total,
});

function strategy(name: string, avg: number, withDegradation = true): StrategyEconomics {
  return {
    strategy: name,
    label_da: name,
    year1: breakdown(avg * 0.8),
    year1_upper: breakdown(avg * 0.9),
    lifetime: breakdown(avg * 15),
    lifetime_upper: breakdown(avg * 16),
    annual_savings_dkk_low: avg,
    annual_savings_dkk_high: avg * 1.1,
    payback_years_low: 9.5,
    payback_years_high: 11,
    npv_dkk: -5000,
    npv_dkk_high: -2000,
    ...(withDegradation
      ? {
          degradation: {
            soh_by_year_pct: [100, 98],
            soh_end_of_life_pct: 62.2,
            equivalent_full_cycles_year1: 280,
            equivalent_full_cycles_avg: 271.4,
            equivalent_full_cycles_total: 4071,
            cycle_life_used_pct: 67.9,
            capacity_loss_calendar_pct: 22.5,
            capacity_loss_cycle_pct: 15.3,
            end_of_life_threshold_pct: 80,
            end_of_life_year: 8,
            reaches_end_of_life: true,
          },
        }
      : {}),
  };
}

const render = (strategies: Record<string, StrategyEconomics>, hasPv = true) =>
  renderToStaticMarkup(
    <StrategyCards
      strategies={strategies}
      lifetimeYears={15}
      avgLabel="Gns. besparelse pr. år (2026–2040)"
      year1Label="2026 (år 1)"
      hasPv={hasPv}
    />,
  );

describe("StrategyCards", () => {
  it("shows all three strategies in order with short Danish explanations", () => {
    const html = render({
      optimal: strategy("optimal", 3000),
      self_consumption: strategy("self_consumption", 2000),
      price_optimized: strategy("price_optimized", 2800),
    });
    const order = ["Selvforbrug", "Prisoptimeret", "Optimal (beta)"].map((t) => html.indexOf(t));
    expect(order.every((i) => i >= 0)).toBe(true);
    expect([...order].sort((a, b) => a - b)).toEqual(order);
    expect(html).toContain("Gns. besparelse pr. år (2026–2040)");
    expect(html).toContain("Besparelse 2026 (år 1)");
    expect(html).toContain("elpriser");
    expect(html).toContain("prognoser");
    expect(html.match(/Anbefalet/g)).toHaveLength(1);
    expect(html).toContain("ca. 271 cyklusser/år");
    expect(html).not.toContain("NaN");
  });

  it("never prints NaN when optional or malformed fields are absent", () => {
    const old = strategy("price_optimized", 2800, false);
    const broken = {
      ...strategy("self_consumption", 2000, false),
      annual_savings_dkk_low: undefined,
      npv_dkk: Number.NaN,
    } as unknown as StrategyEconomics;
    const html = render({ self_consumption: broken, price_optimized: old }, false);
    expect(html).not.toContain("NaN");
    expect(html).not.toContain("Slid på batteriet"); // no aging data: row omitted
    expect(html).not.toContain("Optimal (beta)<");
    expect(html).toContain("Optimal styring (beta) beregnes kun, når der er solceller");
    expect(agingText(old, 15)).toBeNull();
  });

  it("shows the wear cost on the price-optimized and optimal cards only", () => {
    const html = renderToStaticMarkup(
      <StrategyCards
        strategies={{
          self_consumption: strategy("self_consumption", 2000),
          price_optimized: strategy("price_optimized", 2800),
          optimal: strategy("optimal", 3000),
        }}
        lifetimeYears={15}
        avgLabel="Gns. besparelse pr. år (2026–2040)"
        year1Label="2026 (år 1)"
        hasPv
        wearCost={0.0623}
      />,
    );
    expect(html.match(/Slidomkostning i styringen/g)).toHaveLength(2);
    expect(html).toContain("0,06 kr. pr. afladet kWh");
    expect(wearText("price_optimized", 0.125)).toBe("0,12 kr. pr. afladet kWh");
    expect(wearText("self_consumption", 0.06)).toBeNull();
    expect(wearText("price_optimized", undefined)).toBeNull();
    expect(wearText("price_optimized", Number.NaN)).toBeNull();
    expect(render({ price_optimized: strategy("price_optimized", 2800) })).not.toContain(
      "Slidomkostning",
    );
  });

  it("does not show the no-PV note when PV is present", () => {
    const html = render({
      self_consumption: strategy("self_consumption", 2000),
      price_optimized: strategy("price_optimized", 2800),
    });
    expect(html).not.toContain("beregnes kun, når der er solceller");
  });
});
