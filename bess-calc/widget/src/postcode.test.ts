import { describe, expect, it } from "vitest";
import { mapPostcode } from "./postcode";

describe("mapPostcode", () => {
  it.each([
    [1000, "radius", "DK2"],
    [2100, "radius", "DK2"],
    [3699, "radius", "DK2"],
    [3700, "cerius", "DK2"],
    [3790, "cerius", "DK2"],
    [4000, "cerius", "DK2"],
    [4999, "cerius", "DK2"],
    [5000, "n1", "DK1"],
    [8000, "n1", "DK1"],
    [9999, "n1", "DK1"],
  ])("maps %i to %s / %s", (postcode, dso, area) => {
    const site = mapPostcode(postcode);
    expect(site).not.toBeNull();
    expect(site?.dso).toBe(dso);
    expect(site?.price_area).toBe(area);
    expect(site?.label.length).toBeGreaterThan(0);
  });

  it("flags Bornholm as an approximation", () => {
    expect(mapPostcode(3700)?.label).toMatch(/Bornholm/);
  });

  it.each([0, 999, 3800, 3999, 10000, -1])("returns null for unmapped %i", (postcode) => {
    expect(mapPostcode(postcode)).toBeNull();
  });
});
