// Validation and error paths: input form, lead form, failing API calls.
import {
  API_URL,
  T,
  TENANT,
  calculate,
  expect,
  openWidget,
  submitButton,
  test,
} from "./fixtures";

test("postcode validation gates the calculation", async ({ page }) => {
  await openWidget(page);
  const postcode = page.locator("#bc-postcode");
  const unknown = page.getByText(T.unknownPostcode);

  await expect(submitButton(page)).toBeDisabled();

  // Letters are dropped and at most four digits are kept.
  await postcode.fill("8a0");
  await expect(postcode).toHaveValue("80");
  await expect(submitButton(page)).toBeDisabled();
  await expect(unknown).toHaveCount(0); // incomplete is not yet an error

  // A four-digit postcode outside the mapped ranges is an error.
  await postcode.fill("0999");
  await expect(unknown).toBeVisible();
  await expect(submitButton(page)).toBeDisabled();

  await postcode.fill("4000");
  await expect(unknown).toHaveCount(0);
  await expect(page.getByText("Netområde: Cerius")).toBeVisible();
  await expect(submitButton(page)).toBeEnabled();
});

test("consumption and price overrides must be positive", async ({ page }) => {
  await openWidget(page);
  await page.locator("#bc-postcode").fill("8000");
  await expect(submitButton(page)).toBeEnabled();

  await page.getByRole("button", { name: T.ownKwh }).click();
  const kwh = page.locator("#bc-kwh");
  for (const bad of ["0", "100000"]) {
    await kwh.fill(bad);
    await expect(submitButton(page), `annual kWh ${bad}`).toBeDisabled();
  }
  await kwh.fill("7000");
  await expect(submitButton(page)).toBeEnabled();

  await page.locator("#bc-battery").selectOption("Standard 10 kWh");
  await page.locator("#bc-battery-price").fill("0");
  await expect(submitButton(page)).toBeDisabled();
  await page.locator("#bc-battery-price").fill("45000");
  await expect(submitButton(page)).toBeEnabled();

  await page.getByLabel(T.pvConsidering).check();
  await page.locator("#bc-pv").selectOption("Lille anlæg");
  await page.locator("#bc-pv-price").fill("0");
  await expect(submitButton(page)).toBeDisabled();
  await page.locator("#bc-pv-price").fill("39000");
  await expect(submitButton(page)).toBeEnabled();
});

test("lead form needs at least one contact detail", async ({ page }) => {
  await openWidget(page);
  await calculate(page);
  const form = page.locator("form.bc-lead-form");
  const send = form.getByRole("button", { name: T.leadSubmit });
  await expect(send).toBeDisabled();
  await page.locator("#bc-lead-name").fill("   ");
  await expect(send).toBeDisabled();
  await page.locator("#bc-lead-phone").fill("12345678");
  await expect(send).toBeEnabled();
});

test("failed lead submission shows an error and keeps the form", async ({ page }) => {
  await openWidget(page);
  await calculate(page);
  await page.route(`${API_URL}/api/v1/tenants/${TENANT}/leads`, (route) =>
    route.fulfill({ status: 500, body: "boom" }),
  );
  await page.locator("#bc-lead-email").fill("fejl@example.com");
  await page.getByRole("button", { name: T.leadSubmit }).click();
  await expect(page.locator("form.bc-lead-form .bc-error")).toHaveText(
    "Kunne ikke sende oplysningerne (500)",
  );
  await expect(page.locator("#bc-lead-email")).toHaveValue("fejl@example.com");
  await expect(page.getByRole("button", { name: T.leadSubmit })).toBeEnabled();
});

test("failed calculation shows an error and 'Prøv igen' returns to the form", async ({ page }) => {
  await openWidget(page);
  await page.route(`${API_URL}/api/v1/simulate`, (route) =>
    route.fulfill({ status: 503, body: "{}" }),
  );
  await page.locator("#bc-postcode").fill("8000");
  await submitButton(page).click();
  await expect(page.locator(".bc-error:visible")).toHaveText("Beregningen fejlede (503)");
  await page.getByRole("button", { name: T.retry }).click();
  await expect(page.locator("#bc-postcode")).toHaveValue("8000");
});

test("API rejects bad lead and simulate requests", async ({ request }) => {
  const minimal = {
    battery: {
      name: "E2E 5 kWh",
      capacity_kwh: 5,
      power_kw: 3,
      roundtrip_efficiency: 0.93,
      depth_of_discharge: 0.9,
      price_dkk_installed: 32000,
    },
    consumption: { annual_kwh: 4500, profile: "base" },
    site: { price_area: "DK1", dso: "n1" },
    scenario: { tax_scenario: "low_2026_27" },
  };
  const sim = await request.post(`${API_URL}/api/v1/simulate`, {
    data: { tenant_id: TENANT, request: minimal },
  });
  expect(sim.ok()).toBeTruthy();
  const result = await sim.json();

  const noContact = await request.post(`${API_URL}/api/v1/tenants/${TENANT}/leads`, {
    data: { contact: {}, request: minimal, result },
  });
  expect(noContact.status()).toBe(422);

  const unknownTenant = await request.post(`${API_URL}/api/v1/simulate`, {
    data: { tenant_id: "no-such-tenant", request: minimal },
  });
  expect(unknownTenant.status()).toBe(404);

  const badKwh = await request.post(`${API_URL}/api/v1/simulate`, {
    data: { tenant_id: TENANT, request: { ...minimal, consumption: { annual_kwh: -1, profile: "base" } } },
  });
  expect(badKwh.status()).toBe(422);
});
