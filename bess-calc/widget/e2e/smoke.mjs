// Playwright smoke test for the embedded widget. Starts nothing itself:
// point it at a running API (which serves /demo and /widget.js).
//
//   BESS_API_URL=http://localhost:8000 node widget/e2e/smoke.mjs
//
// Optional: SCREENSHOT_DIR=<dir> to save screenshots, CHROMIUM_PATH=<binary>.
// Playwright is resolved via normal Node resolution (NODE_PATH works too).
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");

const API = (process.env.BESS_API_URL ?? "http://localhost:8000").replace(/\/$/, "");
const SHOTS = process.env.SCREENSHOT_DIR;
const DEMO_ORIGIN = "http://localhost:8000";

let failures = 0;
function check(cond, msg) {
  console.log(`${cond ? "ok  " : "FAIL"} ${msg}`);
  if (!cond) failures += 1;
}

async function openDemo(browser, width, { simulateStatus, catalogDown } = {}) {
  const ctx = await browser.newContext({ viewport: { width, height: 900 } });
  const page = await ctx.newPage();
  // demo.html hardcodes the default dev origin; send it to the API under test.
  if (API !== DEMO_ORIGIN) {
    await page.route(`${DEMO_ORIGIN}/**`, (r) =>
      r.continue({ url: r.request().url().replace(DEMO_ORIGIN, API) }),
    );
  }
  await page.route(/^https?:\/\/(?!localhost|127\.0\.0\.1)/, (r) => r.abort());
  if (simulateStatus) {
    await page.route("**/api/v1/simulate", (r) =>
      r.fulfill({ status: simulateStatus, body: '{"detail":"x"}' }),
    );
  }
  if (catalogDown) await page.route("**/catalog", (r) => r.abort("connectionrefused"));
  await page.goto(`${API}/demo`);
  return { ctx, page };
}

const noHorizontalOverflow = (page) =>
  page.evaluate(
    () => document.documentElement.scrollWidth <= document.documentElement.clientWidth,
  );

const activeId = (page) =>
  page.evaluate(() => document.activeElement?.id || document.activeElement?.className || "");

async function shot(page, name) {
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/${name}.png`, fullPage: true });
}

async function happyPath(browser, width) {
  const { ctx, page } = await openDemo(browser, width);
  const tag = `${width}px`;
  await page.waitForSelector("#bc-postcode");
  check(await noHorizontalOverflow(page), `${tag}: input step has no horizontal overflow`);
  check(
    (await page.getByLabel("Postnummer", { exact: true }).count()) === 1,
    `${tag}: postcode input's accessible name is exactly "Postnummer"`,
  );

  await page.focus("#bc-tip-postcode");
  await page.keyboard.press("Enter");
  check(await page.isVisible("#bc-tip-postcode-panel"), `${tag}: info tooltip opens by keyboard`);
  await page.keyboard.press("Escape");
  check(
    !(await page.isVisible("#bc-tip-postcode-panel")) &&
      (await activeId(page)) === "bc-tip-postcode",
    `${tag}: Escape closes tooltip and keeps focus on its button`,
  );

  await page.click(".bc-form button[type=submit]");
  check((await activeId(page)) === "bc-postcode", `${tag}: empty submit focuses postcode`);
  check(
    (await page.getAttribute("#bc-postcode", "aria-invalid")) === "true",
    `${tag}: postcode marked aria-invalid`,
  );
  await page.fill("#bc-postcode", "3900");
  check(
    (await page.textContent("#bc-err-postcode"))?.includes("Ukendt postnummer"),
    `${tag}: unknown postcode shows Danish error`,
  );

  await page.fill("#bc-postcode", "8000");
  await page.click(".bc-disclosure");
  await page.fill("#bc-kwh", "0");
  await page.click(".bc-form button[type=submit]");
  check(
    (await activeId(page)) === "bc-kwh",
    `${tag}: submit straight from an invalid field still validates and focuses it`,
  );
  await page.fill("#bc-kwh", "");
  await page.selectOption("#bc-battery", { index: 0 });
  await page.click(".bc-form button[type=submit]");
  await page.waitForSelector(".bc-result-heading", { timeout: 120_000 });
  await page.waitForFunction(() =>
    document.activeElement?.classList.contains("bc-result-heading"),
  );
  check(true, `${tag}: focus moved to result heading`);
  const live = await page.textContent(".bc-root [aria-live]");
  check(/Resultat klar/.test(live ?? ""), `${tag}: result announced in live region`);
  check(await page.isVisible(".bc-disclaimer"), `${tag}: disclaimer visible`);
  check(await page.isVisible("#bc-forudsaetninger li"), `${tag}: assumptions visible`);
  check(await page.isVisible(".bc-table--stack"), `${tag}: battery comparison rendered`);
  check(await noHorizontalOverflow(page), `${tag}: result step has no horizontal overflow`);
  await shot(page, `smoke-${width}-result`);

  if (await page.isVisible(".bc-lead-form")) {
    await page.click(".bc-lead-form button[type=submit]");
    check(
      (await page.textContent(".bc-lead-form"))?.includes("Angiv telefonnummer eller e-mail"),
      `${tag}: empty lead form shows Danish error`,
    );
  }

  await page.click(".bc-back");
  await page.waitForSelector("#bc-postcode");
  check((await page.inputValue("#bc-postcode")) === "8000", `${tag}: back keeps input`);
  await ctx.close();
}

async function errorPaths(browser) {
  {
    const { ctx, page } = await openDemo(browser, 390, { simulateStatus: 500 });
    await page.fill("#bc-postcode", "2100");
    await page.selectOption("#bc-battery", { index: 1 });
    await page.click(".bc-form button[type=submit]");
    await page.waitForSelector(".bc-error-panel");
    check(
      (await page.textContent(".bc-error-panel"))?.includes("fejl 500"),
      "API 500 shows Danish error panel",
    );
    await page.click(".bc-error-panel button");
    check((await page.inputValue("#bc-postcode")) === "2100", "error -> back keeps input");
    await ctx.close();
  }
  {
    const { ctx, page } = await openDemo(browser, 390, { catalogDown: true });
    await page.waitForSelector(".bc-error-panel");
    check(
      (await page.textContent(".bc-error-panel"))?.includes("kunne ikke kontakte"),
      "API down shows Danish error with retry",
    );
    await shot(page, "smoke-api-down");
    await page.unroute("**/catalog");
    await page.click(".bc-error-panel button");
    await page.waitForSelector("#bc-postcode");
    check(true, "retry loads the calculator");
    await ctx.close();
  }
}

const browser = await chromium.launch(
  process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {},
);
try {
  await happyPath(browser, 1280);
  await happyPath(browser, 360);
  await errorPaths(browser);
} finally {
  await browser.close();
}
console.log(failures ? `\n${failures} check(s) failed` : "\nall checks passed");
process.exit(failures ? 1 : 0);
