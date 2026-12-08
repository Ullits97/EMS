// Result page: every savings figure says whether it is the lifetime average
// or year 1, the tax explanation is shown, and nothing is clipped on a phone.
import type { Page } from "@playwright/test";
import { expect, expectResult, openWidget, submitButton, T, test } from "./fixtures";

async function resultWithPv(page: Page) {
  await openWidget(page);
  await page.locator("#bc-postcode").fill("2100");
  await page.getByLabel(T.pvConsidering).check();
  await page.locator("#bc-pv").selectOption("Mellem anlæg");
  await submitButton(page).click();
  await expectResult(page);
}

test("savings labels say 'gns.' or '2026 (år 1)'; tax note explains the difference", async ({ page }) => {
  await resultWithPv(page);
  const labels = await page
    .locator(
      ".bc-stat-label, .bc-table th, .bc-table td[data-label], .bc-table td.bc-cell-title, .bc-worked-row > span:first-child, .bc-section-title",
    )
    .evaluateAll((els) =>
      els.flatMap((el) => [el.textContent ?? "", el.getAttribute("data-label") ?? ""]).filter(Boolean),
    );
  const savings = labels.filter((t) => /besparelse/i.test(t));
  expect(savings.length).toBeGreaterThan(5);
  for (const t of savings) expect(t, `unlabelled savings text: ${t}`).toMatch(/år 1|2026|gns\./i);

  const stat = page.locator(".bc-result > .bc-headline .bc-stat").first();
  await expect(stat.locator(".bc-stat-label")).toContainText(/Gns\. besparelse pr\. år \(2026–2040\)/);
  await expect(stat.locator(".bc-stat-sub")).toContainText(/2026 \(år 1\): .*kr\./);
  await expect(page.locator(".bc-note").first()).toContainText(
    /Elafgiften er midlertidigt nedsat i 2026–27 \(0,8 øre\/kWh\)\. Fra 2028 stiger den til ca\. 72,7 øre\/kWh/,
  );
});

test("390 px: comparison tables are not clipped and the chart tooltip stays off the bars", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 800 });
  await resultWithPv(page);
  const tables = await page.locator(".bc-table-wrap").evaluateAll((wraps) =>
    wraps.map((w) => {
      const table = w.querySelector("table") as HTMLElement;
      const stacked = getComputedStyle(table).display === "block";
      const clippedCells = Array.from(w.querySelectorAll<HTMLElement>("th, td"))
        .filter((c) => c.getBoundingClientRect().width > 0 && c.scrollWidth > c.clientWidth + 1)
        .map((c) => c.textContent);
      return { stacked, fits: w.scrollWidth <= w.clientWidth, clippedCells };
    }),
  );
  expect(tables.length).toBeGreaterThan(2);
  for (const t of tables) {
    expect(t.stacked || t.fits).toBe(true);
    expect(t.clippedCells).toEqual([]);
  }
  // Wrapper stays keyboard-focusable.
  await expect(page.locator(".bc-table-wrap").first()).toHaveAttribute("tabindex", "0");

  // No floating tooltip over the bars on phones; values are listed below.
  await page.locator(".bc-chart .recharts-bar-rectangle").first().hover();
  await expect(page.locator(".recharts-tooltip-wrapper")).toHaveCount(0);
  await expect(page.locator(".bc-chart-values")).toContainText("Egetforbrug");
  // Bar segments are painted (visible colours).
  const fills = await page
    .locator(".bc-chart .recharts-bar-rectangle path")
    .evaluateAll((els) => els.map((e) => getComputedStyle(e).fill));
  expect(fills.length).toBeGreaterThanOrEqual(3);
  for (const f of fills) expect(f).not.toMatch(/none|rgba\(0, 0, 0, 0\)/);
  expect(new Set(fills).size).toBeGreaterThanOrEqual(3);
});
