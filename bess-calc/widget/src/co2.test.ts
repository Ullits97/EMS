import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { createElement } from "react";
import { co2Texts, signedKg } from "./co2";
import { Co2Card } from "./components/Co2Card";
import type { Co2StrategyEffect, Co2Summary } from "./types";

const SHORT = {
  self_consumption: "Selvforbrug",
  price_optimized: "Prisoptimeret",
  optimal: "Optimal (beta)",
};

const effect = (change: number, credited = change, losses = 200): Co2StrategyEffect => ({
  with_battery_kg: 300 + change,
  change_kg: change,
  change_kg_export_credited: credited,
  import_change_kwh: 0,
  losses_kwh: losses,
});

function summary(strategies: Record<string, Co2StrategyEffect>): Co2Summary {
  return {
    method: "average_hourly_declaration",
    data_year: 2025,
    price_area: "DK1",
    avg_intensity_g_per_kwh: 65.9,
    without_battery_kg: 300,
    without_pv_kg: 350,
    strategies,
  };
}

const texts = (s: Co2Summary | null | undefined, hasPv = false) =>
  co2Texts(s, "price_optimized", hasPv, "2026 (år 1)", SHORT);

describe("co2Texts", () => {
  it("states a reduction without PV as a time shift, with share and losses", () => {
    const t = texts(summary({ price_optimized: effect(-7.3, -7.3, 259.5) }))!;
    expect(t.tone).toBe("less");
    expect(t.headline).toBe(
      "Batteriet flytter dit forbrug til timer med ca. 7 kg mindre CO₂ om året.",
    );
    expect(t.details).toContain(
      "Det svarer til ca. 2 % af CO₂ fra din elimport uden batteri (ca. 300 kg om året).",
    );
    expect(t.details.join(" ")).toContain("ca. 260 kWh om året");
    expect(t.source).toContain("2026 (år 1)");
    expect(t.source).toContain("2025 (DK1)");
  });

  it("says plainly when the battery increases emissions", () => {
    const t = texts(summary({ price_optimized: effect(9.04) }))!;
    expect(t.tone).toBe("more");
    expect(t.headline).toBe("Batteriet øger CO₂ fra din elimport med ca. 9 kg om året.");
    expect(t.details[0]).toContain("taber ca. 200 kWh");
  });

  it("reports a negligible effect without a number", () => {
    const t = texts(summary({ price_optimized: effect(0.4) }))!;
    expect(t.tone).toBe("neutral");
    expect(t.headline).toContain("stort set ikke");
    expect(t.details).toEqual([]);
  });

  it("with PV, explains that kept solar power drives the cut and gives the grid-wide figure", () => {
    const t = texts(summary({ price_optimized: effect(-118.8, -15.3) }), true)!;
    expect(t.headline).toBe("Med batteriet falder CO₂ fra din elimport med ca. 119 kg om året.");
    const pv = t.details.find((d) => d.includes("solcellestrøm"))!;
    expect(pv).toMatch(/^Det meste skyldes/);
    expect(pv).toContain("sparer batteriet ca. 15 kg CO₂ om året");
  });

  it("with PV, a grid-wide increase is named as such", () => {
    const t = texts(summary({ price_optimized: effect(-50, 4) }), true)!;
    expect(t.details.join(" ")).toContain("øger batteriet CO₂ med ca. 4 kg om året");
    const part = texts(summary({ price_optimized: effect(-50, -30) }), true)!;
    expect(part.details.join(" ")).toContain("En del skyldes");
  });

  it("lists the other strategies with signs", () => {
    const t = texts(
      summary({
        self_consumption: effect(-109.6),
        price_optimized: effect(-118.8),
        optimal: effect(0.2),
      }),
    )!;
    expect(t.others).toBe("Andre styringer: Selvforbrug −110 kg · Optimal (beta) ±0 kg");
    expect(signedKg(9.4)).toBe("+9 kg");
  });

  it("returns null for missing or incomplete data (no NaN)", () => {
    expect(texts(undefined)).toBeNull();
    expect(texts(null)).toBeNull();
    expect(texts(summary({ self_consumption: effect(-1) }))).toBeNull();
    expect(texts(summary({ price_optimized: effect(Number.NaN) }))).toBeNull();
  });
});

describe("Co2Card", () => {
  it("renders the headline and nothing without data", () => {
    const html = renderToStaticMarkup(
      createElement(Co2Card, {
        co2: summary({ price_optimized: effect(-7.3) }),
        strategy: "price_optimized",
        hasPv: false,
        year1Label: "2026 (år 1)",
      }),
    );
    expect(html).toContain("CO₂ · prisoptimeret styring, 2026 (år 1)");
    expect(html).toContain("7 kg mindre CO₂");
    expect(html).not.toContain("NaN");
    const empty = renderToStaticMarkup(
      createElement(Co2Card, {
        co2: undefined,
        strategy: "price_optimized",
        hasPv: false,
        year1Label: "2026 (år 1)",
      }),
    );
    expect(empty).toBe("");
  });
});
