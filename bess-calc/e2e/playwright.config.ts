// End-to-end suite for the bess-calc widget + API (Playwright test).
//
//   cd bess-calc/e2e && npm ci && npx playwright test --trace off
//
// Starts its own API (e2e/serve.py -> uvicorn) on E2E_PORT (default 8880)
// with the plain test tenant from ./tenants copied into a throwaway
// directory and a throwaway leads database. The widget under test is the
// committed widget/dist/widget.js served by the API. Each spec runs at
// desktop and mobile width (Danish UI).
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { defineConfig, devices } from "@playwright/test";

const PORT = Number(process.env.E2E_PORT ?? 8880);
const API_URL = `http://127.0.0.1:${PORT}`;
const ROOT = path.resolve(__dirname, "..");
const PYTHON = process.env.PYTHON ?? "python";

// Fresh state per run so lead assertions never see stale rows. The config is
// evaluated in every worker too; only the runner's copy (which starts the
// server) is used, workers inherit E2E_STATE_DIR from it.
const stateDir = process.env.E2E_STATE_DIR ?? mkdtempSync(path.join(tmpdir(), "bess-e2e-"));
process.env.E2E_STATE_DIR = stateDir;
process.env.E2E_API_URL = API_URL;

const desktop = { ...devices["Desktop Chrome"], viewport: { width: 1280, height: 900 } };
const mobile = { ...devices["Pixel 5"] }; // 393 px wide, touch, chromium

export default defineConfig({
  testDir: "./tests",
  timeout: 90_000,
  expect: { timeout: 30_000 },
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  workers: process.env.E2E_WORKERS ? Number(process.env.E2E_WORKERS) : process.env.CI ? 2 : 4,
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  use: {
    trace: "off",
    screenshot: "only-on-failure",
    locale: "da-DK",
  },
  projects: [
    { name: "desktop-da", use: desktop },
    { name: "mobile-da", use: mobile },
  ],
  webServer: {
    command: `${PYTHON} e2e/serve.py --port ${PORT} --state-dir ${JSON.stringify(stateDir)}`,
    cwd: ROOT,
    url: `${API_URL}/health`,
    timeout: 120_000,
    reuseExistingServer: false,
    stdout: "ignore",
    stderr: "pipe",
  },
});
