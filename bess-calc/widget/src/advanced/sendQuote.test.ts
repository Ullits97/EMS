import { describe, expect, it } from "vitest";
import { EMPTY_QUOTE, computeQuote } from "./quote";
import {
  buildQuotePayload,
  customerPrice,
  defaultValidUntil,
  isoDate,
  quoteLink,
  validate,
  type BuildArgs,
} from "./sendQuote";
import type { AdvancedSimulationResult } from "./types";

const strategy = (low: number, high: number) => ({
  strategy: "price_optimized",
  label_da: "Prisoptimeret",
  annual_savings_dkk_low: low,
  annual_savings_dkk_high: high,
  payback_years_low: 11.234,
  payback_years_high: 13.51,
  npv_dkk: 4234.7,
});

const result = {
  strategies: { price_optimized: strategy(3104.4, 3897.2), self_consumption: strategy(2000, 2100) },
  reference_year: 2024,
  input_echo: {
    battery: { name: "Standard 10 kWh", capacity_kwh: 10, power_kw: 5, lifetime_years: 15 },
    pv: { kwp: 6, orientation: "S" },
    consumption: { annual_kwh: 4500.4, profile: "base" },
    site: { price_area: "DK2", dso: "radius" },
    scenario: { tax_scenario: "low_2026_27" },
  },
} as unknown as AdvancedSimulationResult;

const quote = computeQuote({
  ...EMPTY_QUOTE,
  batteryCost: 40000,
  inverterCost: 8000,
  pvCost: 30000,
  installHours: 10,
  hourlyRate: 650,
  marginPct: 25,
  discountDkk: 2000,
  vatIncluded: true,
});

const today = new Date(2026, 11, 7);
const args = (over: Partial<BuildArgs> = {}): BuildArgs => ({
  productName: "Standard 10 kWh",
  quote,
  result,
  strategyKey: "price_optimized",
  strategyLabel: "Prisoptimeret",
  includePv: true,
  customerName: "  Jens Hansen ",
  leadId: "",
  validUntil: defaultValidUntil(today),
  note: " Vi kan starte i uge 12. ",
  ...over,
});

describe("buildQuotePayload", () => {
  it("contains only customer-facing figures (no cost price or margin)", () => {
    const payload = buildQuotePayload(args());
    const json = JSON.stringify(payload).toLowerCase();
    for (const word of ["cost", "margin", "avance", "kostpris", "lines", "labor"]) {
      expect(json).not.toContain(word);
    }
    expect(Object.keys(payload).sort()).toEqual(
      ["calculation", "customer_name", "note", "price", "products", "valid_until"].sort(),
    );
    expect(Object.keys(payload.price).sort()).toEqual(["discount_dkk", "excl_vat_dkk", "incl_vat_dkk", "vat_dkk"]);
    // Must not leak the cost total, the margin or cost lines as numbers either.
    const numbers = JSON.stringify(payload);
    expect(numbers).not.toContain(String(quote.costTotalDkk));
    expect(numbers).not.toContain(String(quote.marginDkk));
  });

  it("uses the price incl. VAT and the customer total", () => {
    const p = buildQuotePayload(args()).price;
    expect(p.incl_vat_dkk).toBe(quote.customerTotalDkk);
    expect(p.excl_vat_dkk + p.vat_dkk).toBe(p.incl_vat_dkk);
    expect(p.discount_dkk).toBe(2000);
  });

  it("always adds VAT, also when the installer quote is ex VAT", () => {
    const exVat = computeQuote({ ...EMPTY_QUOTE, batteryCost: 75000, marginPct: 25, vatIncluded: false });
    expect(exVat.customerTotalDkk).toBe(100000);
    expect(customerPrice(exVat)).toEqual({ excl_vat_dkk: 100000, discount_dkk: 0, vat_dkk: 25000, incl_vat_dkk: 125000 });
  });

  it("summarises products and calculation, trimmed and rounded", () => {
    const p = buildQuotePayload(args());
    expect(p.customer_name).toBe("Jens Hansen");
    expect(p.note).toBe("Vi kan starte i uge 12.");
    expect(p.products.map((x) => x.name)).toEqual(["Standard 10 kWh", "Solcelleanlæg"]);
    expect(p.products[0].detail).toContain("10 kWh / 5 kW");
    expect(p.calculation.inputs).toMatchObject({ annual_kwh: 4500, pv_kwp: 6, price_area: "DK2", lifetime_years: 15 });
    expect(p.calculation.results).toEqual({
      annual_savings_dkk_low: 3100,
      annual_savings_dkk_high: 3900,
      payback_years_low: 11.2,
      payback_years_high: 13.5,
      npv_dkk: 4200,
    });
    expect(p.calculation.reference_year).toBe(2024);
    expect(p.lead_id).toBeUndefined();
  });

  it("omits PV when it is not part of the calculation and links a lead", () => {
    const p = buildQuotePayload(args({ includePv: false, leadId: " 42 ", customerName: "" }));
    expect(p.products).toHaveLength(1);
    expect(p.calculation.inputs.pv_kwp).toBeNull();
    expect(p.lead_id).toBe(42);
    expect(p.customer_name).toBeUndefined();
  });

  it("uses the chosen strategy", () => {
    const p = buildQuotePayload(args({ strategyKey: "self_consumption" }));
    expect(p.calculation.results.annual_savings_dkk_low).toBe(2000);
  });
});

describe("validate", () => {
  it("accepts a normal quote", () => {
    expect(validate(args(), today)).toEqual([]);
  });
  it("flags lead id, dates, price and long notes", () => {
    expect(validate(args({ leadId: "abc" }), today)).toContain("leadId");
    expect(validate(args({ validUntil: "2026-12-06" }), today)).toContain("validUntil");
    expect(validate(args({ validUntil: "2028-01-01" }), today)).toContain("validUntil");
    expect(validate(args({ validUntil: isoDate(today) }), today)).toEqual([]);
    expect(validate(args({ note: "x".repeat(2001) }), today)).toContain("note");
    expect(validate(args({ quote: computeQuote(EMPTY_QUOTE) }), today)).toContain("price");
  });
});

describe("dates and links", () => {
  it("defaults to 30 days ahead in local time", () => {
    expect(defaultValidUntil(today)).toBe("2027-01-06");
    expect(isoDate(new Date(2026, 0, 5))).toBe("2026-01-05");
  });
  it("builds absolute links from the API base", () => {
    expect(quoteLink("https://api.example.dk/", "/tilbud/abc", "https://shop.dk")).toBe("https://api.example.dk/tilbud/abc");
    expect(quoteLink("", "/tilbud/abc", "https://shop.dk")).toBe("https://shop.dk/tilbud/abc");
    expect(quoteLink("/bess", "/tilbud/abc", "https://shop.dk")).toBe("https://shop.dk/bess/tilbud/abc");
  });
});
