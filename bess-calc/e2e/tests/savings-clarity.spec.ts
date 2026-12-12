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
      ".bc-stat-label, .bc-table th, .bc-table td[data-label], .bc-table td.bc-cell-title, .bc-worked-row > span:first-child, .bc-section-title, .bc-strategy-label",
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
        // Stacked tables hide their header row visually (screen readers only).
        .filter((c) => !(stacked && c.closest("thead")))
        .filter((c) => c.getBoundingClientRect().width > 0 && c.scrollWidth > c.clientWidth + 1)
        .map((c) => c.textContent);
      return { stacked, fits: w.scrollWidth <= w.clientWidth, clippedCells };
    }),
  );
  expect(tables.length).toBeGreaterThan(1);
  for (const t of tables) {
    expect(t.stacked || t.fits).toBe(true);
    expect(t.clippedCells).toEqual([]);
  }
  // Wrapper stays keyboard-focusable.
  await expect(page.locator(".bc-table-wrap").first()).toHaveAttribute("tabindex", "0");

  // No horizontal page scroll, and no box (visually hidden table headers and
  // the worked example's interval included) reaches past the viewport.
  await page
    .locator("details:not(.bc-op)")
    .evaluateAll((ds) => ds.forEach((d) => ((d as HTMLDetailsElement).open = true)));
  const overflow = await page.evaluate(() => {
    const vw = document.documentElement.clientWidth;
    const beyond = Array.from(document.querySelectorAll<HTMLElement>(".bc-root *"))
      .filter((el) => {
        const r = el.getBoundingClientRect();
        return r.width > 0 && r.right > vw + 0.5;
      })
      .map((el) => `${el.tagName}.${el.className}: ${(el.textContent ?? "").slice(0, 40)}`);
    return { scroll: document.documentElement.scrollWidth - vw, beyond };
  });
  expect(overflow.scroll).toBeLessThanOrEqual(0);
  expect(overflow.beyond).toEqual([]);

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

test("strategy cards: Selvforbrug, Prisoptimeret and Optimal (beta) with PV; stacked on phones", async ({ page }) => {
  await resultWithPv(page);
  const cards = page.locator(".bc-strategy-card");
  await expect(cards).toHaveCount(3);
  await expect(cards.locator(".bc-strategy-name")).toHaveText([
    "Selvforbrug",
    "PrisoptimeretAnbefalet",
    "Optimal (beta)",
  ]);
  for (const card of await cards.all()) {
    await expect(card.locator(".bc-strategy-text")).not.toBeEmpty();
    await expect(card).toContainText(/Gns\. besparelse pr\. år \(2026–2040\)/);
    await expect(card).toContainText(/Besparelse 2026 \(år 1\)/);
    await expect(card).toContainText(/kr\./);
    await expect(card).not.toContainText("NaN");
  }
  // The computed wear cost steers Prisoptimeret and Optimal, not Selvforbrug.
  await expect(cards.nth(0)).not.toContainText("Slidomkostning i styringen");
  for (const i of [1, 2]) {
    await expect(cards.nth(i)).toContainText(/Slidomkostning i styringen\s*0,\d{1,2} kr\. pr\. afladet kWh/);
  }
  // The chart has one bar per strategy.
  await expect(page.locator(".bc-chart-values > li")).toHaveCount(3);
  const boxes = await cards.evaluateAll((els) => els.map((e) => e.getBoundingClientRect().toJSON()));
  const phone = (page.viewportSize()?.width ?? 1000) <= 560;
  if (phone) {
    for (let i = 1; i < boxes.length; i++) expect(boxes[i].top).toBeGreaterThan(boxes[i - 1].bottom - 1);
    for (const b of boxes) expect(Math.abs(b.left - boxes[0].left)).toBeLessThan(1);
  } else {
    for (const b of boxes) expect(Math.abs(b.top - boxes[0].top)).toBeLessThan(1);
  }
});

test("without PV: two strategy cards and a note on Optimal (beta)", async ({ page }) => {
  await openWidget(page);
  await page.locator("#bc-postcode").fill("2100");
  await submitButton(page).click();
  await expectResult(page);
  await expect(page.locator(".bc-strategy-card")).toHaveCount(2);
  await expect(page.locator(".bc-result")).toContainText(
    "Optimal styring (beta) beregnes kun, når der er solceller",
  );
  await expect(page.locator(".bc-result")).not.toContainText("NaN");
});
