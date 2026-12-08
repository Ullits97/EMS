import { describe, expect, it } from "vitest";
import type { BatterySpec, PVProduct } from "../types";
import {
  buildBaseRequest,
  buildOverrides,
  defaultValues,
  orientationForAzimuth,
  validateAll,
  validatePostcode,
  withPostcode,
} from "./fields";
import { makeSeed, seedKey, seedProduct, seededDefaults, type OverviewDraft } from "./prefill";

const small: BatterySpec = {
  name: "Kompakt 5 kWh",
  capacity_kwh: 5,
  power_kw: 3,
  roundtrip_efficiency: 0.93,
  depth_of_discharge: 0.9,
  calendar_degradation_pct_yr: 1.5,
  cycle_life: 6000,
  lifetime_years: 15,
  price_dkk_installed: 32000,
};
const big: BatterySpec = { ...small, name: "Standard 10 kWh", capacity_kwh: 10, power_kw: 5, price_dkk_installed: 52000 };
const pvProducts: PVProduct[] = [
  { name: "Lille anlæg", kwp: 4, price_dkk_installed: 40000 },
  { name: "Mellem anlæg", kwp: 6, price_dkk_installed: 54000 },
];
const catalog = { products: [small, big], pv_products: pvProducts };

const draft: OverviewDraft = {
  postcodeText: "2100",
  annualKwh: 8000,
  profile: "base_ev",
  pvChoice: "existing",
  pvKwpText: "7,5",
  pvOrientation: "SE_SW",
  pvName: undefined,
  pvPriceText: "",
  batteryName: "Standard 10 kWh",
  batteryPriceText: "52000",
};

describe("makeSeed", () => {
  it("carries postcode, household, existing solar and battery over", () => {
    const seed = makeSeed(draft, catalog);
    expect(seed.productName).toBe("Standard 10 kWh");
    expect(seed.values).toMatchObject({
      "site.postcode": "2100",
      "grid.price_area": "DK2",
      "grid.dso": "radius",
      "household.annual_kwh": "8000",
      "household.profile": "base_ev",
      "pv.enabled": true,
      "pv.ownership": "existing",
      "pv.kwp": "7,5",
      "pv.azimuth_deg": "135",
      "battery.price_dkk": "52000",
    });
    expect(seed.values["pv.price_dkk"]).toBeUndefined(); // existing solar: no price
    expect(seed.summary).toContain("postnummer 2100 (DK2)");
    expect(seed.summary).toContain("eksisterende solceller 7,5 kWp");
  });

  it("leaves fields at the catalog defaults where Overblik has nothing", () => {
    const seed = makeSeed({ ...draft, postcodeText: "21", pvChoice: "none", batteryName: "auto" }, catalog);
    expect(seed.productName).toBeNull();
    expect(seed.values["site.postcode"]).toBeUndefined();
    expect(seed.values["grid.price_area"]).toBeUndefined();
    expect(seed.values["pv.enabled"]).toBeUndefined();
    expect(seed.notes.join(" ")).toContain("Batterimodellen er ikke valgt");
    const defaults = seededDefaults(seedProduct(seed, catalog), seed);
    expect(defaults["grid.price_area"]).toBe("DK1");
    expect(defaults["pv.enabled"]).toBe(false);
    expect(defaults["battery.price_dkk"]).toBe("32000");
  });

  it("uses a chosen catalog PV product, and flags 'auto'", () => {
    const chosen = makeSeed({ ...draft, pvChoice: "considering", pvName: "Mellem anlæg" }, catalog);
    expect(chosen.values["pv.kwp"]).toBe("6");
    expect(chosen.values["pv.price_dkk"]).toBe("54000");
    const auto = makeSeed({ ...draft, pvChoice: "considering", pvName: "auto" }, catalog);
    expect(auto.values["pv.kwp"]).toBeUndefined();
    expect(auto.notes.join(" ")).toContain("Solcellestørrelsen er ikke valgt");
  });

  it("only applies the seeded battery price to the seeded model", () => {
    const seed = makeSeed({ ...draft, batteryPriceText: "49000" }, catalog);
    expect(seededDefaults(big, seed)["battery.price_dkk"]).toBe("49000");
    expect(seededDefaults(small, seed)["battery.price_dkk"]).toBe("32000");
  });

  it("seedKey changes when Overblik changes", () => {
    const a = makeSeed(draft, catalog);
    expect(seedKey(a)).toBe(seedKey(makeSeed({ ...draft }, catalog)));
    expect(seedKey(a)).not.toBe(seedKey(makeSeed({ ...draft, postcodeText: "8000" }, catalog)));
  });

  it("returns an empty seed without a draft", () => {
    expect(makeSeed(null, catalog).summary).toBe("");
  });
});

describe("postcode in Avanceret", () => {
  it("validates like Overblik", () => {
    expect(validatePostcode("")).toBeNull();
    expect(validatePostcode("2100")).toBeNull();
    expect(validatePostcode("8000")).toBeNull();
    expect(validatePostcode("0999")).toBe("Ukendt postnummer.");
    expect(validatePostcode("21")).toBe("Ukendt postnummer.");
    const values = { ...defaultValues(small), "site.postcode": "0001" };
    expect(validateAll(values)["site.postcode"]).toBe("Ukendt postnummer.");
  });

  it("sets price area and DSO from a valid postcode", () => {
    const v = withPostcode(defaultValues(small), "2100");
    expect(v["grid.price_area"]).toBe("DK2");
    expect(v["grid.dso"]).toBe("radius");
    const jy = withPostcode(v, "8000");
    expect(jy["grid.price_area"]).toBe("DK1");
    expect(jy["grid.dso"]).toBe("n1");
    const partial = withPostcode(jy, "21");
    expect(partial["grid.price_area"]).toBe("DK1"); // incomplete: leaves the mapping alone
  });

  it("is not sent as an override, but a changed postcode sends price area and DSO", () => {
    const seed = makeSeed({ ...draft, postcodeText: "8000" }, catalog);
    const defaults = seededDefaults(big, seed);
    const values = withPostcode(defaults, "2100");
    expect(buildOverrides(values, defaults, null)).toEqual({ grid: { price_area: "DK2", dso: "radius" } });
  });
});

describe("base request equals what Overblik sends", () => {
  it("DK2 postcode + existing solar, no edits -> no overrides, same request", () => {
    const seed = makeSeed(draft, catalog);
    const defaults = seededDefaults(seedProduct(seed, catalog), seed);
    const values = { ...defaults };
    expect(buildOverrides(values, defaults, null)).toEqual({});
    const req = buildBaseRequest(big, defaults, values);
    expect(req.site).toEqual({ price_area: "DK2", dso: "radius" });
    expect(req.consumption).toEqual({ annual_kwh: 8000, profile: "base_ev" });
    expect(req.battery).toEqual(big);
    expect(req.pv).toEqual({
      kwp: 7.5,
      orientation: "SE_SW",
      tilt_deg: 35,
      price_dkk_installed: null,
      ownership: "existing",
    });
  });

  it("sends the chosen ownership from the form, and no PV when off", () => {
    const seed = makeSeed({ ...draft, pvChoice: "none" }, catalog);
    const defaults = seededDefaults(big, seed);
    expect(buildBaseRequest(big, defaults, defaults).pv).toBeNull();
    const on = { ...defaults, "pv.enabled": true, "pv.ownership": "existing" };
    expect(buildBaseRequest(big, defaults, on).pv?.ownership).toBe("existing");
    expect(buildOverrides(on, defaults, null)).toEqual({ pv: { enabled: true } });
  });

  it("existing solar ignores a PV price edit", () => {
    const defaults = seededDefaults(big, makeSeed(draft, catalog));
    const values = { ...defaults, "pv.price_dkk": "50000" };
    expect(buildOverrides(values, defaults, null)).toEqual({});
  });

  it("without baseline keeps the legacy DK1 request", () => {
    expect(buildBaseRequest(big).site).toEqual({ price_area: "DK1", dso: "n1" });
  });

  it("maps azimuth to orientation like the engine", () => {
    expect(orientationForAzimuth(180)).toBe("S");
    expect(orientationForAzimuth(135)).toBe("SE_SW");
    expect(orientationForAzimuth(225)).toBe("SE_SW");
    expect(orientationForAzimuth(90)).toBe("E_W");
    expect(orientationForAzimuth(270)).toBe("E_W");
  });
});
