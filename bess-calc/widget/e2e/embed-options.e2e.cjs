/*
 * End-to-end check for the embed options (Playwright, chromium).
 *
 *   # terminal 1 (from bess-calc/):
 *   uvicorn api.main:app --port 8190
 *   # terminal 2:
 *   API=http://localhost:8190 HOST_PORT=8191 node widget/e2e/embed-options.e2e.cjs
 *
 * Serves three host pages from a *different* origin (HOST_PORT) and checks:
 *   1. iframe embed + iframe-resizer.js auto-sizes, grows after "Beregn",
 *      and ignores spoofed height messages from the wrong source/origin;
 *   2. two [data-bess-calc] widgets on one page both mount and work;
 *   3. the classic <div id="bess-calc"> embed still works.
 * Screenshots go to $SHOTS (default: ./e2e-shots).
 */
const http = require("http");
const fs = require("fs");
const path = require("path");
const { chromium } = require("playwright");

const API = (process.env.API || "http://localhost:8190").replace(/\/$/, "");
const HOST_PORT = Number(process.env.HOST_PORT || 8191);
const HOST = `http://localhost:${HOST_PORT}`;
const SHOTS = process.env.SHOTS || path.resolve("e2e-shots");

const page = (title, body) => `<!doctype html><html lang="da"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>${title}</title>
<style>body{margin:0;font-family:Georgia,serif;background:#e9e3d6}main{max-width:900px;margin:0 auto;padding:24px 16px}
.after{padding:12px;background:#123f31;color:#fff}</style></head><body><main><h1>${title}</h1>${body}
<div class="after" id="after">Indhold under beregneren</div></main></body></html>`;

const PAGES = {
  "/iframe.html": page(
    "Værtsside med iframe",
    `<iframe id="f" src="${API}/embed/demo?bg=transparent" data-bess-calc-iframe title="Batteriberegner" style="width:100%;height:300px;border:0"></iframe>
<script src="${API}/embed/iframe-resizer.js" async></script>`,
  ),
  "/multi.html": page(
    "To beregnere",
    `<section data-bess-calc data-tenant="demo" data-api="${API}"></section>
<div style="height:24px"></div>
<div class="my-calc" data-bess-calc data-tenant="demo" data-api="${API}"></div>
<script src="${API}/widget.js"></script><script src="${API}/widget.js"></script>`,
  ),
  "/classic.html": page(
    "Klassisk indlejring",
    `<div id="bess-calc" data-tenant="demo" data-api="${API}"></div><script src="${API}/widget.js"></script>`,
  ),
};

function assert(cond, msg) {
  if (!cond) throw new Error("ASSERTION FAILED: " + msg);
  console.log("ok   " + msg);
}

async function fillAndSubmit(scope) {
  await scope.locator("input[inputmode], input[type=text], input").first().waitFor();
  await scope.locator('input[id="bc-postcode"]').first().fill("8000");
  await scope.locator("button.bc-button[type=submit]").first().click();
}

(async () => {
  fs.mkdirSync(SHOTS, { recursive: true });
  const server = http.createServer((req, res) => {
    const html = PAGES[req.url.split("?")[0]];
    res.writeHead(html ? 200 : 404, { "Content-Type": "text/html; charset=utf-8" });
    res.end(html || "not found");
  });
  await new Promise((r) => server.listen(HOST_PORT, r));
  const browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: 1000, height: 900 }, deviceScaleFactor: 1 });
  const errors = [];
  let failed = false;
  try {
    // 1. iframe + auto-resize -------------------------------------------------
    const p = await ctx.newPage();
    p.on("pageerror", (e) => errors.push("iframe page: " + e.message));
    await p.goto(HOST + "/iframe.html");
    const frameEl = p.locator("#f");
    await p.waitForFunction(() => document.getElementById("f").style.height !== "300px", null, { timeout: 15000 });
    const h1 = await frameEl.evaluate((el) => parseInt(el.style.height, 10));
    const frame = p.frameLocator("#f");
    await frame.locator(".bc-root").waitFor();
    const inner1 = await p.frames()[1].evaluate(() => Math.ceil(document.body.getBoundingClientRect().height));
    assert(Math.abs(h1 - inner1) <= 2, `iframe sized to content (${h1}px vs body ${inner1}px)`);
    assert(await frameEl.getAttribute("scrolling") === "no", "resizer disabled iframe scrollbars");

    // spoofed messages with the real channel id but wrong source / origin are ignored
    await p.evaluate(() => {
      const id = document.getElementById("f").getAttribute("data-bess-calc-bound");
      window.postMessage({ type: "bess-calc:height", id, height: 50 }, "*"); // wrong source
      const evil = document.createElement("iframe"); // same-origin-as-host child: wrong origin
      evil.srcdoc = "<script>parent.postMessage({type:'bess-calc:height',id:" + JSON.stringify(id) + ",height:60},'*')<\/script>";
      document.body.appendChild(evil);
    });
    await p.waitForTimeout(500);
    assert((await frameEl.evaluate((el) => parseInt(el.style.height, 10))) === h1, "spoofed height messages (wrong source/origin) ignored");

    await p.screenshot({ path: path.join(SHOTS, "1-iframe-input.png"), fullPage: true });
    await fillAndSubmit(frame);
    await frame.locator("text=Forudsætninger").first().waitFor({ timeout: 60000 });
    await p.waitForFunction((prev) => parseInt(document.getElementById("f").style.height, 10) > prev + 100, h1, { timeout: 15000 });
    const h2 = await frameEl.evaluate((el) => parseInt(el.style.height, 10));
    assert(h2 > h1, `iframe grew after calculation (${h1} -> ${h2}px)`);
    const inner2 = await p.frames()[1].evaluate(() => Math.ceil(document.body.getBoundingClientRect().height));
    assert(Math.abs(h2 - inner2) <= 2, `iframe matches result height (${h2} vs ${inner2})`);
    await p.screenshot({ path: path.join(SHOTS, "2-iframe-result.png"), fullPage: true });

    // 2. two widgets on one page ---------------------------------------------
    const m = await ctx.newPage();
    m.on("pageerror", (e) => errors.push("multi page: " + e.message));
    m.on("console", (msg) => { if (msg.type() === "error" && !/Failed to load resource/.test(msg.text())) errors.push("multi console: " + msg.text()); });
    await m.goto(HOST + "/multi.html");
    await m.locator(".bc-root").nth(1).waitFor({ timeout: 15000 });
    assert((await m.locator(".bc-root").count()) === 2, "two widgets mounted (script included twice, no double mount)");
    const second = m.locator(".my-calc");
    await fillAndSubmit(second);
    await second.locator("text=Forudsætninger").first().waitFor({ timeout: 60000 });
    assert((await m.locator("section[data-bess-calc] button.bc-button[type=submit]").count()) === 1,
      "first widget still on input step while second shows result");
    await m.screenshot({ path: path.join(SHOTS, "3-multi.png"), fullPage: true });

    // 3. classic #bess-calc ----------------------------------------------------
    const c = await ctx.newPage();
    c.on("pageerror", (e) => errors.push("classic page: " + e.message));
    await c.goto(HOST + "/classic.html");
    await c.locator("#bess-calc .bc-root").waitFor({ timeout: 15000 });
    await fillAndSubmit(c.locator("#bess-calc"));
    await c.locator("#bess-calc >> text=Forudsætninger").first().waitFor({ timeout: 60000 });
    assert(true, "classic #bess-calc embed works end-to-end");
    await c.screenshot({ path: path.join(SHOTS, "4-classic.png"), fullPage: true });

    // mobile width of the iframe host
    const mob = await browser.newPage({ viewport: { width: 375, height: 800 }, deviceScaleFactor: 1 });
    await mob.goto(HOST + "/iframe.html");
    await mob.waitForFunction(() => document.getElementById("f").style.height !== "300px", null, { timeout: 15000 });
    const overflow = await mob.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
    assert(!overflow, "no horizontal scroll at 375px");
    await mob.screenshot({ path: path.join(SHOTS, "5-iframe-mobile.png"), fullPage: true });

    assert(errors.length === 0, "no page errors" + (errors.length ? ": " + errors.join(" | ") : ""));
  } catch (e) {
    failed = true;
    console.error(e);
  } finally {
    await browser.close();
    server.close();
  }
  process.exit(failed ? 1 : 0);
})();
