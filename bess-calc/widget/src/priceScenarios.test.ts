import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { createElement } from "react";
import { scenarioGroups, scenarioRangeText, spreadText, withPriceScenarios } from "./priceScenarios";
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
  reference_year: 2025,
  range_years: [2021, 2023, 2024, 2025],
  exact_years: [1, 2, 3, 9, 15],
  note_da: "Besparelsen afhænger af prisudsving.",
  method_da: "Hvert års timepriser er lagt på 2025-kalenderen og ganget til samme gennemsnitspris.",
  scenarios: (
    [
      [2021, "små udsving", true, 2412.4, 0.43],
      [2022, "energikrise – vises kun til sammenligning", false, 2350.2, 0.41],
      [2023, "roligt år", true, 2692.6, 0.53],
      [2024, "flere negative priser", true, 3034.2, 0.68],
      [2025, "referenceåret", true, 2836.4, 0.7],
    ] as const
  ).map(([year, note, inRange, avg, spread]) => ({
    key: String(year),
    year,
    label_da: String(year),
    description_da: note,
    in_range: inRange,
    reference: year === 2025,
    normalisation_factor: 1,
    daily_spread_dkk_kwh: spread,
    strategies: { self_consumption: fig(avg - 300), price_optimized: fig(avg) },
  })),
};

const render = (data: PriceScenarios) =>
  renderToStaticMarkup(
    createElement(PriceScenarioCards, {
      state: { status: "done", data },
      lifetimeYears: 15,
      avgLabel: "Gns. besparelse pr. år (2026–2040)",
      year1Label: "2026 (år 1)",
    }),
  );

describe("price-year scenarios", () => {
  it("formats the low–high range over the range years only (2022 left out)", () => {
    expect(scenarioRangeText(block)).toBe("lav–høj: 2.412–3.034 kr./år");
  });

  it("splits range years from comparison years", () => {
    const groups = scenarioGroups(block)!;
    expect(groups.inRange.map((s) => s.year)).toEqual([2021, 2023, 2024, 2025]);
    expect(groups.outside.map((s) => s.year)).toEqual([2022]);
  });

  it("returns null (never NaN) for missing or malformed blocks", () => {
    expect(scenarioRangeText(undefined)).toBeNull();
    expect(scenarioRangeText({ ...block, scenarios: block.scenarios.slice(0, 2) })).toBeNull();
    const broken = structuredClone(block);
    broken.scenarios[0].strategies.price_optimized.annual_savings_dkk_avg = NaN;
    expect(scenarioRangeText(broken)).toBeNull();
    expect(scenarioGroups(null)).toBeNull();
    expect(scenarioGroups({ ...block, scenarios: [block.scenarios[1]] })).toBeNull();
    expect(spreadText(NaN)).toBe("");
    expect(spreadText(undefined)).toBe("");
    expect(spreadText(0.7)).toBe("døgnudsving 0,70 kr./kWh");
    const noSpread = structuredClone(block) as unknown as { scenarios: Record<string, unknown>[] };
    for (const s of noSpread.scenarios) delete s.daily_spread_dkk_kwh;
    expect(render(noSpread as unknown as PriceScenarios)).not.toContain("NaN");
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

  it("renders a card per year with the crisis year apart, labelled as assumptions", () => {
    const html = render(block);
    expect(html.match(/<li/g)).toHaveLength(5);
    expect(html.match(/bc-scenario-card--outlier/g)).toHaveLength(1);
    expect(html.match(/bc-scenario-card--main/g)).toHaveLength(1);
    for (const label of [
      "2021", "2022", "2023", "2024", "2025", "roligt år", "energikrise – vises kun til sammenligning",
      "Til sammenligning", "forudsætninger, ikke prognoser", "døgnudsving 0,53 kr./kWh",
      "samme gennemsnitspris",
    ]) {
      expect(html).toContain(label);
    }
    // The comparison year comes after all range years.
    expect(html.indexOf('data-year="2022"')).toBeGreaterThan(html.indexOf('data-year="2025"'));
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
