// Price-year scenarios: the result renders first, then a follow-up request with
// scenario.price_scenarios fills in the low–high range under the headline and
// one card per historical price year (2021, 2023, 2024, 2025 + 2022 apart as
// the energy-crisis comparison) that agree with the API.
import type { Page } from "@playwright/test";
import {
  expect,
  expectNoBrokenNumbers,
  expectNoHorizontalScroll,
  expectResult,
  headline,
  openWidget,
  submitButton,
  test,
} from "./fixtures";

const kr = (v: number) => Math.round(v).toLocaleString("da-DK");

interface Scenario {
  year: number;
  in_range: boolean;
  reference: boolean;
  strategies: Record<string, { annual_savings_dkk_avg: number }>;
}

async function resultWithScenarios(page: Page) {
  await openWidget(page);
  await page.locator("#bc-postcode").fill("2100");
  const scenarioResponse = page.waitForResponse(
    (r) =>
      r.url().endsWith("/api/v1/simulate") &&
      (r.request().postData() ?? "").includes('"price_scenarios":true'),
    { timeout: 60_000 },
  );
  await submitButton(page).click();
  await expectResult(page);
  const body = await (await scenarioResponse).json();
  await expect(page.locator(".bc-scenario-card")).toHaveCount(5, { timeout: 60_000 });
  return body;
}

test("headline shows the low–high range over the real price years and cards match the API", async ({ page }) => {
  const body = await resultWithScenarios(page);
  const scenarios: Scenario[] = body.price_scenarios.scenarios;
  expect(scenarios.map((s) => s.year)).toEqual([2021, 2022, 2023, 2024, 2025]);
  const b = (s: Scenario) => s.strategies.price_optimized.annual_savings_dkk_avg;
  const inRange = scenarios.filter((s) => s.in_range);
  const lo = Math.min(...inRange.map(b));
  const hi = Math.max(...inRange.map(b));

  const stat = headline(page).locator(".bc-stat").first();
  await expect(stat.locator(".bc-stat-range")).toContainText(`(lav–høj: ${kr(lo)}–${kr(hi)} kr./år)`);
  const main = page.locator(".bc-scenario-cards").first().locator(".bc-scenario-card");
  await expect(main.locator(".bc-strategy-name")).toContainText(["2021", "2023", "2024", "2025"]);
  for (const [i, s] of inRange.entries()) {
    await expect(main.nth(i)).toContainText(`${kr(b(s))} kr./år`);
  }
  // The reference year is the regular calculation shown in the headline.
  const ref = scenarios.find((s) => s.reference)!;
  await expect(stat.locator(".bc-stat-value")).toContainText(kr(b(ref)));
  await expect(page.locator(".bc-scenario-card--main")).toContainText("2025");
  const crisis = page.locator(".bc-scenario-card--outlier");
  await expect(crisis).toHaveCount(1);
  await expect(crisis).toContainText("2022");
  await expect(crisis).toContainText("energikrise");
  await expect(page.locator(".bc-result")).toContainText("forudsætninger, ikke prognoser");
  await expect(page.locator(".bc-scenario-method")).toContainText("samme gennemsnitspris som 2025");
  // The strategy comparison is unaffected (no PV: A and B′ only).
  await expect(page.locator(".bc-strategy-card")).toHaveCount(2);
  await expectNoBrokenNumbers(page);
});

test("390 px: price-year cards stack without horizontal scroll", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 800 });
  await resultWithScenarios(page);
  const lefts = await page
    .locator(".bc-scenario-card")
    .evaluateAll((els) => els.map((e) => Math.round(e.getBoundingClientRect().left)));
  expect(new Set(lefts).size).toBe(1);
  await expectNoHorizontalScroll(page, "price scenarios");
});
