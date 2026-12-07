// Main consumer journey: input -> result -> lead submission, for a tenant
// with every feature off and one with every feature on.
import {
  BRAND,
  LEADS_KEY,
  calculate,
  expect,
  expectNoHorizontalScroll,
  openWidget,
  test,
  type Tenant,
} from "./fixtures";

for (const tenant of ["e2e-plain", "e2e-full"] as Tenant[]) {
  test(`${tenant}: input -> result -> lead`, async ({ page, lang, t, request }, info) => {
    await openWidget(page, tenant, lang);
    await expect(page.locator(".bc-subtitle")).toContainText(BRAND[tenant]);
    await expectNoHorizontalScroll(page, "input");

    // Client-side validation blocks an empty postcode.
    await page.getByRole("button", { name: t.submit }).click();
    await expect(page.locator("#bc-postcode")).toHaveAttribute("aria-invalid", "true");
    await expect(page.locator("#bc-postcode")).toBeFocused();

    await calculate(page, t);
    await expect(page.locator(".bc-result-heading")).toBeFocused();
    // Headline numbers are rendered (kr. / DKK amounts, not NaN/undefined).
    const headline = page.locator(".bc-headline").first();
    await expect(headline).toBeVisible();
    await expect(headline).not.toContainText(/NaN|undefined|Infinity/);
    await expectNoHorizontalScroll(page, "result");

    // Lead form: nothing entered -> error, focus on phone.
    const form = page.locator("form.bc-lead-form");
    await expect(form.getByRole("heading", { name: t.leadTitle })).toBeVisible();
    await form.getByRole("button", { name: t.leadSubmit }).click();
    await expect(page.locator("#bc-lead-phone")).toBeFocused();
    await expect(page.locator("#bc-lead-form-err")).toBeVisible();

    const email = `e2e-${info.project.name}-${tenant}-${Date.now()}@example.com`;
    await page.locator("#bc-lead-name").fill("E2E Testperson");
    await page.locator("#bc-lead-email").fill(email);

    if (tenant === "e2e-full") {
      // GDPR: consent is required and unticked by default.
      const consent = page.locator("#bc-lead-consent");
      await expect(consent).not.toBeChecked();
      await form.getByRole("button", { name: t.leadSubmit }).click();
      await expect(page.locator("#bc-lead-consent-err")).toBeVisible();
      await consent.check();
    }

    const posted = page.waitForResponse(
      (r) => r.url().endsWith(`/tenants/${tenant}/leads`) && r.request().method() === "POST",
    );
    await form.getByRole("button", { name: t.leadSubmit }).click();
    expect((await posted).status()).toBe(200);
    await expect(page.locator(".bc-lead-thanks")).toHaveText(t.leadThanks(BRAND[tenant]));
    await expect(page.locator(".bc-lead-thanks")).toBeFocused();

    // The installer can read the lead back through the API.
    const leads = await request.get(`/api/v1/tenants/${tenant}/leads`, {
      headers: { "X-Leads-Key": LEADS_KEY },
    });
    expect(leads.ok()).toBeTruthy();
    const rows = (await leads.json()) as Array<Record<string, unknown>>;
    const mine = rows.filter((r) => JSON.stringify(r).includes(email));
    expect(mine).toHaveLength(1);

    // "Edit inputs" returns to a prefilled form.
    await page.getByRole("button", { name: t.back }).first().click();
    await expect(page.locator("#bc-postcode")).toHaveValue("8000");
    await expect(page.locator("#bc-postcode")).toBeFocused();
  });
}
