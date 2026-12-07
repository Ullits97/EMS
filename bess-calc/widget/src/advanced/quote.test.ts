import { describe, expect, it } from "vitest";
import { EMPTY_QUOTE, computeQuote, quoteErrors, type QuoteInput } from "./quote";

const q = (over: Partial<QuoteInput>): QuoteInput => ({ ...EMPTY_QUOTE, ...over });

describe("computeQuote", () => {
  it("applies margin as dækningsgrad on the selling price", () => {
    const r = computeQuote(q({ batteryCost: 75000, marginPct: 25, vatIncluded: false }));
    expect(r.costTotalDkk).toBe(75000);
    expect(r.saleExVatDkk).toBe(100000);
    expect(r.marginDkk).toBe(25000);
    expect(r.marginPctEffective).toBeCloseTo(25, 10);
    expect(r.customerTotalDkk).toBe(100000);
    expect(r.vatDkk).toBe(0);
  });

  it("adds 25 % VAT when enabled", () => {
    const r = computeQuote(q({ batteryCost: 75000, marginPct: 25, vatIncluded: true }));
    expect(r.vatDkk).toBe(25000);
    expect(r.customerTotalDkk).toBe(125000);
  });

  it("includes labor = hours x rate and other costs", () => {
    const r = computeQuote(
      q({ batteryCost: 40000, inverterCost: 10000, installHours: 8, hourlyRate: 650, otherCost: 800, marginPct: 0, vatIncluded: false }),
    );
    expect(r.laborDkk).toBe(5200);
    expect(r.costTotalDkk).toBe(56000);
    expect(r.customerTotalDkk).toBe(56000);
    expect(r.marginDkk).toBe(0);
  });

  it("subtracts the discount before VAT and reduces the margin", () => {
    const r = computeQuote(q({ batteryCost: 75000, marginPct: 25, discountDkk: 5000, vatIncluded: true }));
    expect(r.discountDkk).toBe(5000);
    expect(r.netExVatDkk).toBe(95000);
    expect(r.customerTotalDkk).toBe(118750);
    expect(r.marginDkk).toBe(20000);
    expect(r.marginPctEffective).toBeCloseTo((20000 / 95000) * 100, 10);
  });

  it("caps the discount at the selling price", () => {
    const r = computeQuote(q({ batteryCost: 1000, marginPct: 0, discountDkk: 5000 }));
    expect(r.discountDkk).toBe(1000);
    expect(r.customerTotalDkk).toBe(0);
    expect(r.marginPctEffective).toBe(0);
  });

  it("rounds to whole kroner and keeps the split exact", () => {
    const r = computeQuote(
      q({ batteryCost: 33333.33, inverterCost: 0.4, pvCost: 22222.22, mountingCost: 1111.11, installHours: 7.5, hourlyRate: 633.33, marginPct: 23.7, vatIncluded: true }),
    );
    for (const v of [r.costTotalDkk, r.saleExVatDkk, r.vatDkk, r.customerTotalDkk, r.batteryShareDkk, r.pvShareDkk]) {
      expect(Number.isInteger(v)).toBe(true);
    }
    expect(r.batteryShareDkk + r.pvShareDkk).toBe(r.customerTotalDkk);
    expect(r.laborDkk).toBe(Math.round(7.5 * 633.33));
  });

  it("allocates PV lines and shared costs pro rata", () => {
    const r = computeQuote(
      q({ batteryCost: 30000, inverterCost: 10000, pvCost: 30000, mountingCost: 10000, installHours: 10, hourlyRate: 800, marginPct: 20, vatIncluded: true }),
    );
    // direct battery 40k, PV 40k -> 50/50 split of the customer price
    expect(r.pvShareDkk).toBe(Math.round(r.customerTotalDkk / 2));
    const noPv = computeQuote(
      q({ batteryCost: 30000, inverterCost: 10000, pvCost: 30000, mountingCost: 10000, marginPct: 20 }),
      false,
    );
    expect(noPv.pvShareDkk).toBe(0);
    expect(noPv.batteryShareDkk).toBe(noPv.customerTotalDkk);
  });

  it("treats negative/NaN inputs as zero and reports them", () => {
    const bad = q({ batteryCost: -100, pvCost: Number.NaN, marginPct: 95 });
    expect(computeQuote(bad).costTotalDkk).toBe(0);
    const errors = quoteErrors(bad);
    expect(errors.some((e) => e.startsWith("Batteri"))).toBe(true);
    expect(errors.some((e) => e.startsWith("Avance"))).toBe(true);
    expect(quoteErrors(q({ batteryCost: 1 }))).toEqual([]);
  });
});
