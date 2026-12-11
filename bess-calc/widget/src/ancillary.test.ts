import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { createElement } from "react";
import {
  ANCILLARY_FORM_DEFAULT,
  ANCILLARY_MARKETS,
  ancillaryFormErrors,
  ancillaryFromForm,
  effectiveMarket,
  marketsFor,
  overviewAncillary,
} from "./ancillary";
import { AncillaryCard } from "./components/AncillaryCard";
import type { AncillaryResult } from "./types";

describe("ancillary markets", () => {
  it("offers only the markets an aggregator takes home batteries into", () => {
    expect(ANCILLARY_MARKETS.filter((m) => m.available).map((m) => m.id)).toEqual([
      "fcr_dk1",
      "fcr_d_up_dk2",
      "fcr_d_down_dk2",
    ]);
    for (const m of ANCILLARY_MARKETS.filter((x) => !x.available)) expect(m.reason).toBeTruthy();
    expect(marketsFor("DK1").map((m) => m.id)).toEqual(["fcr_dk1", "afrr_dk1", "mfrr_dk1"]);
  });

  it("maps the Overblik toggle to the area's default market", () => {
    expect(overviewAncillary("DK1")).toEqual({ market: "fcr_dk1" });
    expect(overviewAncillary("DK2")).toEqual({ market: "fcr_d_up_dk2" });
  });
});

describe("Avanceret form", () => {
  it("sends nothing when switched off", () => {
    expect(ancillaryFromForm(ANCILLARY_FORM_DEFAULT, "DK1")).toBeNull();
    expect(ancillaryFormErrors(ANCILLARY_FORM_DEFAULT, "DK1")).toEqual({});
  });

  it("builds the request block with the hour preset and optional kW", () => {
    const form = { ...ANCILLARY_FORM_DEFAULT, enabled: true, hours: "night" as const, sharePct: "20" };
    expect(ancillaryFromForm(form, "DK2")).toEqual({
      market: "fcr_d_up_dk2",
      aggregator_share: 0.2,
      fixed_fee_dkk_yr: 0,
      start_hour: 22,
      end_hour: 6,
      days: "all",
    });
    expect(ancillaryFromForm({ ...form, reservedKw: "2,5" }, "DK2")?.reserved_kw).toBe(2.5);
  });

  it("falls back to the area's default when the market belongs to the other area", () => {
    const form = { ...ANCILLARY_FORM_DEFAULT, enabled: true, market: "fcr_dk1" };
    expect(effectiveMarket(form, "DK2")).toBe("fcr_d_up_dk2");
  });

  it("rejects unavailable markets and out-of-range numbers in Danish", () => {
    const form = { ...ANCILLARY_FORM_DEFAULT, enabled: true, market: "afrr_dk1", reservedKw: "0", sharePct: "100", feeDkk: "" };
    const errors = ancillaryFormErrors(form, "DK1");
    expect(errors.market).toMatch(/Ikke for private/);
    expect(Object.keys(errors).sort()).toEqual(["feeDkk", "market", "reservedKw", "sharePct"]);
  });
});

const result: AncillaryResult = {
  market: "fcr_dk1",
  label_da: "FCR (DK1, Vestdanmark)",
  direction: "symmetric",
  reserved_kw: 2.5,
  reserved_kw_source: "default",
  power_up_kw: 3.125,
  power_down_kw: 3.125,
  reservoir_up_kwh: 1.25,
  reservoir_down_kwh: 1.25,
  reserved_hours_per_year: 8760,
  min_bid_mw: 1,
  aggregator_share: 0.25,
  fixed_fee_dkk_yr: 0,
  capacity_price_avg_dkk_mw_h: 113,
  year1_price_scale: 1.17,
  price_factor_by_year: [1.17, 0.6],
  revenue_gross_dkk_year1: 2900,
  revenue_net_dkk_year1: 2175,
  revenue_net_dkk_avg: 1500,
  revenue_net_dkk_by_year: [2175, 825],
  activation_kwh_up_per_year: 480,
  activation_kwh_down_per_year: 440,
  activation_cost_dkk_year1: 150,
  activation_cost_dkk_avg: 160,
  ancillary_net_dkk_year1: 2025,
  ancillary_net_dkk_avg: 1340,
  strategies: {
    price_optimized: {
      savings_without_dkk_year1: 3000,
      savings_with_dkk_year1: 2600,
      lost_value_dkk_year1: 400,
      savings_without_dkk_avg: 4000,
      savings_with_dkk_avg: 3500,
      lost_value_dkk_avg: 500,
      net_gain_dkk_year1: 1625,
      net_gain_dkk_avg: 840,
      total_with_ancillary_dkk_avg: 4840,
      payback_years_with_ancillary: 9.3,
      npv_dkk_with_ancillary: 1200,
    },
  },
};

const render = (a: AncillaryResult) =>
  renderToStaticMarkup(
    createElement(AncillaryCard, {
      ancillary: a,
      strategyKey: "price_optimized",
      strategyLabel: "Prisoptimeret styring",
      lifetimeYears: 15,
      avgRange: "2026–2040",
      year1Label: "2026 (år 1)",
    }),
  );

describe("AncillaryCard", () => {
  it("shows revenue, lost value and net gain separately, with both periods", () => {
    const html = render(result);
    expect(html).toContain("Indtægt efter aggregatorens andel (gns. 2026–2040)");
    expect(html).toContain("Tabt besparelse");
    expect(html).toContain("Nettogevinst");
    expect(html).toContain("2026 (år 1)");
    expect(html).toContain("+840 kr./år");
    expect(html).toContain("Kræver en aftale med en aggregator");
    expect(html).not.toContain("NaN");
  });

  it("warns when it does not pay and never prints NaN for missing fields", () => {
    const partial = {
      ...result,
      revenue_net_dkk_avg: undefined,
      price_factor_by_year: undefined,
      strategies: {
        price_optimized: { ...result.strategies.price_optimized, net_gain_dkk_avg: -300 },
      },
    } as unknown as AncillaryResult;
    const html = render(partial);
    expect(html).toContain("betaler systemydelser sig ikke");
    expect(html).not.toContain("NaN");
    expect(render({ ...result, strategies: {} })).not.toContain("NaN");
  });
});
