// Systemydelser via aggregator (opt-in): off by default, the Overblik toggle
// adds the area's market to the request, the result shows revenue, lost value
// and net gain separately; Avanceret disables markets households cannot use.
import {
  INSTALLER_BRAND,
  INSTALLER_KEY,
  INSTALLER_TENANT,
  T,
  expect,
  expectNoA11yViolations,
  expectNoBrokenNumbers,
  expectNoHorizontalScroll,
  expectResult,
  openWidget,
  submitButton,
  test,
} from "./fixtures";

const TOGGLE = "Systemydelser via aggregator";

test("off by default: no ancillary block in the request or the result", async ({ page }) => {
  await openWidget(page);
  await expect(page.getByLabel(TOGGLE)).not.toBeChecked();
  await page.locator("#bc-postcode").fill("8000");
  const request = page.waitForRequest((r) => r.url().endsWith("/api/v1/simulate"));
  await submitButton(page).click();
  expect((await request).postDataJSON().request.ancillary).toBeUndefined();
  await expectResult(page);
  await expect(page.getByTestId("ancillary-card")).toHaveCount(0);
});

test("Overblik toggle: DK1 -> FCR; card shows revenue, lost value and net gain", async ({ page }) => {
  await openWidget(page);
  await page.locator("#bc-postcode").fill("8000");
  await page.getByLabel(TOGGLE).check();
  await expect(page.locator(".bc-anc-toggle .bc-hint")).toContainText("FCR (frekvensreserve) i DK1");

  // "Anbefal størrelse" sweeps the batteries without it; the final request carries it.
  const response = page.waitForResponse(
    (r) => r.url().endsWith("/api/v1/simulate") && r.request().postDataJSON()?.request?.ancillary != null,
  );
  await submitButton(page).click();
  const resp = await response;
  expect(resp.request().postDataJSON().request.ancillary).toEqual({ market: "fcr_dk1" });
  const body = await resp.json();
  expect(body.ancillary.market).toBe("fcr_dk1");
  await expectResult(page);

  const card = page.getByTestId("ancillary-card");
  await expect(card).toBeVisible();
  const labels = card.locator(".bc-stat-label");
  await expect(labels).toHaveCount(4);
  await expect(labels.nth(0)).toContainText("Indtægt efter aggregatorens andel (gns. 2026–2040)");
  await expect(labels.nth(1)).toContainText("Tabt besparelse");
  await expect(labels.nth(3)).toContainText("Nettogevinst");
  for (const sub of await card.locator(".bc-stat-sub").allTextContents()) {
    expect(sub).toMatch(/^2026 \(år 1\): [+-]?\d{1,3}(\.\d{3})* kr\.\/år$/);
  }
  await expect(card).toContainText("Kræver en aftale med en aggregator");
  await expectNoBrokenNumbers(page);
  await expectNoHorizontalScroll(page, "ancillary result");
  await expectNoA11yViolations(page, "ancillary result", "[data-testid=ancillary-card]");

  // Phone widths: one card per row.
  const columns = await card
    .locator(".bc-anc-grid")
    .evaluate((el) => getComputedStyle(el).gridTemplateColumns.split(" ").length);
  const width = page.viewportSize()?.width ?? 1280;
  expect(columns).toBe(width <= 560 ? 1 : 2);

  await page.getByRole("button", { name: T.back }).click();
  await expect(page.getByLabel(TOGGLE)).toBeChecked();
});

test("Avanceret: aFRR/mFRR are disabled with a reason; FCR-D in DK2 can be calculated", async ({ page }) => {
  await openWidget(page, INSTALLER_TENANT, INSTALLER_BRAND);
  await page.getByRole("button", { name: T.installerLink, exact: true }).click();
  await page.getByLabel(T.installerKey).fill(INSTALLER_KEY);
  await page.getByRole("button", { name: T.unlock }).click();
  await page.getByRole("tab", { name: T.tabAdvanced }).click();
  const panel = page.locator("#bc-panel-advanced");
  await panel.getByLabel("Elområde").selectOption("DK2");

  const section = panel.locator("#bc-adv-ancillary");
  await section.locator("summary").click();
  await section.getByLabel("Medregn systemydelser via en aggregator").check();
  const market = section.getByLabel("Marked (DK2)");
  await expect(market).toHaveValue("fcr_d_up_dk2");
  await expect(market.locator("option[value=afrr_dk2]")).toBeDisabled();
  await expect(market.locator("option[value=mfrr_dk2]")).toBeDisabled();
  await expect(market.locator("option[value=fcr_n_dk2]")).toBeDisabled();
  await expect(section.locator(".bc-anc-unavailable")).toContainText("Ikke for private");
  await market.selectOption("fcr_d_down_dk2");
  await section.getByLabel("Reserverede timer").selectOption("night");

  const response = page.waitForResponse(
    (r) => r.url().endsWith("/api/v1/simulate") && r.request().method() === "POST",
  );
  await panel.getByRole("button", { name: T.advCalculate, exact: true }).click();
  const resp = await response;
  expect(resp.status(), await resp.text()).toBe(200);
  expect(resp.request().postDataJSON().request.ancillary).toMatchObject({
    market: "fcr_d_down_dk2",
    start_hour: 22,
    end_hour: 6,
  });
  await expect(panel.getByTestId("ancillary-card")).toBeVisible({ timeout: 60_000 });
  await expect(panel.getByTestId("ancillary-card")).toContainText("FCR-D ned");
  await expectNoBrokenNumbers(page);
});
