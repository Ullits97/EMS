// Playwright check for "Send tilbud" (quotes hook): installer sends a quote
// from the Avanceret tab, the customer opens the link (desktop + phone),
// accepts it, and the admin inbox shows the status. Also renders an expired
// quote (mocked status) to check that it cannot be accepted.
//
// Needs a running API whose `demo` tenant has `quotes: true` and advanced
// mode, plus the matching keys:
//
//   BESS_API_URL=http://localhost:8951 INSTALLER_KEY=... LEADS_KEY=... \
//   SCREENSHOT_DIR=/tmp/shots node widget/e2e/quotes.e2e.cjs
const { chromium } = require("playwright");

const API = (process.env.BESS_API_URL || "http://localhost:8000").replace(/\/$/, "");
const INSTALLER_KEY = process.env.INSTALLER_KEY;
const LEADS_KEY = process.env.LEADS_KEY;
const SHOTS = process.env.SCREENSHOT_DIR;
const DEMO_ORIGIN = "http://localhost:8000";
const DESKTOP = { width: 1280, height: 900 };
const PHONE = { width: 390, height: 844 };

let failures = 0;
function check(cond, msg) {
  console.log(`${cond ? "ok  " : "FAIL"} ${msg}`);
  if (!cond) failures += 1;
}
const shot = (page, name) => (SHOTS ? page.screenshot({ path: `${SHOTS}/${name}.png`, fullPage: true }) : null);
const noOverflow = (page) =>
  page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth);

async function context(browser, viewport) {
  const ctx = await browser.newContext({ viewport, deviceScaleFactor: 1 });
  if (API !== DEMO_ORIGIN) {
    await ctx.route(`${DEMO_ORIGIN}/**`, (r) => r.continue({ url: r.request().url().replace(DEMO_ORIGIN, API) }));
  }
  await ctx.route(/^https?:\/\/(?!localhost|127\.0\.0\.1)/, (r) => r.abort());
  return ctx;
}

async function createLead() {
  const resp = await fetch(`${API}/api/v1/tenants/demo/leads`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      contact: { name: "Jens Hansen", email: "jens@example.dk" },
      request: {
        battery: {
          name: "Standard 10 kWh",
          capacity_kwh: 10,
          power_kw: 5,
          roundtrip_efficiency: 0.92,
          depth_of_discharge: 0.9,
          price_dkk_installed: 52000,
        },
        pv: null,
        consumption: { annual_kwh: 4500, profile: "base" },
        site: { price_area: "DK2", dso: "radius" },
        scenario: { tax_scenario: "low_2026_27" },
      },
    }),
  });
  if (!resp.ok) throw new Error(`lead: ${resp.status} ${await resp.text()}`);
  return (await resp.json()).id;
}

async function installerSendsQuote(browser, leadId) {
  const ctx = await context(browser, DESKTOP);
  const page = await ctx.newPage();
  await page.goto(`${API}/demo?installer=1`);
  await page.fill("#bc-installer-key", INSTALLER_KEY);
  await page.click(".bc-adv-prompt-btn");
  await page.getByRole("tab", { name: "Avanceret" }).click();
  await page.click("#bc-adv-quote > summary");
  await page.fill("#bc-quote-batteryCost", "38000");
  await page.fill("#bc-quote-inverterCost", "6000");
  await page.fill("#bc-quote-installHours", "8");
  await page.fill("#bc-quote-discountDkk", "1000");
  await page.click(".bc-adv-form button[type=submit]");
  await page.waitForSelector(".bc-sq-open", { timeout: 60000 });
  check(await page.isEnabled(".bc-sq-open"), "installer: Send tilbud enabled with a quote price");
  await page.click(".bc-sq-open");
  await page.fill("#bc-sq-name", "Jens Hansen");
  await page.fill("#bc-sq-lead", String(leadId));
  await page.fill("#bc-sq-note", "Hej Jens\nVi kan installere i uge 12. Prisen inkluderer tilmelding til nettet.");
  await page.locator(".bc-sq-card").scrollIntoViewIfNeeded();
  await shot(page, "01-installer-send-form");
  const priceLine = await page.textContent(".bc-sq-price");
  await page.click(".bc-sq-card button[type=submit]");
  await page.waitForSelector(".bc-sq-link");
  const link = await page.inputValue(".bc-sq-link");
  check(/\/tilbud\/[A-Za-z0-9_-]{40,}$/.test(link), `installer: link created (${link.replace(/[^/]+$/, "…")})`);
  await page.locator(".bc-sq-card").scrollIntoViewIfNeeded();
  await shot(page, "02-installer-link-created");
  await ctx.close();
  return { link, priceLine };
}

async function customerPage(browser, link, viewport, name) {
  const ctx = await context(browser, viewport);
  const page = await ctx.newPage();
  await page.goto(link);
  await page.waitForSelector("#quote:not([hidden])");
  const text = (await page.textContent("body")).toLowerCase();
  for (const word of ["avance", "kostpris", "dækningsgrad", "margin"]) {
    check(!text.includes(word), `${name}: no "${word}" on the customer page`);
  }
  check(text.includes("accepter tilbud") && text.includes("stil et spørgsmål"), `${name}: both buttons shown`);
  check(text.includes("ikke en underskrevet kontrakt"), `${name}: contract disclaimer shown`);
  check(await noOverflow(page), `${name}: no horizontal overflow`);
  return { ctx, page };
}

async function main() {
  if (!INSTALLER_KEY || !LEADS_KEY) throw new Error("INSTALLER_KEY and LEADS_KEY are required");
  const browser = await chromium.launch();
  try {
    const leadId = await createLead();
    const { link, priceLine } = await installerSendsQuote(browser, leadId);

    // Customer, desktop: opened view.
    const desk = await customerPage(browser, link, DESKTOP, "desktop");
    const total = (await desk.page.textContent("#price-total")).replace(/\D/g, "");
    check(priceLine.replace(/\D/g, "") === total, `desktop: price incl. moms matches the installer's (${total} kr.)`);
    check((await desk.page.textContent("#status")) === "Åbnet", "desktop: status Åbnet");
    await shot(desk.page, "03-customer-desktop");
    // Question form.
    await desk.page.click("#open-question");
    await desk.page.fill("#q-contact", "jens@example.dk");
    await desk.page.fill("#q-message", "Kan I også montere en elbillader?");
    await desk.page.click("#q-submit");
    await desk.page.waitForSelector("#q-sent:not([hidden])");
    check(true, "desktop: question sent");
    await desk.ctx.close();

    // Customer, phone: accept.
    const phone = await customerPage(browser, link, PHONE, "phone");
    await shot(phone.page, "04-customer-phone");
    await phone.page.click("#open-accept");
    await phone.page.click("#accept-submit");
    check((await phone.page.textContent("#accept-error")).includes("navn"), "phone: name required");
    await phone.page.fill("#accept-name", "Jens Hansen");
    await phone.page.click("#accept-submit");
    check((await phone.page.textContent("#accept-error")).includes("kryds"), "phone: checkbox required");
    await phone.page.locator("#accept-form").scrollIntoViewIfNeeded();
    await shot(phone.page, "05-customer-phone-accept-form");
    await phone.page.check("#accept-confirm");
    await phone.page.click("#accept-submit");
    await phone.page.waitForSelector('#status[data-status="accepted"]');
    check(await phone.page.isHidden("#open-accept"), "phone: accept button gone after acceptance");
    check((await phone.page.textContent("#state-msg")).includes("Jens Hansen"), "phone: acceptance confirmation shown");
    check(await noOverflow(phone.page), "phone: no horizontal overflow after accept");
    await shot(phone.page, "06-customer-phone-accepted");
    await phone.ctx.close();

    // Expired quote (status mocked; the API itself is covered by pytest).
    for (const [vp, label] of [
      [DESKTOP, "desktop"],
      [PHONE, "phone"],
    ]) {
      const ctx = await context(browser, vp);
      const page = await ctx.newPage();
      await page.route("**/api/v1/quotes/*", async (route) => {
        const resp = await route.fetch({ url: route.request().url().replace(DEMO_ORIGIN, API) });
        const body = await resp.json();
        Object.assign(body, { status: "expired", status_label: "Udløbet", can_accept: false, acceptance: null });
        await route.fulfill({ response: resp, json: body });
      });
      await page.goto(link);
      await page.waitForSelector("#quote:not([hidden])");
      check(await page.isHidden("#open-accept"), `expired ${label}: no accept button`);
      check((await page.textContent("#state-msg")).includes("kan ikke længere accepteres"), `expired ${label}: message`);
      await shot(page, `07-customer-expired-${label}`);
      await ctx.close();
    }

    // Unknown link.
    {
      const ctx = await context(browser, PHONE);
      const page = await ctx.newPage();
      await page.goto(`${API}/tilbud/${"x".repeat(43)}`);
      await page.waitForSelector("#failed:not([hidden])");
      check((await page.textContent("#failed")).includes("ikke fundet"), "unknown link: friendly error");
      await ctx.close();
    }

    // Admin inbox: Tilbud section with status and lead.
    for (const [vp, label] of [
      [DESKTOP, "desktop"],
      [PHONE, "phone"],
    ]) {
      const ctx = await context(browser, vp);
      const page = await ctx.newPage();
      await page.goto(`${API}/admin?tenant=demo`);
      await page.fill("#key", LEADS_KEY);
      await page.click("#login-form button[type=submit]");
      await page.waitForSelector("#quotes-section:not([hidden])");
      const row = await page.textContent("#quotes-table tbody tr");
      check(row.includes("Accepteret"), `admin ${label}: status Accepteret`);
      check(row.includes(`#${leadId}`) && row.includes("Jens Hansen"), `admin ${label}: linked to lead #${leadId}`);
      check(row.includes("1 spørgsmål"), `admin ${label}: question listed`);
      check(await noOverflow(page), `admin ${label}: no horizontal overflow`);
      await page.locator("#quotes-section").scrollIntoViewIfNeeded();
      await shot(page, `08-admin-${label}`);
      await ctx.close();
    }
  } finally {
    await browser.close();
  }
  console.log(failures ? `${failures} check(s) failed` : "all quote checks passed");
  process.exit(failures ? 1 : 0);
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
