// axe-core WCAG 2.x A/AA scans and no-horizontal-scroll checks of every
// screen the widget has: input (all optional fields open, info tooltip,
// validation error), loading, the fullest result (PV + battery both on
// "Anbefal størrelse", so every comparison and PV section renders), the
// chart tooltip and the lead form after submission.
import {
  T,
  expect,
  expectNoA11yViolations,
  expectNoHorizontalScroll,
  expectResult,
  openWidget,
  submitButton,
  test,
} from "./fixtures";

test("accessibility and layout of input, result and lead screens", async ({ page }) => {
  await openWidget(page);
  await expectNoA11yViolations(page, "input (initial)");

  await page.locator("#bc-postcode").fill("0999");
  await expect(page.getByText(T.unknownPostcode)).toBeVisible();
  await expectNoA11yViolations(page, "input (unknown postcode)");

  // Every optional input visible at once.
  await page.locator("#bc-postcode").fill("8000");
  await page.getByRole("button", { name: T.ownKwh }).click();
  await page.getByLabel(T.pvConsidering).check();
  await page.locator("#bc-pv").selectOption("Mellem anlæg");
  await page.locator("#bc-battery").selectOption("Standard 10 kWh");
  await page.getByRole("button", { name: "Forklaring: postnummer" }).click();
  await expect(page.locator("#bc-tip-postcode-panel")).toBeVisible();
  await expectNoA11yViolations(page, "input (all fields, tooltip open)");
  await expectNoHorizontalScroll(page, "input (all fields, tooltip open)");
  await page.keyboard.press("Escape");
  await expect(page.locator("#bc-tip-postcode-panel")).toHaveCount(0);

  // Fullest result: sweep both catalogs.
  await page.locator("#bc-pv").selectOption("auto");
  await page.locator("#bc-battery").selectOption("auto");
  await submitButton(page).click();
  await expectResult(page);
  await expect(page.getByRole("heading", { name: /Sammenligning af/ })).toHaveCount(2);
  await page.waitForLoadState("networkidle");
  await page.mouse.move(0, 0); // no stray hover tooltips in the page scan
  for (const summary of await page.locator("details.bc-details:not([open]) > summary").all()) {
    await summary.click();
  }
  await expectNoA11yViolations(page, "result");
  await expectNoHorizontalScroll(page, "result");

  // Wide tables scroll inside their own region; keyboard users must be able
  // to focus that region to scroll it (WCAG 2.1.1).
  // (battery sizes, PV sizes, no system vs. PV vs. PV + battery; the control
  // strategies are compared in cards, not a table).
  // ("Drift over året" has its own monthly table, see operation-chart.spec.ts.)
  const regions = page.locator(".bc-table-wrap:not(.bc-op .bc-table-wrap)");
  await expect(regions).toHaveCount(3);
  for (const region of await regions.all()) {
    await expect(region).toHaveAttribute("tabindex", "0");
    await expect(region).toHaveRole("region");
    await expect(region).toHaveAccessibleName(/\S/);
  }
  await regions.first().focus();
  await page.keyboard.press("Shift+Tab");
  await page.keyboard.press("Tab");
  await expect(regions.first()).toBeFocused();

  // Chart tooltip text must stay readable (phones list the values below the
  // chart instead of a floating tooltip, see savings-clarity.spec.ts).
  const phone = (page.viewportSize()?.width ?? 1000) <= 560;
  const bar = page.locator(".bc-chart path.recharts-rectangle").first();
  await bar.scrollIntoViewIfNeeded();
  await bar.hover();
  if (!phone) await expect(page.locator(".bc-chart .recharts-tooltip-item").first()).toBeVisible();
  await expectNoA11yViolations(page, "savings chart tooltip", ".bc-chart");

  await page.locator("#bc-lead-email").fill("a11y@example.com");
  await page.getByRole("button", { name: T.leadSubmit }).click();
  await expect(page.getByText(T.leadThanks)).toBeVisible();
  await expectNoA11yViolations(page, "lead submitted");
  await expectNoHorizontalScroll(page, "lead submitted");
});

test("loading state is announced and accessible", async ({ page }) => {
  await openWidget(page);
  // Hold the simulation so the loading screen can be scanned.
  let release!: () => void;
  const held = new Promise<void>((r) => (release = r));
  await page.route(/\/api\/v1\/simulate$/, async (route) => {
    await held;
    await route.fallback();
  });
  await page.locator("#bc-postcode").fill("8000");
  await submitButton(page).click();
  await expect(page.getByRole("status")).toContainText(T.loading);
  await expectNoA11yViolations(page, "loading");
  await expectNoHorizontalScroll(page, "loading");
  release();
  await expectResult(page);
});
