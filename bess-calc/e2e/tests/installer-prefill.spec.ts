// Installer "Avanceret" tab is prefilled from "Overblik": a Zealand postcode
// must give DK2 / Radius in Avanceret, and Beregn without any edits must give
// the same headline as Overblik (existing solar included).
import {
  INSTALLER_BRAND,
  INSTALLER_KEY,
  INSTALLER_TENANT,
  T,
  expect,
  expectNoA11yViolations,
  expectNoHorizontalScroll,
  expectResult,
  headline,
  openWidget,
  submitButton,
  test,
} from "./fixtures";
import type { Locator, Page } from "@playwright/test";

const PANEL = "#bc-panel-advanced";

/** Overblik: Zealand postcode, existing 6 kWp solar, a fixed battery model. */
async function fillOverview(page: Page, postcode: string): Promise<void> {
  await page.locator("#bc-postcode").fill(postcode);
  await page.getByRole("radio", { name: T.pvExisting }).check();
  await page.locator("#bc-kwp").fill("6");
  await page.locator("#bc-battery").selectOption({ value: "Standard 10 kWh" });
}

async function headlineText(loc: Locator): Promise<string> {
  const norm = (t: string) => t.replace(/\s+/g, " ").trim();
  let text = norm(await loc.innerText());
  for (const range of await loc.locator(".bc-stat-range").allInnerTexts()) {
    text = text.replace(norm(range), "");
  }
  return norm(text);
}

async function unlock(page: Page): Promise<void> {
  await page.getByRole("button", { name: T.installerLink, exact: true }).click();
  await page.getByLabel(T.installerKey).fill(INSTALLER_KEY);
  await page.getByRole("button", { name: T.unlock }).click();
  await expect(page.locator(PANEL)).toBeVisible();
}

test("Avanceret is prefilled from Overblik and gives the same headline", async ({ page }, info) => {
  await openWidget(page, INSTALLER_TENANT, INSTALLER_BRAND);
  await fillOverview(page, "2100");
  await submitButton(page).click();
  await expectResult(page);
  // The price-scenario range ("lav–høj", overview only; filled in by a follow-up
  // request that may or may not have answered yet) is not part of the comparison.
  const overview = await headlineText(headline(page));

  await unlock(page);
  const panel = page.locator(PANEL);
  await expect(panel.getByTestId("adv-sync")).toContainText("Udfyldt fra Overblik");
  await expect(panel.getByLabel("Postnummer", { exact: true })).toHaveValue("2100");
  await expect(panel.getByLabel("Elområde", { exact: true })).toHaveValue("DK2");
  await expect(panel.getByLabel("Netselskab", { exact: true })).toHaveValue("radius");
  await expect(panel.getByLabel("Udgangspunkt (batterimodel fra kataloget)")).toHaveValue("Standard 10 kWh");
  await expect(panel.getByLabel("Har kunden solceller?")).toHaveValue("existing");
  await expect(panel.getByLabel("Anlægsstørrelse")).toHaveValue("6");
  await expect(panel.getByText("Netområde: Radius")).toBeVisible();
  await expectNoHorizontalScroll(page, "prefilled advanced form");
  await page.screenshot({ path: info.outputPath(`prefill-${info.project.name}.png`) });
  await panel.locator("summary", { hasText: "Solceller" }).click();
  await panel.locator("details", { hasText: "Net og afgifter" }).scrollIntoViewIfNeeded();
  await page.screenshot({ path: info.outputPath(`prefill-sections-${info.project.name}.png`) });

  const simulate = page.waitForResponse(
    (r) => r.url().endsWith("/api/v1/simulate") && r.request().method() === "POST",
  );
  await panel.getByRole("button", { name: T.advCalculate, exact: true }).click();
  const body = await (await simulate).json();
  expect(body.effective_input.site).toMatchObject({ price_area: "DK2", dso: "radius" });
  expect(body.effective_input.pv.ownership).toBe("existing");
  expect(body.advanced_used).toEqual([]); // no overrides: same as the normal calculation

  await expect(panel.getByRole("heading", { name: T.advParamsTitle })).toBeVisible({ timeout: 60_000 });
  const advanced = await headlineText(panel.locator(".bc-result > .bc-headline").first());
  expect(advanced).toBe(overview);
  await expectNoA11yViolations(page, "advanced result after prefill");
});

test("edits in Avanceret are kept when Overblik changes; re-sync is explicit", async ({ page }) => {
  await openWidget(page, INSTALLER_TENANT, INSTALLER_BRAND);
  await fillOverview(page, "2100");
  await submitButton(page).click();
  await expectResult(page);
  await unlock(page);
  const panel = page.locator(PANEL);
  const postcode = panel.getByLabel("Postnummer", { exact: true });

  // Edit in Avanceret: a Jutland postcode switches price area and DSO.
  await postcode.fill("8000");
  await expect(panel.getByLabel("Elområde", { exact: true })).toHaveValue("DK1");
  await expect(panel.getByLabel("Netselskab", { exact: true })).toHaveValue("n1");
  await postcode.fill("9999999"); // digits only, max four
  await expect(postcode).toHaveValue("9999");
  await postcode.fill("0123");
  await expect(panel.getByText("Ukendt postnummer.")).toBeVisible();
  await expect(panel.getByRole("button", { name: T.advCalculate, exact: true })).toBeDisabled();
  await postcode.fill("8000");

  // Change Overblik meanwhile, then come back: the edit survives and is flagged.
  await page.getByRole("tab", { name: T.tabOverview }).click();
  await page.getByRole("button", { name: T.back }).click();
  await page.locator("#bc-postcode").fill("4000");
  await page.getByRole("tab", { name: T.tabAdvanced }).click();
  await expect(postcode).toHaveValue("8000");
  await expect(panel.getByText("Overblik er ændret, siden formularen blev udfyldt")).toBeVisible();

  // Re-sync asks before overwriting edits; "Behold" cancels.
  await panel.getByRole("button", { name: "Opdatér fra Overblik" }).click();
  await expect(panel.getByText("Dine ændringer i Avanceret overskrives.")).toBeVisible();
  await panel.getByRole("button", { name: "Behold mine ændringer" }).click();
  await expect(postcode).toHaveValue("8000");

  await panel.getByRole("button", { name: "Opdatér fra Overblik" }).click();
  await panel.getByRole("button", { name: "Overskriv", exact: true }).click();
  await expect(postcode).toHaveValue("4000");
  await expect(panel.getByLabel("Elområde", { exact: true })).toHaveValue("DK2");
  await expect(panel.getByLabel("Netselskab", { exact: true })).toHaveValue("cerius");
});

test("an untouched Avanceret form follows Overblik when reopened", async ({ page }) => {
  await openWidget(page, INSTALLER_TENANT, INSTALLER_BRAND);
  await fillOverview(page, "2100");
  await submitButton(page).click();
  await expectResult(page);
  await unlock(page);
  const panel = page.locator(PANEL);
  await expect(panel.getByLabel("Postnummer", { exact: true })).toHaveValue("2100");

  await page.getByRole("tab", { name: T.tabOverview }).click();
  await page.getByRole("button", { name: T.back }).click();
  await page.locator("#bc-postcode").fill("8000");
  await page.getByRole("tab", { name: T.tabAdvanced }).click();
  await expect(panel.getByLabel("Postnummer", { exact: true })).toHaveValue("8000");
  await expect(panel.getByLabel("Elområde", { exact: true })).toHaveValue("DK1");
});
