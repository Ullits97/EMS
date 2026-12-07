// Report / print view and the share-link round trip.
import {
  calculate,
  expect,
  expectNoHorizontalScroll,
  openWidget,
  test,
  type Tenant,
} from "./fixtures";

for (const tenant of ["e2e-plain", "e2e-full"] as Tenant[]) {
  test(`${tenant}: report dialog and print view`, async ({ page, lang, t }) => {
    await openWidget(page, tenant, lang);
    await calculate(page, t);
    const battery = (await page.locator(".bc-result-heading").innerText()).replace(t.resultHeading, "");

    const opener = page.getByRole("button", { name: t.saveReport });
    await opener.click();
    const dialog = page.getByRole("dialog", { name: t.reportDialog });
    await expect(dialog).toBeVisible();
    await expect(dialog).toBeFocused();
    await expect(dialog).toContainText(battery.trim());
    await expect(dialog).not.toContainText(/NaN|undefined/);
    await expect(dialog.getByRole("button", { name: t.reportPrint })).toBeVisible();
    await expectNoHorizontalScroll(page, "report dialog");

    // Print media: only the report is printed, without its toolbar.
    await page.emulateMedia({ media: "print" });
    await expect(page.locator("#bess-calc")).toBeHidden();
    await expect(page.locator(".bcr-toolbar")).toBeHidden();
    await expect(page.locator(".bcr-overlay")).toBeVisible();
    await page.emulateMedia({ media: "screen" });

    // window.print() is wired to the print button (stubbed: no OS dialog).
    await page.evaluate(() => {
      (window as unknown as { __printed: number }).__printed = 0;
      window.print = () => {
        (window as unknown as { __printed: number }).__printed += 1;
      };
    });
    await dialog.getByRole("button", { name: t.reportPrint }).click();
    expect(await page.evaluate(() => (window as unknown as { __printed: number }).__printed)).toBe(1);

    // Escape closes and focus returns to the opener.
    await page.keyboard.press("Escape");
    await expect(dialog).toBeHidden();
    await expect(opener).toBeFocused();
    await expect(page.locator("body")).not.toHaveClass(/bc-report-open/);
  });

  test(`${tenant}: share link round trip`, async ({ page, context, lang, t }) => {
    await context.grantPermissions(["clipboard-read", "clipboard-write"]);
    await openWidget(page, tenant, lang);

    // Non-default inputs: other postcode, PV on, a specific battery.
    await page.locator("#bc-postcode").fill("2100");
    await page.getByLabel(t.hasPv).check();
    await page.locator("#bc-battery").selectOption({ index: 2 });
    const batteryName = await page.locator("#bc-battery").inputValue();
    await page.locator("#bc-household").selectOption({ index: 2 });
    const household = await page.locator("#bc-household").inputValue();
    await calculate(page, t, { postcode: "2100" });
    await expect(page.locator(".bc-result-heading")).toContainText(batteryName);

    await page.getByRole("button", { name: t.copyLink }).click();
    await expect(page.locator(".bc-share-status")).toContainText(t.copied);
    const url = await page.evaluate(() => navigator.clipboard.readText());
    expect(url).toContain("#bc_v=1");
    expect(url).toContain("bc_pc=2100");
    expect(url).toContain("bc_pv=1");
    // Contact details never go into the link.
    expect(url).not.toMatch(/@|phone|email/i);

    // Opening the link in a fresh page recalculates with the same inputs.
    const other = await context.newPage();
    await other.route(/^https?:\/\/(?!127\.0\.0\.1|localhost)/, (r) => r.abort());
    await other.goto(url);
    await expect(other.locator(".bc-result-heading")).toContainText(batteryName, {
      timeout: 60_000,
    });
    await expect(other.locator(".bc-root")).toHaveAttribute("lang", lang);
    await expectNoHorizontalScroll(other, "shared result");
    await other.getByRole("button", { name: t.back }).first().click();
    await expect(other.locator("#bc-postcode")).toHaveValue("2100");
    await expect(other.getByLabel(t.hasPv)).toBeChecked();
    await expect(other.locator("#bc-battery")).toHaveValue(batteryName);
    await expect(other.locator("#bc-household")).toHaveValue(household);

    // A tampered link is ignored silently: empty form, no error.
    const bad = await context.newPage();
    await bad.goto(url.replace("bc_v=1", "bc_v=99"));
    await expect(bad.locator("#bc-postcode")).toBeVisible();
    await expect(bad.locator("#bc-postcode")).toHaveValue("");
    await expect(bad.locator(".bc-error-panel")).toHaveCount(0);
  });
}
