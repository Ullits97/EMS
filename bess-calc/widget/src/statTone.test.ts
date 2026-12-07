import { describe, expect, it } from "vitest";
import { npvValueClass, paybackValueClass } from "./statTone";

describe("statTone", () => {
  it("shows a payback beyond the battery lifetime in the neutral colour", () => {
    expect(paybackValueClass(null, null)).toContain("bc-stat-value--negative");
  });

  it("keeps the brand colour for a payback within the lifetime", () => {
    expect(paybackValueClass(9.5, 11)).toBe("bc-stat-value");
    // Only one bound beyond the lifetime still pays back in the good case.
    expect(paybackValueClass(13.9, null)).toBe("bc-stat-value");
  });

  it("shows a negative NPV in the neutral colour", () => {
    expect(npvValueClass(-4200)).toContain("bc-stat-value--negative");
    expect(npvValueClass(0)).toBe("bc-stat-value");
    expect(npvValueClass(1500)).toBe("bc-stat-value");
  });
});
