import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { createElement } from "react";
import { factorText, scenarioRangeText, scenarioTriple, withPriceScenarios } from "./priceScenarios";
import { PriceScenarioCards } from "./components/PriceScenarioCards";
import type { PriceScenarios, SimulationRequest } from "./types";

const fig = (avg: number) => ({
  year1_savings_dkk: avg * 0.7,
  annual_savings_dkk_avg: avg,
  npv_dkk: avg * 15 - 45000,
  payback_years: avg > 3000 ? 14.3 : null,
});

const block: PriceScenarios = {
  basis_strategy: "price_optimized",
  exact_years: [1, 2, 3, 9, 15],
  note_da: "Besparelsen afhænger af prisudsving.",
  scenarios: (
    [
      ["low", "Lav", 0.8, 2692.6],
      ["middle", "Middel", 1.0, 2836.4],
      ["high", "Høj", 1.2, 3034.2],
    ] as const
  ).map(([key, label, f, avg]) => ({
    key,
    label_da: label,
    volatility_factor: f,
    description_da: `${label} beskrivelse`,
    strategies: { self_consumption: fig(avg - 300), price_optimized: fig(avg) },
  })),
};

describe("price scenarios", () => {
  it("formats the low–high range of the headline strategy", () => {
    expect(scenarioRangeText(block)).toBe("lav–høj: 2.693–3.034 kr./år");
  });

  it("returns null (never NaN) for missing or malformed blocks", () => {
    expect(scenarioRangeText(undefined)).toBeNull();
    expect(scenarioRangeText({ ...block, scenarios: block.scenarios.slice(0, 2) })).toBeNull();
    const broken = structuredClone(block);
    broken.scenarios[0].strategies.price_optimized.annual_savings_dkk_avg = NaN;
    expect(scenarioRangeText(broken)).toBeNull();
    expect(scenarioTriple(null)).toBeNull();
    expect(factorText(NaN)).toBe("");
    expect(factorText(0.8)).toBe("×0,8");
  });

  it("switches the flag on without touching the rest of the request", () => {
    const req = {
      battery: {} as SimulationRequest["battery"],
      pv: null,
      consumption: { annual_kwh: 4000, profile: "base" },
      site: { price_area: "DK1", dso: "n1" },
      scenario: { tax_scenario: "low_2026_27" },
    } satisfies SimulationRequest;
    const out = withPriceScenarios(req);
    expect(out.scenario).toEqual({ tax_scenario: "low_2026_27", price_scenarios: true });
    expect(req.scenario).toEqual({ tax_scenario: "low_2026_27" });
  });

  it("renders three cards labelled as assumptions", () => {
    const html = renderToStaticMarkup(
      createElement(PriceScenarioCards, {
        state: { status: "done", data: block },
        lifetimeYears: 15,
        avgLabel: "Gns. besparelse pr. år (2026–2040)",
        year1Label: "2026 (år 1)",
      }),
    );
    expect(html.match(/<li/g)).toHaveLength(3);
    for (const label of ["Lav", "Middel", "Høj", "forudsætninger, ikke prognoser", "×1,2"]) {
      expect(html).toContain(label);
    }
    expect(html).not.toContain("NaN");
  });

  it("shows a loading note and nothing when idle", () => {
    const props = { lifetimeYears: 15, avgLabel: "a", year1Label: "b" };
    expect(
      renderToStaticMarkup(createElement(PriceScenarioCards, { ...props, state: { status: "loading" } })),
    ).toContain("Beregner");
    expect(
      renderToStaticMarkup(createElement(PriceScenarioCards, { ...props, state: { status: "idle" } })),
    ).toBe("");
  });
});
