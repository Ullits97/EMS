import { describe, expect, it } from "vitest";
import type { BatterySpec } from "../types";
import { buildOverrides, defaultValues, parseNumber, validateAll } from "./fields";
import { EMPTY_QUOTE } from "./quote";
import { SCENARIO_KIND, parseScenario, scenarioText, scenarioToJson, toScenario } from "./scenario";

const product: BatterySpec = {
  name: "Standard 10 kWh",
  capacity_kwh: 10,
  power_kw: 5,
  roundtrip_efficiency: 0.92,
  depth_of_discharge: 0.9,
  calendar_degradation_pct_yr: 1.5,
  cycle_life: 6000,
  lifetime_years: 15,
  price_dkk_installed: 52000,
};

describe("scenario JSON", () => {
  it("round-trips values, quote and settings", () => {
    const values = {
      ...defaultValues(product),
      "battery.roundtrip_efficiency_pct": "88",
      "pv.enabled": true,
      "pv.kwp": "7,5",
      "ev.has_ev": true,
    };
    const quote = { ...EMPTY_QUOTE, batteryCost: 40000, discountDkk: 2000, vatIncluded: false };
    const s = toScenario("demo", product.name, values, quote, true, new Date("2026-12-01T10:00:00Z"));
    const back = parseScenario(scenarioToJson(s));
    expect(back).toEqual(s);
    expect(back.kind).toBe(SCENARIO_KIND);
  });

  it("drops unknown fields and wrong types", () => {
    const text = JSON.stringify({
      kind: SCENARIO_KIND,
      version: 1,
      product: "X",
      values: { "battery.cycle_life": 7000, "pv.enabled": "yes", "evil.field": "1", "ev.has_ev": true },
      quote: { batteryCost: "lots", marginPct: 30, vatIncluded: false, extra: 1 },
    });
    const s = parseScenario(text);
    expect(s.values).toEqual({ "battery.cycle_life": "7000", "ev.has_ev": true });
    expect(s.quote.batteryCost).toBe(0);
    expect(s.quote.marginPct).toBe(30);
    expect(s.quote.vatIncluded).toBe(false);
    expect(s.use_quote).toBe(false);
  });

  it("rejects non-scenarios with Danish messages", () => {
    expect(() => parseScenario("{nope")).toThrow("ikke gyldig JSON");
    expect(() => parseScenario('{"kind":"other"}')).toThrow("ikke et scenarie");
    expect(() => parseScenario(`{"kind":"${SCENARIO_KIND}","version":99}`)).toThrow("nyere version");
  });

  it("text summary lists changes and never the margin", () => {
    const defaults = defaultValues(product);
    const values = { ...defaults, "battery.roundtrip_efficiency_pct": "88" };
    const text = scenarioText(product.name, values, defaults, { ...EMPTY_QUOTE, batteryCost: 50000 }, true);
    expect(text).toContain("Virkningsgrad (round-trip): 88 %");
    // 50.000 / 0,75 = 66.667 kr. ex moms (rounded) -> x 1,25 = 83.333,75 -> 83.334
    expect(text).toContain("Tilbudspris: 83.334 kr. inkl. moms");
    expect(text.toLowerCase()).not.toContain("avance");
    expect(text.toLowerCase()).not.toContain("kostpris");
  });
});

describe("advanced form fields", () => {
  it("parses Danish numbers", () => {
    expect(parseNumber("0,18")).toBe(0.18);
    expect(parseNumber("15.000")).toBe(15000);
    expect(parseNumber("0.180")).toBe(0.18);
    expect(parseNumber("abc")).toBeNaN();
    expect(parseNumber("")).toBeNaN();
  });

  it("validates ranges in Danish", () => {
    const values = { ...defaultValues(product), "battery.roundtrip_efficiency_pct": "120", "battery.cycle_life": "6000,5" };
    const errors = validateAll(values);
    expect(errors["battery.roundtrip_efficiency_pct"]).toBe("Skal være mellem 50 og 100 %.");
    expect(errors["battery.cycle_life"]).toBe("Skal være et helt tal.");
    expect(validateAll(defaultValues(product))).toEqual({});
  });

  it("sends only changed fields, and nothing for defaults", () => {
    const defaults = defaultValues(product);
    expect(buildOverrides(defaults, defaults, null)).toEqual({});
    const values = {
      ...defaults,
      "battery.roundtrip_efficiency_pct": "88",
      "pv.kwp": "9", // ignored: PV off
      "ev.has_ev": true,
      "ev.charger_kw": "7,4",
      "grid.tariff.winter_peak": "1,2",
      "economics.strategy": "self_consumption",
    };
    expect(buildOverrides(values, defaults, { batteryPriceDkk: 60000, pvPriceDkk: 1000 })).toEqual({
      battery: { roundtrip_efficiency_pct: 88, price_dkk: 60000 },
      ev: { has_ev: true, charger_kw: 7.4 },
      grid: { tariff_rates_dkk_kwh: { winter_peak: 1.2 } },
      economics: { strategy: "self_consumption" },
    });
  });
});
