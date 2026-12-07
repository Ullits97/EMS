// End-to-end suite for the bess-calc widget + API (Playwright test).
//
//   cd bess-calc/e2e && npm ci && npx playwright test
//
// Starts its own API (uvicorn) on E2E_PORT (default 8880) with the two test
// tenants in ./tenants (e2e-plain: every feature off, e2e-full: every feature
// on) and throwaway leads/analytics databases. Each spec runs in four
// projects: desktop and mobile width x Danish and English.
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { defineConfig, devices } from "@playwright/test";
import { INSTALLER_KEY, LEADS_KEY, type Options } from "./tests/fixtures";

const PORT = Number(process.env.E2E_PORT ?? 8880);
const BASE_URL = `http://127.0.0.1:${PORT}`;
const ROOT = path.resolve(__dirname, "..");
const PYTHON = process.env.PYTHON ?? "python";

// Fresh databases per run so lead assertions never see stale rows. The config
// is evaluated in every worker too; only the runner's copy (which starts the
// server) is used, so the extra empty temp dirs are harmless.
const stateDir = process.env.E2E_STATE_DIR ?? mkdtempSync(path.join(tmpdir(), "bess-e2e-"));
process.env.E2E_STATE_DIR = stateDir;

const desktop = { ...devices["Desktop Chrome"], viewport: { width: 1280, height: 900 } };
const mobile = { ...devices["Pixel 5"] }; // 393 px wide, touch, chromium

export default defineConfig<Options>({
  testDir: "./tests",
  timeout: 90_000,
  expect: { timeout: 30_000 },
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  workers: process.env.E2E_WORKERS ? Number(process.env.E2E_WORKERS) : process.env.CI ? 3 : 4,
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  use: {
    baseURL: BASE_URL,
    trace: "off",
    screenshot: "only-on-failure",
  },
  projects: [
    { name: "desktop-da", use: { ...desktop, lang: "da", locale: "da-DK" } },
    { name: "desktop-en", use: { ...desktop, lang: "en", locale: "en-GB" } },
    { name: "mobile-da", use: { ...mobile, lang: "da", locale: "da-DK" } },
    { name: "mobile-en", use: { ...mobile, lang: "en", locale: "en-GB" } },
  ],
  webServer: {
    command: `${PYTHON} -m uvicorn api.main:app --host 127.0.0.1 --port ${PORT} --workers 2`,
    cwd: ROOT,
    url: `${BASE_URL}/health`,
    timeout: 120_000,
    reuseExistingServer: false,
    stdout: "ignore",
    stderr: "pipe",
    env: {
      PYTHONPATH: path.join(ROOT, "engine", "src"),
      BESSCALC_TENANTS_DIR: path.join(__dirname, "tenants"),
      BESSCALC_LEADS_DB: path.join(stateDir, "leads.db"),
      BESSCALC_ANALYTICS_DB: path.join(stateDir, "analytics.db"),
      BESSCALC_DEMO_MODE: "1",
      BESSCALC_E2E_LEADS_KEY: LEADS_KEY,
      BESSCALC_E2E_INSTALLER_KEY: INSTALLER_KEY,
      BESSCALC_INSTALLER_SECRET: "e2e-installer-token-secret-0123456789",
      // Every test talks to one server from one IP: lift the per-IP limits.
      BESSCALC_RATE_SIMULATE: "100000",
      BESSCALC_RATE_LEADS: "100000",
      // Never try to send lead emails.
      SMTP_HOST: "",
    },
  },
});
