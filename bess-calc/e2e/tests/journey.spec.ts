// Main consumer journeys: input -> result -> lead submission (read back
// through the installer leads API), the PV + chosen-battery path, and
// "Ret indtastning" (edit inputs).
import {
  API_URL,
  BATTERIES,
  DKK_AMOUNT,
  LEADS_KEY,
  T,
  TENANT,
  calculate,
  dkk,
  expect,
  expectNoBrokenNumbers,
  expectNoHorizontalScroll,
  expectResult,
  headline,
  openWidget,
  submitButton,
  test,
} from "./fixtures";

interface LeadRow {
  id: number;
  name: string | null;
  phone: string | null;
  email: string | null;
  annual_kwh: number;
  battery_name: string;
  pv_kwp: number | null;
  annual_savings_dkk_low: number;
  annual_savings_dkk_high: number;
  npv_dkk: number;
}

test("input -> result -> lead, read back through the leads API", async ({ page, request }, info) => {
  await openWidget(page);
  await expectNoHorizontalScroll(page, "input");
  await expect(submitButton(page)).toBeDisabled();

  await page.locator("#bc-postcode").fill("8000");
  await expect(page.getByText("Netområde: N1")).toBeVisible();
  // Hold the request briefly so the loading state is observable: the API
  // caches results, so a repeated identical calculation answers in ms.
  await page.route(`${API_URL}/api/v1/simulate`, async (route) => {
    await new Promise((resolve) => setTimeout(resolve, 500));
    await route.fallback();
  });
  const simulation = page.waitForResponse(
    (r) => r.url() === `${API_URL}/api/v1/simulate` && r.request().method() === "POST",
  );
  await submitButton(page).click();
  await expect(page.getByRole("status")).toContainText(T.loading);
  expect((await simulation).status()).toBe(200);
  await expectResult(page);

  // Three headline stats, each with a well-formed value (never exact
  // numbers: reference data and tariffs change).
  const stats = headline(page).locator(".bc-stat");
  await expect(stats).toHaveCount(3);
  await expect(stats.nth(0).locator(".bc-stat-value")).toHaveText(/\d kr\.\/år$/);
  await expect(stats.nth(1).locator(".bc-stat-value")).toHaveText(/ år/);
  await expect(stats.nth(2).locator(".bc-stat-value")).toHaveText(DKK_AMOUNT);
  // "Anbefal størrelse" ran every catalog battery and compares them.
  const comparison = page.locator(".bc-table-wrap", { hasText: BATTERIES[0] });
  await expect(page.getByRole("heading", { name: /Sammenligning af batteristørrelser/ })).toBeVisible();
  for (const name of BATTERIES) await expect(comparison).toContainText(name);
  await expect(page.locator(".bc-chart .recharts-surface").first()).toBeVisible();
  await expectNoBrokenNumbers(page);
  await expectNoHorizontalScroll(page, "result");

  // Lead form: disabled until something is entered.
  const form = page.locator("form.bc-lead-form");
  await expect(form.getByRole("heading", { name: T.leadTitle })).toBeVisible();
  const send = form.getByRole("button", { name: T.leadSubmit });
  await expect(send).toBeDisabled();

  const email = `e2e-${info.project.name}-${Date.now()}@example.com`;
  await page.locator("#bc-lead-name").fill("E2E Testperson");
  await page.locator("#bc-lead-phone").fill("+45 12 34 56 78");
  await page.locator("#bc-lead-email").fill(email);
  await expect(send).toBeEnabled();

  const posted = page.waitForResponse(
    (r) => r.url().endsWith(`/tenants/${TENANT}/leads`) && r.request().method() === "POST",
  );
  await send.click();
  expect((await posted).status()).toBe(200);
  await expect(page.getByText(T.leadThanks)).toBeVisible();
  await expect(form).toHaveCount(0);

  // The installer reads the lead back; it carries what the customer saw.
  const leadsUrl = `${API_URL}/api/v1/tenants/${TENANT}/leads`;
  expect((await request.get(leadsUrl)).status()).toBe(403);
  const leads = await request.get(leadsUrl, { headers: { "X-Leads-Key": LEADS_KEY } });
  expect(leads.ok()).toBeTruthy();
  const mine = ((await leads.json()) as LeadRow[]).filter((r) => r.email === email);
  expect(mine).toHaveLength(1);
  const lead = mine[0];
  expect(lead.name).toBe("E2E Testperson");
  expect(lead.phone).toBe("+45 12 34 56 78");
  expect(lead.annual_kwh).toBe(4500); // default household preset
  expect(lead.pv_kwp).toBeNull();
  expect(BATTERIES).toContain(lead.battery_name);
  expect(Number.isFinite(lead.npv_dkk)).toBe(true);
  expect(lead.annual_savings_dkk_low).toBeLessThanOrEqual(lead.annual_savings_dkk_high);
  // The headline shows the recommended battery and the same NPV as the lead.
  await expect(stats.nth(2).locator(".bc-stat-label")).toContainText(lead.battery_name);
  await expect(stats.nth(2).locator(".bc-stat-value")).toContainText(dkk(lead.npv_dkk));
});

test("PV catalog product, chosen battery with edited price and own consumption", async ({ page }) => {
  await openWidget(page);
  await page.locator("#bc-postcode").fill("2100");
  await expect(page.getByText("Netområde: Radius")).toBeVisible();

  await page.getByRole("button", { name: T.ownKwh }).click();
  await page.locator("#bc-kwh").fill("6000");

  await page.getByLabel(T.pvConsidering).check();
  await page.locator("#bc-pv").selectOption("Mellem anlæg");
  await expect(page.locator("#bc-pv-price")).toHaveValue("54000");
  await page.locator("#bc-orient").selectOption("SE_SW");

  await page.locator("#bc-battery").selectOption("Standard 10 kWh");
  await expect(page.locator("#bc-battery-price")).toHaveValue("52000");
  await page.locator("#bc-battery-price").fill("49900");
  await expectNoHorizontalScroll(page, "input with PV");

  await submitButton(page).click();
  await expectResult(page);

  // One combination only: no size comparisons, PV sections shown.
  await expect(page.getByRole("heading", { name: /Sammenligning af/ })).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "Giver solceller alene mening?" })).toBeVisible();
  await expect(page.getByRole("heading", { name: /Samlet pakke-økonomi/ })).toBeVisible();
  await expect(headline(page)).toContainText("Standard 10 kWh");

  // The input echo reflects exactly what was entered.
  const details = page.locator("details.bc-details", { hasText: "Dine indtastninger" });
  await details.locator("summary").click();
  await expect(details).toContainText("DK2 · netselskab Radius");
  await expect(details).toContainText("6.000 kWh/år");
  await expect(details).toContainText("6 kWp, orientering sydøst/sydvest · 54.000 kr. installeret");
  await expect(details).toContainText("Standard 10 kWh — 10 kWh · 49.900 kr. installeret");
  await expectNoBrokenNumbers(page);
  await expectNoHorizontalScroll(page, "result with PV");
});

test("existing solar panels: own kWp, no price, battery-only investment", async ({ page }) => {
  await openWidget(page);
  await page.getByLabel(T.pvExisting).check();
  // Owners enter their own system; no catalog choice and no PV price.
  await expect(page.locator("#bc-pv")).toHaveCount(0);
  await expect(page.locator("#bc-pv-price")).toHaveCount(0);
  await page.locator("#bc-kwp").fill("7,5");
  await page.locator("#bc-orient").selectOption("E_W");
  await page.locator("#bc-battery").selectOption("Standard 10 kWh");
  await calculate(page, "2100");

  await expect(page.getByRole("heading", { name: "Giver solceller alene mening?" })).toHaveCount(0);
  await expect(page.getByRole("heading", { name: /Samlet pakke-økonomi/ })).toHaveCount(0);
  await expect(headline(page)).toContainText("Standard 10 kWh");
  const details = page.locator("details.bc-details", { hasText: "Dine indtastninger" });
  await details.locator("summary").click();
  await expect(details).toContainText("7,5 kWp, orientering øst/vest · eksisterende anlæg");
  await expect(page.locator(".bc-root")).toContainText("Solcellerne findes allerede");
  await expectNoBrokenNumbers(page);
  await expectNoHorizontalScroll(page, "result with existing PV");
});

test("'Ret indtastning' returns to the form with the entered values", async ({ page }) => {
  await openWidget(page);
  await page.locator("#bc-household").selectOption({ index: 2 });
  await page.getByRole("button", { name: T.ownKwh }).click();
  await page.locator("#bc-kwh").fill("7500");
  await page.getByLabel(T.pvConsidering).check();
  await page.locator("#bc-pv").selectOption("Lille anlæg");
  await page.locator("#bc-orient").selectOption("E_W");
  await page.locator("#bc-battery").selectOption("Kompakt 5 kWh");
  await page.locator("#bc-battery-price").fill("30000");
  await calculate(page, "5000");
  await expect(headline(page)).toContainText("Kompakt 5 kWh");

  await page.getByRole("button", { name: T.back }).click();
  await expect(page.locator(".bc-result")).toHaveCount(0);
  // Every input is still as entered (main used to reset the whole form).
  await expect(page.locator("#bc-postcode")).toHaveValue("5000");
  await expect(page.locator("#bc-household")).toHaveValue("2");
  await expect(page.locator("#bc-kwh")).toHaveValue("7500");
  await expect(page.getByLabel(T.pvConsidering)).toBeChecked();
  await expect(page.locator("#bc-pv")).toHaveValue("Lille anlæg");
  await expect(page.locator("#bc-orient")).toHaveValue("E_W");
  await expect(page.locator("#bc-battery")).toHaveValue("Kompakt 5 kWh");
  await expect(page.locator("#bc-battery-price")).toHaveValue("30000");
  await expect(submitButton(page)).toBeEnabled();

  // Change one input and recalculate: the result follows the new input.
  await page.locator("#bc-battery").selectOption("Standard 10 kWh");
  await submitButton(page).click();
  await expectResult(page);
  await expect(headline(page)).toContainText("Standard 10 kWh");
});
