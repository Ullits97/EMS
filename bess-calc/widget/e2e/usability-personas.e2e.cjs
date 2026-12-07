/*
 * Persona walkthroughs from docs/usability-review.md as a Playwright check
 * (chromium). Covers the fixes made in that review and guards the basics
 * each persona depends on (no horizontal overflow, result reached, etc.).
 *
 *   # terminal 1 (from bess-calc/): all-features test tenant + installer key
 *   BESSCALC_TENANTS_DIR=widget/e2e/usability-tenants \
 *   BESSCALC_INSTALLER_SECRET=local-secret BESSCALC_ALL_INSTALLER_KEY=installer-key-1234 \
 *   BESSCALC_LEADS_DB=/tmp/leads.db BESSCALC_ANALYTICS_DB=/tmp/analytics.db \
 *   PYTHONPATH=engine/src uvicorn api.main:app --port 8940
 *   # terminal 2:
 *   API=http://localhost:8940 node widget/e2e/usability-personas.e2e.cjs
 *
 * The host page is served on the API origin (Chromium blocks a public origin
 * from loading localhost scripts). Screenshots go to $SHOTS when set.
 */
const path = require("path");
const { chromium } = require("playwright");

const API = (process.env.API || "http://localhost:8940").replace(/\/$/, "");
const SHOTS = process.env.SHOTS;
const TENANT = process.env.TENANT || "allfeat";
const KEY = process.env.INSTALLER_KEY || "installer-key-1234";
const FIX = path.resolve(__dirname, "../src/__fixtures__");

let failures = 0;
function check(cond, msg) {
  console.log(`${cond ? "ok  " : "FAIL"} ${msg}`);
  if (!cond) failures += 1;
}

const hostHtml = `<!doctype html><html lang="da"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Installatør</title>
<style>body{margin:0;background:#f2efe9}main{max-width:900px;margin:0 auto;padding:24px 16px}</style>
</head><body><main><h1>Kan et hjemmebatteri betale sig?</h1>
<div id="bess-calc" data-tenant="${TENANT}" data-api="${API}"></div>
<script src="${API}/widget.js"></script></main></body></html>`;

async function open(browser, { width, height = 900, mobile = false }) {
  const ctx = await browser.newContext({
    viewport: { width, height },
    deviceScaleFactor: 1,
    isMobile: mobile,
    hasTouch: mobile,
  });
  const page = await ctx.newPage();
  await page.route(`${API}/usability-host/**`, (r) =>
    r.fulfill({ contentType: "text/html", body: hostHtml }),
  );
  await page.route(/^https?:\/\/(?!localhost|127\.0\.0\.1)/, (r) => r.abort());
  await page.goto(`${API}/usability-host/`);
  await page.waitForSelector("#bc-postcode", { timeout: 20000 });
  return { ctx, page };
}

const overflow = (page) =>
  page.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth);

async function shot(page, name) {
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/${name}.png`, fullPage: true });
}

// P1: phone, no solar. Result must say plainly that the average is shown and
// not colour a never-paying-back battery as good news.
async function persona1(browser) {
  const { ctx, page } = await open(browser, { width: 375, height: 740, mobile: true });
  check(!(await overflow(page)), "P1 phone: input step has no horizontal overflow");
  await page.fill("#bc-postcode", "5000");
  await page.click(".bc-form button[type=submit]");
  await page.waitForSelector(".bc-result-heading", { timeout: 120000 });
  check(!(await overflow(page)), "P1 phone: result has no horizontal overflow");
  const savingsStat = page.locator(".bc-headline .bc-stat").first();
  check(
    /Gns\. årlig besparelse/.test(await savingsStat.innerText()),
    "P1: headline savings is labelled as an average over the lifetime",
  );
  const payback = page.locator(".bc-headline .bc-stat").nth(1).locator(".bc-stat-value");
  const text = await payback.innerText();
  const cls = (await payback.getAttribute("class")) || "";
  check(
    !/over \d+ år/.test(text) || cls.includes("bc-stat-value--negative"),
    `P1: a payback beyond the lifetime is not shown in the brand colour ("${text}")`,
  );
  await shot(page, "p1-result");
  await ctx.close();
}

// P2: laptop, EV + heat pump. During the sweep the bar must not be full
// while the detailed run is still going.
async function persona2(browser) {
  const { ctx, page } = await open(browser, { width: 1366, height: 768 });
  await page.fill("#bc-postcode", "8000");
  await page.selectOption("#bc-household", { index: 4 });
  check(await page.isVisible("#bc-ev-charging"), "P2: EV charging choice appears for an EV household");
  await page.click(".bc-form button[type=submit]");
  const bar = page.locator(".bc-loading progress");
  if (await bar.count()) {
    const max = Number(await bar.getAttribute("max"));
    const hint = await page.locator(".bc-loading .bc-hint").first().innerText();
    const total = Number((hint.match(/af (\d+)/) || [])[1]);
    check(max === total + 1, `P2: progress max (${max}) leaves room for the detailed run (${hint})`);
  }
  await page.waitForSelector(".bc-result-heading", { timeout: 180000 });
  await page.click(".bc-back");
  check((await page.inputValue("#bc-household")) === "4", "P2: back to input keeps the household type");
  await ctx.close();
}

// P4: solar + Eloverblik upload. Once own data is in, the household type,
// custom kWh and EV charging no longer apply and must look inactive.
async function persona4(browser) {
  const { ctx, page } = await open(browser, { width: 1100 });
  await page.fill("#bc-postcode", "4000");
  await page.check(".bc-form input[type=checkbox] >> nth=0");
  await page.locator(".bc-disclosure", { hasText: /Eloverblik/ }).click();
  check(await page.isEnabled("#bc-household"), "P4: household type is editable before upload");
  await page.setInputFiles(".bc-meter-file", `${FIX}/eloverblik_hourly_2024_2025.csv`);
  await page.waitForSelector(".bc-meter-summary", { timeout: 10000 });
  check(!(await page.isEnabled("#bc-household")), "P4: household type is disabled with own meter data");
  const kwhToggle = page.locator(".bc-disclosure", { hasText: /årsforbrug/i });
  check((await kwhToggle.count()) === 0 || !(await kwhToggle.isEnabled()), "P4: custom kWh is disabled with own meter data");
  await shot(page, "p4-meter");
  await page.locator(".bc-meter-summary .bc-disclosure").click(); // "Fjern fil"
  check(await page.isEnabled("#bc-household"), "P4: removing the file re-enables household type");
  await ctx.close();
}

// P5: installer quote. An invalid quote field must be visible (section open,
// error badge) rather than hidden behind a collapsed section.
async function persona5(browser) {
  const { ctx, page } = await open(browser, { width: 1440 });
  await page.locator(".bc-adv-link").click();
  await page.fill("#bc-installer-key", KEY);
  await page.press("#bc-installer-key", "Enter");
  await page.waitForSelector(".bc-adv-tabs", { timeout: 10000 });
  await page.locator(".bc-adv-tab", { hasText: /Avanceret/ }).click();
  const quote = page.locator("details#bc-adv-quote");
  check((await quote.count()) === 1, "P5: quote section present");
  await quote.locator("summary").click();
  // Installation is in hours; typing a kroner amount is the likely slip.
  const install = page.getByLabel("Installation", { exact: true });
  await install.fill("1500");
  await quote.locator("summary").click(); // installer collapses the section
  check(
    (await quote.locator(".bc-adv-badge--error").count()) === 1,
    "P5: collapsed quote section shows an error badge",
  );
  check(
    await page.locator("#bc-panel-advanced button[type=submit]").isDisabled(),
    "P5: Beregn is blocked while the quote has an error",
  );
  await quote.locator("summary").click();
  await install.fill("8");
  check(
    await page.locator("#bc-panel-advanced button[type=submit]").isEnabled(),
    "P5: Beregn re-enabled once fixed",
  );
  await ctx.close();
}

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH || undefined });
  try {
    await persona1(browser);
    await persona2(browser);
    await persona4(browser);
    await persona5(browser);
  } finally {
    await browser.close();
  }
  console.log(failures ? `${failures} check(s) failed` : "all usability checks passed");
  process.exit(failures ? 1 : 0);
})().catch((e) => {
  console.error(e);
  process.exit(1);
});
