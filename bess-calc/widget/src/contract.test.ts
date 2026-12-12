import { describe, expect, it } from "vitest";
import {
  buildBaseRequest,
  buildOverrides,
  defaultValues,
  validateAll,
} from "./advanced/fields";
import { contractFieldDisabled, legacyScenarioValue } from "./advanced/contractFields";
import { makeSeed, seededDefaults } from "./advanced/prefill";
import { parseScenario } from "./advanced/scenario";
import {
  contractErrors,
  contractSite,
  contractStated,
  contractSummary,
  EMPTY_CONTRACT,
  dkkToOreInclVat,
  oreInclVatToDkk,
} from "./contract";
import type { BatterySpec } from "./types";

const battery: BatterySpec = {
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

describe("contract draft -> engine site fields", () => {
  it("sends nothing when nothing is entered", () => {
    expect(contractSite(undefined)).toEqual({});
    expect(contractSite(EMPTY_CONTRACT)).toEqual({});
    expect(contractStated(EMPTY_CONTRACT)).toBe(false);
  });

  it("converts øre incl. VAT to DKK ex VAT for buy-side prices", () => {
    expect(oreInclVatToDkk(5)).toBe(0.04); // the engine default, bit for bit
    expect(dkkToOreInclVat(0.04)).toBe(5);
    expect(contractSite({ ...EMPTY_CONTRACT, markupOre: "12,5" })).toEqual({
      supplier_markup_dkk_kwh: 0.1,
    });
    expect(contractSite({ ...EMPTY_CONTRACT, type: "fixed", fixedOre: "125", markupOre: "9" })).toEqual({
      contract: "fixed",
      fixed_price_dkk_kwh: 1,
    });
  });

  it("takes sell-side figures as entered (no VAT on private sales)", () => {
    expect(contractSite({ ...EMPTY_CONTRACT, sellFeeOre: "2" })).toEqual({ sell_fee_dkk_kwh: 0.02 });
    expect(contractSite({ ...EMPTY_CONTRACT, sellMode: "fixed", sellFixedOre: "40", sellFeeOre: "2" })).toEqual({
      sell_price_fixed_dkk_kwh: 0.4,
    });
    // Without PV there is nothing to sell.
    expect(contractSite({ ...EMPTY_CONTRACT, sellFeeOre: "2" }, false)).toEqual({});
  });

  it("keeps the subscription as information", () => {
    expect(contractSite({ ...EMPTY_CONTRACT, subscriptionKr: "29" })).toEqual({ subscription_dkk_month: 29 });
  });

  it("validates in Danish", () => {
    expect(contractErrors({ ...EMPTY_CONTRACT, type: "fixed" }).fixedOre).toMatch(/Angiv fastprisen/);
    expect(contractErrors({ ...EMPTY_CONTRACT, markupOre: "abc" }).markupOre).toBe("Skal være et tal.");
    expect(contractErrors({ ...EMPTY_CONTRACT, markupOre: "250" }).markupOre).toMatch(/mellem 0 og 100/);
    expect(contractErrors({ ...EMPTY_CONTRACT, sellMode: "fixed" }).sellFixedOre).toBeDefined();
    expect(contractErrors({ ...EMPTY_CONTRACT, sellMode: "fixed" }, false)).toEqual({});
    expect(contractErrors(EMPTY_CONTRACT)).toEqual({});
  });

  it("summarises an echoed contract, and nothing for the standard one", () => {
    expect(contractSummary({ supplier_markup_dkk_kwh: 0.04, contract: "spot" })).toBeNull();
    expect(
      contractSummary({ contract: "fixed", fixed_price_dkk_kwh: 1.08, subscription_dkk_month: 29 }),
    ).toBe("Fastpris 135 øre/kWh inkl. moms · abonnement 29 kr./md. (ikke medregnet)");
    expect(contractSummary({ contract: "spot", supplier_markup_dkk_kwh: 0.1, sell_fee_dkk_kwh: 0.02 })).toBe(
      "Timepris: spotpris + 12,5 øre/kWh inkl. moms · salg til spotpris minus 2 øre/kWh",
    );
  });
});

describe("Avanceret: Elaftale section", () => {
  const defaults = defaultValues(battery);

  it("adds nothing to the request while untouched", () => {
    expect(buildBaseRequest(battery, defaults, defaults).site).toEqual({ price_area: "DK1", dso: "n1" });
    expect(buildOverrides(defaults, defaults, null)).toEqual({});
  });

  it("sends the contract in site, never as an override", () => {
    const values = {
      ...defaults,
      "pv.enabled": true,
      "contract.type": "fixed",
      "contract.fixed_price_ore": "100",
      "contract.subscription_dkk": "39",
      "contract.sell_fee_ore": "3",
    };
    const site = buildBaseRequest(battery, defaults, values).site;
    expect(site).toEqual({
      price_area: "DK1",
      dso: "n1",
      contract: "fixed",
      fixed_price_dkk_kwh: 0.8,
      sell_fee_dkk_kwh: 0.03,
      subscription_dkk_month: 39,
    });
    const overrides = buildOverrides(values, defaults, null);
    expect(JSON.stringify(overrides)).not.toMatch(/contract|markup/);
  });

  it("disables fields that do not apply and requires a fixed price", () => {
    const fixed = { ...defaults, "contract.type": "fixed" };
    expect(contractFieldDisabled("contract.markup_ore", fixed)).toBe(true);
    expect(contractFieldDisabled("contract.fixed_price_ore", fixed)).toBe(false);
    expect(contractFieldDisabled("contract.sell_fee_ore", defaults)).toBe(true); // no PV
    expect(validateAll(fixed)["contract.fixed_price_ore"]).toMatch(/Angiv fastprisen/);
    expect(validateAll(defaults)["contract.fixed_price_ore"]).toBeUndefined();
  });

  it("is seeded from Overblik's Din elaftale", () => {
    const seed = makeSeed(
      {
        postcodeText: "8000",
        annualKwh: 4500,
        profile: "base",
        pvChoice: "considering",
        pvKwpText: "6",
        pvOrientation: "S",
        pvPriceText: "",
        batteryName: battery.name,
        batteryPriceText: "",
        contract: { ...EMPTY_CONTRACT, markupOre: "12", sellFeeOre: "2" },
      },
      { products: [battery], pv_products: [] },
    );
    expect(seed.summary).toContain("elaftale");
    const seeded = seededDefaults(battery, seed);
    expect(seeded["contract.markup_ore"]).toBe("12");
    // Seeded, untouched form -> the same site fields as Overblik sends.
    expect(buildBaseRequest(battery, seeded, seeded).site).toMatchObject({
      supplier_markup_dkk_kwh: 0.096,
      sell_fee_dkk_kwh: 0.02,
    });
  });

  it("maps the old kr./kWh markup field of saved scenarios", () => {
    expect(legacyScenarioValue("grid.supplier_markup_dkk_kwh", 0.08)).toEqual(["contract.markup_ore", "10"]);
    const s = parseScenario(
      JSON.stringify({
        kind: "besscalc-scenario",
        version: 1,
        values: { "grid.supplier_markup_dkk_kwh": "0.1" },
      }),
    );
    expect(s.values["contract.markup_ore"]).toBe("12,5");
  });
});
