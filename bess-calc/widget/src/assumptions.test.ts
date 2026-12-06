import { describe, expect, it } from "vitest";
import { assumptionSeverity, hasSyntheticWarning, unverifiedNotes } from "./assumptions";

const SYNTHETIC =
  "ADVARSEL: Referencedata er syntetiske pladsholdere — kør ingestion-scripts før brug.";
const TARIFF = "Netselskab: Radius, tarifversion 2025-01-01 (satser ikke verificeret).";
const NEUTRAL = "Nutidsværdi (NPV) beregnet med 4.0% diskonteringsrente.";

describe("hasSyntheticWarning", () => {
  it("returns the ADVARSEL line when present", () => {
    expect(hasSyntheticWarning([NEUTRAL, SYNTHETIC, TARIFF])).toBe(SYNTHETIC);
  });

  it("returns null without a warning", () => {
    expect(hasSyntheticWarning([NEUTRAL, TARIFF])).toBeNull();
    expect(hasSyntheticWarning([])).toBeNull();
  });

  it("only matches the prefix", () => {
    expect(hasSyntheticWarning(["Se ADVARSEL ovenfor"])).toBeNull();
  });
});

describe("unverifiedNotes", () => {
  it("keeps only lines flagged as unverified, in order", () => {
    const other = "Salg afregnes som spot (regler ikke verificeret).";
    expect(unverifiedNotes([SYNTHETIC, TARIFF, NEUTRAL, other])).toEqual([TARIFF, other]);
  });
});

describe("assumptionSeverity", () => {
  it("classifies each kind of line", () => {
    expect(assumptionSeverity(SYNTHETIC)).toBe("critical");
    expect(assumptionSeverity(TARIFF)).toBe("warning");
    expect(assumptionSeverity(NEUTRAL)).toBe("neutral");
  });

  it("ranks the synthetic warning above unverified wording", () => {
    expect(assumptionSeverity("ADVARSEL: satser ikke verificeret")).toBe("critical");
  });
});
