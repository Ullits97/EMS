// "Din elaftale": optional electricity contract in Overblik and Avanceret.
// Nothing entered sends nothing; a fixed price is stated plainly on the
// result; the contract reaches the engine in `site` (never as an override).
import type { Page, Request } from "@playwright/test";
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

const DISCLOSURE = "Kender du din elaftale? Angiv tillæg, fastpris eller salgspris her →";
const PANEL = "#bc-panel-advanced";

function simulateRequests(page: Page): Request[] {
  const seen: Request[] = [];
  page.on("request", (r) => {
    if (r.url().endsWith("/api/v1/simulate") && r.method() === "POST") seen.push(r);
  });
  return seen;
}

async function overviewWithPv(page: Page): Promise<void> {
  await page.locator("#bc-postcode").fill("2100");
  await page.getByLabel(T.pvConsidering).check();
  await page.locator("#bc-pv").selectOption("Mellem anlæg");
  await page.locator("#bc-battery").selectOption({ value: "Standard 10 kWh" });
}

test("without a stated contract the request carries no contract fields", async ({ page }) => {
  const requests = simulateRequests(page);
  await openWidget(page);
  await overviewWithPv(page);
  await expect(page.getByRole("button", { name: DISCLOSURE })).toBeVisible();
  await submitButton(page).click();
  await expectResult(page);
  expect(requests.length).toBeGreaterThan(0);
  for (const r of requests) {
    expect(Object.keys(r.postDataJSON().request.site).sort()).toEqual(["dso", "price_area"]);
  }
  await expect(page.locator(".bc-contract-note")).toHaveCount(0);
});

test("fixed price: plain explanation, sent in site, echoed in the result", async ({ page }, info) => {
  const requests = simulateRequests(page);
  await openWidget(page);
  await overviewWithPv(page);
  await page.getByRole("button", { name: DISCLOSURE }).click();
  await page.getByRole("radio", { name: "Fastpris" }).check();
  await expect(page.locator(".bc-contract-note")).toContainText("koster strømmen det samme hver time");
  await expect(page.getByText("Angiv fastprisen — eller vælg timepris.")).toBeVisible();
  await expect(submitButton(page)).toBeDisabled();

  await page.getByLabel("Fastpris for selve elen (øre/kWh inkl. moms)").fill("135");
  await page.getByLabel("Abonnement (kr./md.)").fill("29");
  await expect(page.getByText(/Abonnementet påvirker ikke besparelsen/)).toBeVisible();
  await page.getByLabel("Gebyr (øre/kWh)").fill("2");
  await expectNoHorizontalScroll(page, "contract section");
  await page.locator(".bc-contract").screenshot({ path: info.outputPath(`contract-form-${info.project.name}.png`) });
  await expect(submitButton(page)).toBeEnabled();
  await submitButton(page).click();
  await expectResult(page);

  const site = requests[requests.length - 1].postDataJSON().request.site;
  expect(site).toEqual({
    price_area: "DK2",
    dso: "radius",
    contract: "fixed",
    fixed_price_dkk_kwh: 1.08,
    sell_fee_dkk_kwh: 0.02,
    subscription_dkk_month: 29,
  });
  await expect(page.locator(".bc-result .bc-contract-note")).toContainText("Du har fastpris.");
  await expect(page.locator(".bc-result .bc-contract-note")).toContainText("prisarbitrage giver ingen gevinst");
  const assumptions = page.locator("#bc-forudsaetninger");
  await expect(assumptions).toContainText("Elaftale: fastpris 108,0 øre/kWh ekskl. moms (135,0 øre inkl. 25 % moms)");
  await expect(assumptions).toContainText("Abonnement hos elselskabet (29 kr./md.) er ikke medregnet");
  await expect(assumptions).toContainText("Salg afregnes som spot minus 2,0 øre/kWh i gebyr til elhandleren");
  await page.locator("summary", { hasText: "Dine indtastninger" }).click();
  await expect(page.locator(".bc-details dd", { hasText: "Fastpris 135 øre/kWh inkl. moms" })).toBeVisible();
  await expectNoBrokenNumbers(page);
  await expectNoHorizontalScroll(page, "fixed-price result");
  await expectNoA11yViolations(page, "fixed-price result");
});

test("timepris markup is converted to DKK ex VAT; invalid input blocks the calculation", async ({ page }) => {
  const requests = simulateRequests(page);
  await openWidget(page);
  await page.locator("#bc-postcode").fill("8000");
  await page.getByRole("button", { name: DISCLOSURE }).click();
  const markup = page.getByLabel("Tillæg til spotprisen (øre/kWh inkl. moms)");
  await markup.fill("250");
  await expect(page.getByText("Skal være mellem 0 og 100.")).toBeVisible();
  await expect(submitButton(page)).toBeDisabled();
  await markup.fill("12,5");
  // No PV: the sell-side question is not asked.
  await expect(page.getByText("Betaling for solgt strøm")).toHaveCount(0);
  await submitButton(page).click();
  await expectResult(page);
  for (const r of requests) {
    expect(r.postDataJSON().request.site).toEqual({ price_area: "DK1", dso: "n1", supplier_markup_dkk_kwh: 0.1 });
  }
  // The engine's assumption states the markup ex VAT; "Dine indtastninger" shows what was typed.
  await expect(page.locator("#bc-forudsaetninger")).toContainText("Elaftale: spotpris + 10,0 øre/kWh leverandørtillæg.");
  await page.locator("summary", { hasText: "Dine indtastninger" }).click();
  await expect(page.locator(".bc-details dd", { hasText: "Timepris: spotpris + 12,5 øre/kWh inkl. moms" })).toBeVisible();
});

test("Avanceret: Elaftale is prefilled from Overblik and sent in site", async ({ page }) => {
  await openWidget(page, INSTALLER_TENANT, INSTALLER_BRAND);
  await overviewWithPv(page);
  await page.getByRole("button", { name: DISCLOSURE }).click();
  await page.getByLabel("Tillæg til spotprisen (øre/kWh inkl. moms)").fill("8");

  await page.getByRole("button", { name: T.installerLink, exact: true }).click();
  await page.getByLabel(T.installerKey).fill(INSTALLER_KEY);
  await page.getByRole("button", { name: T.unlock }).click();
  const panel = page.locator(PANEL);
  await expect(panel).toBeVisible();
  await panel.locator("summary", { hasText: "Elaftale" }).click();
  await expect(panel.getByLabel("Tillæg til spotprisen")).toHaveValue("8");
  await expect(panel.getByLabel("Fastpris (kun selve elen)")).toBeDisabled();

  await panel.getByLabel("Aftaletype").selectOption("fixed");
  await expect(panel.getByText("Angiv fastprisen — eller vælg timepris.")).toBeVisible();
  await expect(panel.getByRole("button", { name: T.advCalculate, exact: true })).toBeDisabled();
  await panel.getByLabel("Fastpris (kun selve elen)").fill("100");
  await panel.getByLabel("Betaling for solgt strøm").selectOption("fixed");
  await panel.getByLabel("Fast pris for solgt strøm").fill("40");
  await expectNoHorizontalScroll(page, "advanced contract section");

  const simulate = page.waitForResponse(
    (r) => r.url().endsWith("/api/v1/simulate") && r.request().method() === "POST",
  );
  await panel.getByRole("button", { name: T.advCalculate, exact: true }).click();
  const response = await simulate;
  const sent = response.request().postDataJSON().request;
  expect(sent.site).toMatchObject({
    contract: "fixed",
    fixed_price_dkk_kwh: 0.8,
    sell_price_fixed_dkk_kwh: 0.4,
  });
  expect(JSON.stringify(sent.advanced ?? {})).not.toMatch(/markup|contract/);
  const body = await response.json();
  expect(body.effective_input.site).toMatchObject({ contract: "fixed", fixed_price_dkk_kwh: 0.8 });
  await expect(panel.getByRole("heading", { name: T.advParamsTitle })).toBeVisible({ timeout: 60_000 });
  await expect(panel.locator(".bc-contract-note").first()).toContainText("Du har fastpris.");
});
