// Feature flags: with every feature off no extra section appears (and with
// every feature on they all do, which keeps the selectors honest). Plus
// axe-core accessibility scans of the main screens.
import {
  FEATURE_SELECTORS,
  calculate,
  expect,
  expectNoA11yViolations,
  openWidget,
  test,
  type Tenant,
} from "./fixtures";

async function presence(page: import("@playwright/test").Page, selectors: Record<string, string>) {
  const out: Record<string, boolean> = {};
  for (const [name, sel] of Object.entries(selectors)) {
    out[name] = (await page.locator(sel).count()) > 0;
  }
  return out;
}

const all = (selectors: Record<string, string>, value: boolean) =>
  Object.fromEntries(Object.keys(selectors).map((k) => [k, value]));

test("features off: plain tenant shows no optional sections", async ({ page, lang, t, request }) => {
  const catalog = await (await request.get("/api/v1/tenants/e2e-plain/catalog")).json();
  expect(Object.keys(catalog).sort()).toEqual(
    [
      "branding",
      "default_language",
      "languages",
      "leads_enabled",
      "products",
      "pv_products",
      "tenant_id",
    ].sort(),
  );
  expect(catalog.languages).toEqual(["da"]); // one language: no toggle
  const installer = await (await request.get("/api/v1/tenants/e2e-plain/installer")).json();
  expect(installer.enabled).toBe(false);

  await openWidget(page, "e2e-plain", lang, { query: "installer=1" });
  await expect(page.locator("#bc-postcode")).toBeVisible();
  await expect(page.locator(".bc-form .bc-fieldset")).toHaveCount(3); // home, PV, battery
  expect(await presence(page, FEATURE_SELECTORS.input)).toEqual(
    all(FEATURE_SELECTORS.input, false),
  );
  await expect(page.locator("#bc-installer-key")).toHaveCount(0);

  await calculate(page, t);
  await expect(page.locator("form.bc-lead-form")).toBeVisible();
  expect(await presence(page, FEATURE_SELECTORS.result)).toEqual(
    all(FEATURE_SELECTORS.result, false),
  );
});

test("features on: full tenant shows every optional section", async ({ page, lang, t }) => {
  await openWidget(page, "e2e-full", lang);
  await page.getByRole("button", { name: t.meterOpen }).click();
  expect(await presence(page, FEATURE_SELECTORS.input)).toEqual(
    all(FEATURE_SELECTORS.input, true),
  );
  await calculate(page, t);
  for (const sel of Object.values(FEATURE_SELECTORS.result)) {
    await expect(page.locator(sel).first()).toBeAttached();
  }
});

test("language toggle switches the full tenant and recalculates", async ({ page, lang, t }) => {
  await openWidget(page, "e2e-full", lang);
  await calculate(page, t);
  const other = lang === "da" ? "en" : "da";
  await page.getByRole("button", { name: other.toUpperCase(), exact: true }).click();
  await expect(page.locator(".bc-root")).toHaveAttribute("lang", other);
  await expect(page.locator(".bc-result-heading")).toHaveText(
    other === "da" ? /Dit resultat med / : /Your result with /,
    { timeout: 60_000 },
  );
});

for (const tenant of ["e2e-plain", "e2e-full"] as Tenant[]) {
  test(`${tenant}: accessibility (axe) of input, result and report`, async ({ page, lang, t }) => {
    await openWidget(page, tenant, lang);
    if (tenant === "e2e-full") await page.getByRole("button", { name: t.meterOpen }).click();
    await expectNoA11yViolations(page, "input");

    await calculate(page, t);
    // Let charts/async sections settle before scanning.
    await page.waitForLoadState("networkidle");
    await page.mouse.move(0, 0); // no stray hover tooltips in the page scan
    await expectNoA11yViolations(page, "result");

    // Chart tooltip text must stay readable (hover the savings chart).
    const bar = page.locator(".bc-chart path.recharts-rectangle").first();
    await bar.scrollIntoViewIfNeeded();
    await bar.hover();
    await expect(page.locator(".bc-chart .recharts-tooltip-item").first()).toBeVisible();
    await expectNoA11yViolations(page, "savings chart tooltip", ".bc-chart");

    await page.getByRole("button", { name: t.saveReport }).click();
    await expect(page.getByRole("dialog")).toBeVisible();
    await expectNoA11yViolations(page, "report", ".bcr-overlay");
  });
}
