import { describe, expect, it } from "vitest";
import type { InputValues } from "./components/InputStep";
import {
  SHARE_KEYS,
  buildShareUrl,
  decodeShareHash,
  encodeShareHash,
  fitToCatalog,
} from "./shareLink";

const base: InputValues = {
  postcode: 8000,
  annualKwh: 4500,
  profile: "base",
  evCharging: "evening",
  hasPv: false,
  pvKwp: 6,
  pvOrientation: "S",
  batteryName: "auto",
};

const catalog = {
  products: [{ name: "Kompakt 5 kWh" }, { name: "Standard 10 kWh" }],
  pv_products: [{ name: "Solcelle 6 kWp" }],
};

describe("share hash round trip", () => {
  it("round-trips a DSO override and night EV charging", () => {
    const v: InputValues = {
      ...base,
      profile: "base_ev",
      evCharging: "night",
      dsoOverride: "trefor",
    };
    const hash = encodeShareHash(v);
    expect(hash).toContain("bc_dso=trefor");
    expect(hash).toContain("bc_ev=night");
    expect(decodeShareHash(hash)).toEqual(v);
  });

  it("defaults EV charging to evening and omits it from the link", () => {
    const v: InputValues = { ...base, profile: "base_ev" };
    expect(encodeShareHash(v)).not.toContain("bc_ev");
    expect(decodeShareHash(encodeShareHash(v))).toEqual(v);
  });

  it("rejects unknown DSOs and EV charging without an EV profile", () => {
    const ok = encodeShareHash(base);
    expect(decodeShareHash(ok + "&bc_dso=nope")).toBeNull();
    expect(decodeShareHash(ok + "&bc_ev=night")).toBeNull();
  });

  it("round-trips the minimal no-PV case", () => {
    expect(decodeShareHash("#" + encodeShareHash(base))).toEqual(base);
  });

  it("round-trips a specific battery with a price override", () => {
    const v = { ...base, batteryName: "Standard 10 kWh", batteryPriceDkk: 61000 };
    expect(decodeShareHash(encodeShareHash(v))).toEqual(v);
  });

  it("round-trips catalog PV and free-form PV", () => {
    const catalogPv: InputValues = {
      ...base,
      hasPv: true,
      pvOrientation: "E_W",
      pvName: "Solcelle 6 kWp",
      pvPriceDkk: 54000,
    };
    expect(decodeShareHash(encodeShareHash(catalogPv))).toEqual(catalogPv);
    const freeform: InputValues = { ...base, hasPv: true, pvKwp: 7.5, pvOrientation: "SE_SW" };
    expect(decodeShareHash(encodeShareHash(freeform))).toEqual(freeform);
  });

  it("handles product names with special characters", () => {
    const v = { ...base, batteryName: "Bat & Co #1 æøå 10 kWh" };
    expect(decodeShareHash(encodeShareHash(v))).toEqual(v);
  });

  it("only ever writes whitelisted keys (no contact details, no results)", () => {
    const leaky = {
      ...base,
      hasPv: true,
      pvName: "auto",
      // Extra properties a caller might accidentally pass along.
      name: "Jens Hansen",
      email: "jens@example.dk",
      phone: "12345678",
      npv: 12345,
    } as unknown as InputValues;
    const hash = encodeShareHash(leaky);
    const keys = [...new URLSearchParams(hash).keys()];
    for (const k of keys) expect(SHARE_KEYS).toContain(k);
    expect(hash).not.toMatch(/jens|example|12345678|12345/i);
  });

  it("buildShareUrl replaces any existing hash", () => {
    const url = buildShareUrl(base, "https://installer.dk/beregner?x=1#old");
    expect(url.startsWith("https://installer.dk/beregner?x=1#bc_v=1&")).toBe(true);
    expect(url).not.toContain("old");
  });
});

describe("decodeShareHash rejects bad or old hashes silently", () => {
  const good = encodeShareHash(base);
  const cases: [string, string][] = [
    ["empty", ""],
    ["just #", "#"],
    ["foreign anchor", "#kontakt"],
    ["missing version", good.replace("bc_v=1&", "")],
    ["future version", good.replace("bc_v=1", "bc_v=2")],
    ["unknown postcode", good.replace("bc_pc=8000", "bc_pc=0999")],
    ["non-numeric postcode", good.replace("bc_pc=8000", "bc_pc=80a0")],
    ["zero kWh", good.replace("bc_kwh=4500", "bc_kwh=0")],
    ["huge kWh", good.replace("bc_kwh=4500", "bc_kwh=1000000")],
    ["negative kWh", good.replace("bc_kwh=4500", "bc_kwh=-5")],
    ["bad profile", good.replace("bc_prof=base", "bc_prof=factory")],
    ["missing battery", good.replace("&bc_bat=auto", "")],
    ["price with auto battery", good + "&bc_batp=5000"],
    ["bad pv flag", good + "&bc_pv=yes&bc_or=S&bc_kwp=6"],
    ["pv without orientation", good + "&bc_pv=1&bc_kwp=6"],
    ["pv kWp out of range", good + "&bc_pv=1&bc_or=S&bc_kwp=99"],
    ["pv kWp garbage", good + "&bc_pv=1&bc_or=S&bc_kwp=1e3"],
    ["pv price with auto pv", good + "&bc_pv=1&bc_or=S&bc_pvn=auto&bc_pvp=1"],
    ["overlong name", good.replace("bc_bat=auto", "bc_bat=" + "x".repeat(500))],
  ];
  it.each(cases)("%s", (_label, hash) => {
    expect(decodeShareHash(hash)).toBeNull();
  });

  it("never throws on malformed percent-escapes", () => {
    expect(() => decodeShareHash(good.replace("bc_bat=auto", "bc_bat=%E0%A4%A"))).not.toThrow();
  });
});

describe("fitToCatalog", () => {
  it("accepts known products and auto", () => {
    expect(fitToCatalog(base, catalog)).toEqual(base);
    const v = { ...base, batteryName: "Kompakt 5 kWh", hasPv: true, pvName: "auto" };
    expect(fitToCatalog(v, catalog)).toEqual(v);
  });

  it("rejects products that no longer exist", () => {
    expect(fitToCatalog({ ...base, batteryName: "Gammel 7 kWh" }, catalog)).toBeNull();
    expect(fitToCatalog({ ...base, hasPv: true, pvName: "Gammel 4 kWp" }, catalog)).toBeNull();
  });

  it("rejects PV mode mismatches between link and tenant", () => {
    expect(fitToCatalog({ ...base, hasPv: true }, catalog)).toBeNull();
    expect(
      fitToCatalog({ ...base, hasPv: true, pvName: "auto" }, { ...catalog, pv_products: [] }),
    ).toBeNull();
  });
});
