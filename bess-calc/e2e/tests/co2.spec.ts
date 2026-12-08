// CO₂ card on the result page (engine co2.py, widget Co2Card): one honest
// sentence for prisoptimeret styring, a context line and the data source;
// it matches the API's numbers and fits a phone.
import {
  API_URL,
  T,
  expect,
  expectNoBrokenNumbers,
  expectResult,
  openWidget,
  submitButton,
  test,
} from "./fixtures";

interface Co2Effect {
  change_kg: number;
}

test("CO₂ card states the year-1 effect from the API's co2 block", async ({ page }) => {
  await openWidget(page);
  await page.locator("#bc-postcode").fill("2100");
  await page.getByLabel(T.pvConsidering).check();
  await page.locator("#bc-pv").selectOption("Mellem anlæg");
  // The last simulate response is the one the result page shows.
  const bodies: { co2?: { strategies: Record<string, Co2Effect> } }[] = [];
  page.on("response", async (r) => {
    if (r.url() === `${API_URL}/api/v1/simulate` && r.request().method() === "POST") {
      bodies.push(await r.json().catch(() => ({})));
    }
  });
  await submitButton(page).click();
  await expectResult(page);

  const card = page.locator(".bc-co2");
  await expect(card).toBeVisible();
  await expect(card.locator(".bc-co2-title")).toHaveText("CO₂ · prisoptimeret styring, 2026 (år 1)");
  await expect(card.locator(".bc-co2-source")).toContainText(/gennemsnitlige CO₂-udledning pr\. time i 2025 \(DK2\)/);

  const shown = bodies.filter((b) => b.co2).at(-1);
  expect(shown).toBeTruthy();
  const change = shown!.co2!.strategies.price_optimized.change_kg;
  const headline = card.locator(".bc-co2-headline");
  if (change <= -1) {
    await expect(headline).toHaveText(
      `Med batteriet falder CO₂ fra din elimport med ca. ${Math.round(-change).toLocaleString("da-DK")} kg om året.`,
    );
    // With PV the card says where most of the cut comes from.
    await expect(card).toContainText("i stedet for at sælge den");
  } else if (change >= 1) {
    await expect(headline).toContainText("Batteriet øger CO₂");
  } else {
    await expect(headline).toContainText("stort set ikke");
  }
  await expect(card).toContainText(/af CO₂ fra din elimport uden batteri|stort set ikke/);
  await expectNoBrokenNumbers(page);
});

test("390 px: the CO₂ card fits without sideways scrolling", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 800 });
  await openWidget(page);
  await page.locator("#bc-postcode").fill("8000");
  await submitButton(page).click();
  await expectResult(page);
  const card = page.locator(".bc-co2");
  await expect(card).toBeVisible();
  const box = await card.evaluate((el) => ({
    fits: el.scrollWidth <= el.clientWidth + 1,
    right: el.getBoundingClientRect().right,
    viewport: document.documentElement.clientWidth,
  }));
  expect(box.fits).toBe(true);
  expect(box.right).toBeLessThanOrEqual(box.viewport);
});
