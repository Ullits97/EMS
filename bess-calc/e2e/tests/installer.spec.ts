// Installer ("Avanceret") mode: key login -> Avanceret tab -> calculation.
// Runs on the e2e-installer tenant; the plain tenant must not offer it.
import {
  INSTALLER_BRAND,
  INSTALLER_KEY,
  INSTALLER_TENANT,
  T,
  expect,
  expectNoA11yViolations,
  expectNoBrokenNumbers,
  expectNoHorizontalScroll,
  openWidget,
  test,
} from "./fixtures";

test("plain tenant shows no installer entry", async ({ page }) => {
  await openWidget(page);
  await expect(page.getByRole("button", { name: T.installerLink, exact: true })).toHaveCount(0);
});

test("installer: login -> Avanceret tab -> calculation -> back to overview", async ({ page }) => {
  await openWidget(page, INSTALLER_TENANT, INSTALLER_BRAND);
  const link = page.getByRole("button", { name: T.installerLink, exact: true });
  await expect(link).toBeVisible();
  await link.click();

  const key = page.getByLabel(T.installerKey);
  await expect(key).toBeVisible();

  // Wrong key: rejected with an error, still locked. The API's answer is
  // stubbed here: real failed attempts count towards the server's brute-force
  // limit (5 per client per 10 min, covered by api/tests/test_installer.py),
  // which retries and repeated runs would otherwise exhaust.
  const verifyUrl = `**/api/v1/tenants/${INSTALLER_TENANT}/installer/verify`;
  await page.route(verifyUrl, (route) =>
    route.fulfill({
      status: 403,
      contentType: "application/json",
      body: JSON.stringify({ detail: "Forkert installatørnøgle." }),
    }),
  );
  await key.fill("wrong-key");
  await page.getByRole("button", { name: T.unlock }).click();
  await expect(page.locator("#bc-installer-key-err")).toContainText("Forkert installatørnøgle.");
  await expect(page.getByRole("tab")).toHaveCount(0);
  await page.unroute(verifyUrl);

  await key.fill(INSTALLER_KEY);
  await page.getByRole("button", { name: T.unlock }).click();
  const advTab = page.getByRole("tab", { name: T.tabAdvanced });
  await advTab.click();
  await expect(advTab).toHaveAttribute("aria-selected", "true");
  const panel = page.locator("#bc-panel-advanced");
  await expect(panel).toBeVisible();
  await expectNoHorizontalScroll(page, "advanced form");

  const simulate = page.waitForResponse(
    (r) => r.url().endsWith("/api/v1/simulate") && r.request().method() === "POST",
  );
  await panel.getByRole("button", { name: T.advCalculate, exact: true }).click();
  const response = await simulate;
  expect(response.status()).toBe(200);
  const body = await response.json();
  // The installer request went through the advanced pipeline.
  expect(Array.isArray(body.advanced_used)).toBe(true);
  expect(body.effective_input).toBeTruthy();

  await expect(panel.getByRole("heading", { name: T.advParamsTitle })).toBeVisible({
    timeout: 60_000,
  });
  await expectNoBrokenNumbers(page);
  await expectNoHorizontalScroll(page, "advanced result");
  await expectNoA11yViolations(page, "advanced result");

  // Overview tab brings the consumer view back.
  await page.getByRole("tab", { name: T.tabOverview }).click();
  await expect(panel).toBeHidden();
});

test("installer: 'Optimal styring (beta)' can be chosen as the strategy", async ({ page }) => {
  await openWidget(page, INSTALLER_TENANT, INSTALLER_BRAND);
  await page.getByRole("button", { name: T.installerLink, exact: true }).click();
  await page.getByLabel(T.installerKey).fill(INSTALLER_KEY);
  await page.getByRole("button", { name: T.unlock }).click();
  await page.getByRole("tab", { name: T.tabAdvanced }).click();
  const panel = page.locator("#bc-panel-advanced");
  await panel.locator("details.bc-adv-section > summary", { hasText: "Økonomi" }).click();
  const select = panel.getByLabel("Styring i overblikket");
  await select.selectOption("optimal");

  const simulate = page.waitForResponse(
    (r) => r.url().endsWith("/api/v1/simulate") && r.request().method() === "POST",
  );
  await panel.getByRole("button", { name: T.advCalculate, exact: true }).click();
  const response = await simulate;
  expect(response.status()).toBe(200);
  const body = await response.json();
  expect(body.strategies.optimal.label_da).toBe("Optimal styring (beta)");
  expect(body.optimal_dispatch.computed_because).toBe("requested");
  await expect(panel.locator(".bc-headline").first()).toContainText("Optimal styring (beta)", {
    timeout: 60_000,
  });
  await expectNoBrokenNumbers(page);
});
