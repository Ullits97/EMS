// "Drift over året": the year-1 operation view loads only when opened,
// switches strategy, zooms (buttons, pan, keyboard), exports a Danish CSV and
// fits a 390 px phone.
import { readFileSync } from "node:fs";
import type { Page } from "@playwright/test";
import {
  expect,
  expectNoA11yViolations,
  expectNoBrokenNumbers,
  expectNoHorizontalScroll,
  expectResult,
  openWidget,
  submitButton,
  T,
  test,
} from "./fixtures";

const TS_PATH = "/api/v1/simulate/timeseries";

async function resultWithPv(page: Page) {
  await openWidget(page);
  await page.locator("#bc-postcode").fill("2100");
  await page.getByLabel(T.pvConsidering).check();
  await page.locator("#bc-pv").selectOption("Mellem anlæg");
  await submitButton(page).click();
  await expectResult(page);
}

async function openSection(page: Page) {
  const section = page.locator("details.bc-op");
  const response = page.waitForResponse((r) => r.url().endsWith(TS_PATH) && r.status() === 200);
  await section.locator("summary").click();
  await response;
  await expect(section.locator(".bc-op-body")).toBeVisible();
  return section;
}

test("collapsed by default and fetched only on open; strategy switch and zoom to a week", async ({ page }) => {
  const tsRequests: string[] = [];
  page.on("request", (r) => {
    if (r.url().endsWith(TS_PATH)) tsRequests.push(r.url());
  });
  await resultWithPv(page);
  const section = page.locator("details.bc-op");
  await expect(section).toBeVisible();
  await expect(section).not.toHaveAttribute("open", "");
  expect(tsRequests).toHaveLength(0);

  await openSection(page);
  expect(tsRequests).toHaveLength(1);
  await expect(section.locator(".bc-op-heat canvas")).toBeVisible();
  await expect(section.locator(".bc-op-time canvas")).toBeVisible();

  // Strategies: the three the result computed, Prisoptimeret first selected.
  const strategies = section.getByRole("radiogroup", { name: "Styring" }).getByRole("radio");
  await expect(strategies).toHaveText(["Selvforbrug", "Prisoptimeret", "Optimal (beta)"]);
  await expect(strategies.nth(1)).toHaveAttribute("aria-checked", "true");
  const summary = section.locator(".bc-op-summary");
  await expect(summary).toContainText(/^Prisoptimeret styring/);
  await strategies.nth(0).click();
  await expect(strategies.nth(0)).toHaveAttribute("aria-checked", "true");
  await expect(summary).not.toContainText(/^Prisoptimeret styring/);
  await expect(summary).toContainText(/fulde cyklusser/);
  await expect(section.getByRole("button", { name: /Hent data som CSV \(Selvforbrug\)/ })).toBeVisible();
  expect(tsRequests).toHaveLength(1); // switching is client-side

  // Zoom: year -> week via the zoom buttons, then pan one week on.
  const zoom = section.getByRole("radiogroup", { name: "Zoom" });
  const title = section.locator(".bc-op-view-title");
  await expect(title).toHaveText("Hele året");
  await zoom.getByRole("radio", { name: "Uge" }).click();
  await expect(zoom.getByRole("radio", { name: "Uge" })).toHaveAttribute("aria-checked", "true");
  const week = (await title.textContent()) ?? "";
  expect(week).toMatch(/^\d+\. \S+ – \d+\. \S+$/);
  await section.getByRole("button", { name: "Næste periode" }).click();
  await expect(title).not.toHaveText(week);
  // The readout lists the week's totals in Danish format.
  await expect(section.locator(".bc-op-readout-box")).toContainText(/\d kWh Solceller/);

  // Keyboard: Enter zooms in to a day, Escape back out to the week.
  const chart = section.locator(".bc-op-time .bc-op-canvas-wrap");
  await chart.focus();
  await page.keyboard.press("ArrowRight");
  await expect(section.locator(".bc-op-readout-box strong")).toContainText(/kl\. \d\d\.\d\d–\d\d\.\d\d/);
  await page.keyboard.press("Enter");
  await expect(zoom.getByRole("radio", { name: "Døgn" })).toHaveAttribute("aria-checked", "true");
  await page.keyboard.press("Escape");
  await expect(zoom.getByRole("radio", { name: "Uge" })).toHaveAttribute("aria-checked", "true");

  // Heatmap metric switch (segmented on desktop, select on phones).
  const select = section.locator("#bc-op-metric");
  if (await select.isVisible()) await select.selectOption("battery");
  else await section.getByRole("radio", { name: "Op-/afladning" }).click();
  await expect(section.locator(".bc-op-legend-scale")).toContainText("Opladning");

  await expectNoBrokenNumbers(page);
  await expectNoA11yViolations(page, "operation view", "details.bc-op");
});

test("CSV export: Danish format, one row per quarter hour", async ({ page }) => {
  await resultWithPv(page);
  const section = await openSection(page);
  const [download] = await Promise.all([
    page.waitForEvent("download"),
    section.getByRole("button", { name: /Hent data som CSV/ }).click(),
  ]);
  expect(download.suggestedFilename()).toBe("batteridrift-2026-prisoptimeret.csv");
  const text = readFileSync((await download.path()) as string, "utf8");
  expect(text.charCodeAt(0)).toBe(0xfeff);
  const lines = text.slice(1).trimEnd().split("\r\n");
  expect(lines[0].split(";")).toContain("Ladetilstand (%)");
  expect(lines.length - 1).toBeGreaterThan(35000); // a full year of 15-min steps
  expect(lines[1]).toMatch(/^\d{4}-01-01 00:00;\+01:00;(-?\d+,\d+;){10}-?\d+,\d+$/);
  expect(text).not.toMatch(/NaN|undefined/);
});

test("390 px: no page overflow in year and week views", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await resultWithPv(page);
  const section = await openSection(page);
  await expectNoHorizontalScroll(page, "operation view (year)");
  await section.getByRole("radiogroup", { name: "Zoom" }).getByRole("radio", { name: "Uge" }).click();
  await expectNoHorizontalScroll(page, "operation view (week)");
  const box = await section.locator(".bc-op-time canvas").boundingBox();
  expect(box && box.x + box.width).toBeLessThanOrEqual(390);
  await section.getByText("Tabel pr. måned").click();
  await expectNoHorizontalScroll(page, "operation view (monthly table)");
});
