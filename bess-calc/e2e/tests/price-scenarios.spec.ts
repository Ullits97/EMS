// Price scenarios: the result renders first, then a follow-up request with
// scenario.price_scenarios fills in the low–high range under the headline and
// three scenario cards (Lav / Middel / Høj) that agree with the API.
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
  await expect(page.locator(".bc-scenario-card")).toHaveCount(3, { timeout: 60_000 });
  return body;
}

test("headline shows the low–high range and three scenario cards match the API", async ({ page }) => {
  const body = await resultWithScenarios(page);
  const [low, middle, high] = body.price_scenarios.scenarios;
  expect([low.key, middle.key, high.key]).toEqual(["low", "middle", "high"]);
  const b = (s: { strategies: Record<string, { annual_savings_dkk_avg: number }> }) =>
    s.strategies.price_optimized.annual_savings_dkk_avg;
  expect(b(low)).toBeLessThan(b(middle));
  expect(b(middle)).toBeLessThan(b(high));

  const stat = headline(page).locator(".bc-stat").first();
  await expect(stat.locator(".bc-stat-range")).toContainText(
    `(lav–høj: ${kr(b(low))}–${kr(b(high))} kr./år)`,
  );
  const cards = page.locator(".bc-scenario-card");
  await expect(cards.locator(".bc-strategy-name")).toContainText(["Lav", "Middel", "Høj"]);
  await expect(cards.nth(1)).toContainText(`${kr(b(middle))} kr./år`);
  await expect(page.locator(".bc-result")).toContainText("forudsætninger, ikke prognoser");
  // The strategy comparison is unaffected (no PV: A and B′ only).
  await expect(page.locator(".bc-strategy-card")).toHaveCount(2);
  await expectNoBrokenNumbers(page);
});

test("390 px: scenario cards stack without horizontal scroll", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 800 });
  await resultWithScenarios(page);
  const lefts = await page
    .locator(".bc-scenario-card")
    .evaluateAll((els) => els.map((e) => Math.round(e.getBoundingClientRect().left)));
  expect(new Set(lefts).size).toBe(1);
  await expectNoHorizontalScroll(page, "price scenarios");
});
