import { describe, expect, it } from "vitest";
import { dkk, dkkInterval, paybackYearsText, pyNum, years } from "./format";

describe("dkk", () => {
  it("rounds to whole kroner with Danish thousands separator", () => {
    expect(dkk(12345.6)).toBe("12.346 kr.");
    expect(dkk(0)).toBe("0 kr.");
    expect(dkk(999.4)).toBe("999 kr.");
  });
});

describe("years", () => {
  it("uses a Danish decimal comma and at most one decimal", () => {
    expect(years(7.84)).toBe("7,8");
    expect(years(12)).toBe("12");
  });
});

describe("dkkInterval", () => {
  it("collapses near-identical bounds to a single amount", () => {
    expect(dkkInterval(10000, 10049)).toBe("10.000 kr.");
  });

  it("shows a range with an en dash otherwise", () => {
    expect(dkkInterval(10000, 12500)).toBe("10.000 kr. – 12.500 kr.");
  });

  it("compares the rounded bounds", () => {
    expect(dkkInterval(1000.4, 1049.6)).toBe("1.000 kr. – 1.050 kr.");
  });
});

describe("paybackYearsText", () => {
  const never = "Tjener sig ikke hjem";

  it("returns the fallback text when neither bound pays back", () => {
    expect(paybackYearsText(null, null, never)).toBe(never);
  });

  it("shows an approximate single value for a narrow interval", () => {
    expect(paybackYearsText(8.1, 8.3, never)).toBe("ca. 8,1 år");
  });

  it("shows a range for a wide interval", () => {
    expect(paybackYearsText(7.5, 11.2, never)).toBe("7,5–11,2 år");
  });

  it("marks a half-open interval as 'eller mere'", () => {
    expect(paybackYearsText(9.4, null, never)).toBe("9,4 år eller mere");
    expect(paybackYearsText(null, 13, never)).toBe("13 år eller mere");
  });
});

describe("pyNum", () => {
  it("rounds like Python's format (exact ties half-even) with a decimal comma", () => {
    expect(pyNum(0.125, 2)).toBe("0,12");
    expect(pyNum(0.375, 2)).toBe("0,38");
    expect(pyNum(0.135, 2)).toBe("0,14");
    expect(pyNum(0.0623, 2)).toBe("0,06");
    expect(pyNum(2.5, 0)).toBe("2");
    expect(pyNum(0, 2)).toBe("0,00");
  });
});
