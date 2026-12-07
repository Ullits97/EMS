// Installer login to the advanced tab, and the Eloverblik meter-data upload
// (both only on the full tenant).
import path from "node:path";
import {
  INSTALLER_KEY,
  calculate,
  expect,
  expectNoHorizontalScroll,
  openWidget,
  test,
} from "./fixtures";

const METER_CSV = path.resolve(
  __dirname,
  "../../widget/src/__fixtures__/eloverblik_hourly_2024_2025.csv",
);

test("installer: login -> advanced tab -> calculation -> logout", async ({ page, lang, t }) => {
  await openWidget(page, "e2e-full", lang);
  const link = page.getByRole("button", { name: t.installerLink, exact: true });
  await expect(link).toBeVisible();
  await link.click();

  const key = page.getByLabel(t.installerKey);
  await expect(key).toBeFocused();

  // Wrong key: rejected with an error, still locked.
  await key.fill("wrong-key");
  await page.getByRole("button", { name: t.unlock }).click();
  await expect(page.locator("#bc-installer-key-err")).toBeVisible();
  await expect(page.getByRole("tab")).toHaveCount(0);

  await key.fill(INSTALLER_KEY);
  await page.getByRole("button", { name: t.unlock }).click();
  const advTab = page.getByRole("tab", { name: t.tabAdvanced });
  await expect(advTab).toHaveAttribute("aria-selected", "true");
  const panel = page.locator("#bc-panel-advanced");
  await expect(panel).toBeVisible();
  // The consumer form is hidden while the advanced tab is active.
  await expect(page.locator("form.bc-form #bc-postcode")).toBeHidden();
  await expectNoHorizontalScroll(page, "advanced form");

  await panel.getByRole("button", { name: t.advCalculate, exact: true }).click();
  await expect(panel.getByRole("heading", { name: t.advParamsTitle })).toBeVisible({
    timeout: 60_000,
  });
  await expect(panel.locator(".bc-headline").first()).not.toContainText(/NaN|undefined/);
  await expectNoHorizontalScroll(page, "advanced result");

  // Overview tab brings the consumer view back.
  await page.getByRole("tab", { name: t.tabOverview }).click();
  await expect(panel).toBeHidden();
  await expect(page.locator("#bc-postcode")).toBeVisible();
});

test("installer: ?installer=1 opens the key prompt directly", async ({ page, lang, t }) => {
  await openWidget(page, "e2e-full", lang, { query: "installer=1" });
  await expect(page.getByLabel(t.installerKey)).toBeFocused();
});

test("meter data: upload Eloverblik CSV -> summary -> result", async ({ page, lang, t }) => {
  await openWidget(page, "e2e-full", lang);
  await page.getByRole("button", { name: t.meterOpen }).click();
  await page.getByLabel(t.meterFile).setInputFiles(METER_CSV);
  const summary = page.locator(".bc-meter-summary");
  await expect(summary).toBeVisible();
  await expect(summary.locator(".bc-meter-facts")).not.toContainText(/NaN|undefined/);
  await expect(summary.locator("svg[role=img]")).toBeVisible();
  await expectNoHorizontalScroll(page, "meter summary");

  // The uploaded series rides along with the simulation request.
  const sim = page.waitForRequest(
    (r) => r.url().includes("/simulate") && r.method() === "POST" && (r.postData() ?? "").includes("consumption_series"),
  );
  await calculate(page, t);
  await sim;
  await expectNoHorizontalScroll(page, "result with meter data");
});

test("meter data: Excel file is rejected with a message", async ({ page, lang, t }) => {
  await openWidget(page, "e2e-full", lang);
  await page.getByRole("button", { name: t.meterOpen }).click();
  await page.getByLabel(t.meterFile).setInputFiles({
    name: "forbrug.xlsx",
    mimeType: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    buffer: Buffer.from("PK"),
  });
  await expect(page.locator(".bc-meter .bc-error")).toBeVisible();
  await expect(page.locator(".bc-meter-summary")).toHaveCount(0);
});
