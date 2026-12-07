import { describe, expect, it } from "vitest";
import {
  marginalSentence,
  marginalSteps,
  marginalValue,
  selectNeighbourSizes,
  type SizedResult,
} from "./sizeComparison";
import type { BatterySpec, SimulationResult, StrategyEconomics } from "./types";
import { setFormatLanguage } from "./format";
import { DICTS } from "./i18n";

function battery(name: string, capacity: number, price: number): BatterySpec {
  return {
    name,
    capacity_kwh: capacity,
    power_kw: capacity / 2,
    roundtrip_efficiency: 0.92,
    depth_of_discharge: 0.9,
    calendar_degradation_pct_yr: 1.5,
    cycle_life: 6000,
    lifetime_years: 15,
    price_dkk_installed: price,
  };
}

function breakdown(total: number) {
  return {
    savings_self_consumption_dkk: total,
    savings_arbitrage_dkk: 0,
    savings_tariff_avoidance_dkk: 0,
    savings_total_dkk: total,
    baseline_cost_dkk: 0,
    cost_with_battery_dkk: 0,
  };
}

// lifetimeLow/High: nominal lifetime savings (headline / upper scenario).
function sized(
  product: BatterySpec,
  lifetimeLow: number,
  lifetimeHigh: number,
  npv = 0,
): SizedResult {
  const strategy: StrategyEconomics = {
    strategy: "price_optimized",
    label_da: "Prisoptimeret",
    year1: breakdown(lifetimeLow / 15),
    year1_upper: breakdown(lifetimeHigh / 15),
    lifetime: breakdown(lifetimeLow),
    lifetime_upper: breakdown(lifetimeHigh),
    annual_savings_dkk_low: lifetimeLow / 15,
    annual_savings_dkk_high: lifetimeHigh / 15,
    payback_years_low: null,
    payback_years_high: null,
    npv_dkk: npv,
    npv_dkk_high: npv,
  };
  const result = {
    strategies: { price_optimized: strategy, self_consumption: strategy },
  } as unknown as SimulationResult;
  return { product, result };
}

const S5 = battery("Kompakt 5 kWh", 5, 32000);
const S10 = battery("Standard 10 kWh", 10, 52000);
const S15 = battery("Stor 15 kWh", 15, 72000);
const S20 = battery("Mega 20 kWh", 20, 90000);
const CATALOG = [S15, S5, S20, S10]; // deliberately unsorted

const names = (list: BatterySpec[]) => list.map((p) => p.name);

describe("selectNeighbourSizes", () => {
  it("picks one smaller and one larger around a middle size, sorted by capacity", () => {
    expect(names(selectNeighbourSizes(CATALOG, S10))).toEqual([
      "Kompakt 5 kWh",
      "Standard 10 kWh",
      "Stor 15 kWh",
    ]);
  });

  it("returns only the larger neighbour for the smallest package", () => {
    expect(names(selectNeighbourSizes(CATALOG, S5))).toEqual(["Kompakt 5 kWh", "Standard 10 kWh"]);
  });

  it("returns only the smaller neighbour for the largest package", () => {
    expect(names(selectNeighbourSizes(CATALOG, S20))).toEqual(["Stor 15 kWh", "Mega 20 kWh"]);
  });

  it("returns just the selected package when the catalog has only one", () => {
    expect(names(selectNeighbourSizes([S10], S10))).toEqual(["Standard 10 kWh"]);
  });

  it("keeps the selected spec as given (e.g. user price override)", () => {
    const overridden = { ...S10, price_dkk_installed: 45000 };
    const out = selectNeighbourSizes(CATALOG, overridden);
    expect(out[1]).toBe(overridden);
  });

  it("skips same-capacity products and picks the cheapest at the neighbour capacity", () => {
    const twin10 = battery("Anden 10 kWh", 10, 50000);
    const pricey15 = battery("Premium 15 kWh", 15, 99000);
    const out = selectNeighbourSizes([...CATALOG, twin10, pricey15], S10);
    expect(names(out)).toEqual(["Kompakt 5 kWh", "Standard 10 kWh", "Stor 15 kWh"]);
  });
});

describe("marginalValue", () => {
  it("computes extra price, extra lifetime savings interval and NPV delta", () => {
    const m = marginalValue(sized(S5, 40000, 50000, -2000), sized(S10, 55000, 70000, -6000));
    expect(m.extraKwh).toBe(5);
    expect(m.extraPriceDkk).toBe(20000);
    expect(m.extraSavingsLowDkk).toBe(15000);
    expect(m.extraSavingsHighDkk).toBe(20000);
    expect(m.extraNpvDkk).toBe(-4000);
    expect(m.verdict).toBe("maybe");
    expect(marginalSentence(m)).toBe(
      "De ekstra 5 kWh koster 20.000 kr. og sparer 15.000–20.000 kr. over levetiden.",
    );
  });

  it("normalises the interval when the deltas cross over", () => {
    const m = marginalValue(sized(S5, 40000, 60000), sized(S10, 70000, 75000));
    expect(m.extraSavingsLowDkk).toBe(15000);
    expect(m.extraSavingsHighDkk).toBe(30000);
  });

  it("classifies pays_off / does_not_pay_off", () => {
    expect(marginalValue(sized(S5, 0, 0), sized(S10, 25000, 30000)).verdict).toBe("pays_off");
    expect(marginalValue(sized(S5, 0, 0), sized(S10, 5000, 10000)).verdict).toBe(
      "does_not_pay_off",
    );
  });

  it("phrases no extra savings and cheaper upgrades sensibly", () => {
    const none = marginalValue(sized(S5, 50000, 60000), sized(S10, 48000, 59000));
    expect(marginalSentence(none)).toBe(
      "De ekstra 5 kWh koster 20.000 kr. og giver ingen ekstra besparelse over levetiden.",
    );
    const cheaper = marginalValue(
      sized(battery("A", 5, 40000), 0, 0),
      sized(battery("B", 7.5, 38000), 3000, 3000),
    );
    expect(marginalSentence(cheaper)).toBe(
      "De ekstra 2,5 kWh koster 2.000 kr. mindre og sparer ca. 3.000 kr. over levetiden.",
    );
  });

  it("marginalSteps compares consecutive sizes", () => {
    const steps = marginalSteps([sized(S5, 0, 0), sized(S10, 1, 1), sized(S15, 2, 2)]);
    expect(steps.map((s) => `${s.fromName}>${s.toName}`)).toEqual([
      "Kompakt 5 kWh>Standard 10 kWh",
      "Standard 10 kWh>Stor 15 kWh",
    ]);
    expect(marginalSteps([sized(S5, 0, 0)])).toEqual([]);
  });

  it("phrases the sentence in English with the English dictionary", () => {
    const m = marginalValue(sized(S5, 40000, 50000, -2000), sized(S10, 55000, 70000, -6000));
    setFormatLanguage("en");
    try {
      expect(marginalSentence(m, DICTS.en)).toBe(
        "The extra 5 kWh cost DKK 20,000 and save DKK 15,000–20,000 over the lifetime.",
      );
    } finally {
      setFormatLanguage("da");
    }
  });
});
