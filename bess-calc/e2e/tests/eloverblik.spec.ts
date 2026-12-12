// "Brug dit eget forbrug fra Eloverblik": upload of the synthetic sample files
// (data/samples/eloverblik, Eloverblik CSV format), the summary shown before
// calculating, the request sent (series, never the metering point id) and the
// result (echo with a digest only, assumptions about own consumption).
import path from "node:path";
import {
  API_URL,
  T,
  expect,
  expectNoBrokenNumbers,
  expectNoHorizontalScroll,
  expectResult,
  openWidget,
  submitButton,
  test,
} from "./fixtures";

const SAMPLES = path.resolve(__dirname, "..", "..", "data", "samples", "eloverblik");
const OPEN = "Brug dit eget forbrug fra Eloverblik (valgfrit) →";

interface SimBody {
  request: {
    consumption: Record<string, unknown> & { series_kwh?: number[]; export_series_kwh?: number[] };
  };
}

async function upload(page: import("@playwright/test").Page, file: string) {
  await page.getByRole("button", { name: OPEN }).click();
  await expect(page.getByText("Sådan henter du filen")).toBeVisible();
  await page.locator("#bc-elo-file").setInputFiles(path.join(SAMPLES, file));
  await expect(page.getByTestId("bc-elo-summary")).toBeVisible();
}

test("own consumption from an Eloverblik CSV: summary, request and result", async ({ page }) => {
  await openWidget(page);
  await page.locator("#bc-postcode").fill("8000");
  await upload(page, "eloverblik_forbrug_time.csv");

  const summary = page.getByTestId("bc-elo-summary");
  await expect(page.getByTestId("bc-elo-annual")).toHaveText(/^\d{1,3}(\.\d{3})* kWh købt fra nettet$/);
  await expect(summary).toContainText("01.12.2025–30.11.2026");
  await expect(summary).toContainText("27 timer udfyldt (heraf 1 dag uden data)");
  await expect(summary).toContainText("Time");
  await expect(summary.locator("svg[role=img]")).toHaveAttribute("aria-label", /højest kl\. \d+–\d+/);
  await expect(page.getByText("Husstandstype og årsforbrug erstattes")).toBeVisible();
  await expectNoHorizontalScroll(page, "upload summary");

  const sent: SimBody[] = [];
  const responses: import("@playwright/test").Response[] = [];
  page.on("request", (r) => {
    if (r.url() === `${API_URL}/api/v1/simulate`) sent.push(r.postDataJSON() as SimBody);
  });
  page.on("response", (r) => {
    if (r.url() === `${API_URL}/api/v1/simulate`) responses.push(r);
  });
  await submitButton(page).click();
  await expectResult(page);
  expect(responses.length).toBeGreaterThan(0);
  const last = responses[responses.length - 1];
  expect(last.status()).toBe(200);
  const body = await last.json();

  const consumption = sent[0].request.consumption;
  expect(consumption.series_kwh).toHaveLength(8760);
  expect(consumption.export_series_kwh).toBeUndefined();
  // Only values leave the browser: no metering point id anywhere in the request.
  expect(JSON.stringify(sent[0])).not.toContain("571234500000000017");
  // The result echoes a digest instead of the values.
  expect(body.input_echo.consumption.series_kwh).toBeUndefined();
  expect(body.input_echo.consumption.series_info.points).toBe(8760);
  expect(body.assumptions.join(" ")).toContain("dit eget målte forbrug");

  const details = page.locator("details.bc-details", { hasText: "Dine indtastninger" });
  await details.locator("summary").click();
  await expect(details).toContainText("kWh/år (dit eget forbrug fra Eloverblik)");
  await expectNoBrokenNumbers(page);

  // operation chart: sent with the series (the echo has only a digest) and loads.
  const tsSent: SimBody[] = [];
  page.on("request", (r) => {
    if (r.url() === `${API_URL}/api/v1/simulate/timeseries`) tsSent.push(r.postDataJSON() as SimBody);
  });
  const op = page.locator("details.bc-op");
  const tsResponse = page.waitForResponse((r) => r.url() === `${API_URL}/api/v1/simulate/timeseries`);
  await op.locator("summary").click();
  expect((await tsResponse).status()).toBe(200);
  await expect(op.locator(".bc-op-body")).toBeVisible();
  expect(tsSent[0].request.consumption.series_kwh).toHaveLength(8760);
});

test("PV owner: production point recognised, gross load reconstructed", async ({ page }) => {
  await openWidget(page);
  await page.locator("#bc-postcode").fill("2100");
  await upload(page, "eloverblik_solceller_time.csv");

  // Without declared PV the widget warns that the data looks net of own PV.
  await expect(page.getByText(/ser ud til at være målt efter egne solceller/)).toBeVisible();
  await page.getByLabel(T.pvExisting).check();
  await expect(page.getByText(/genskaber dit samlede forbrug/)).toBeVisible();
  await expect(page.getByTestId("bc-elo-summary")).toContainText("Solgt til nettet");

  // Two metering points with a role each; the production point is preselected as export.
  const roles = page.locator(".bc-elo-point select");
  await expect(roles).toHaveCount(2);
  await expect(roles.nth(0)).toHaveValue("consumption");
  await expect(roles.nth(1)).toHaveValue("export");
  await expectNoHorizontalScroll(page, "pv upload");

  const request = page.waitForRequest((r) => r.url() === `${API_URL}/api/v1/simulate`);
  await page.locator("#bc-battery").selectOption({ index: 1 });
  await submitButton(page).click();
  const sent = (await request).postDataJSON() as SimBody;
  expect(sent.request.consumption.export_series_kwh).toHaveLength(8760);
  await expectResult(page);
  await expectNoBrokenNumbers(page);

  // Dropping the production point: net import only, PV surplus not credited.
  await page.getByRole("button", { name: T.back }).click();
  await roles.nth(1).selectOption("ignore");
  await expect(page.getByText(/bliver\s+undervurderet/)).toBeVisible();
  await expect(page.getByLabel("Solcellerne var i drift i hele perioden")).toBeChecked();
});

test("a file that is not Eloverblik data gives a Danish error", async ({ page }) => {
  await openWidget(page);
  await page.getByRole("button", { name: OPEN }).click();
  await page.locator("#bc-elo-file").setInputFiles({
    name: "noget.csv",
    mimeType: "text/csv",
    buffer: Buffer.from("navn;alder\nAnna;7\n", "utf-8"),
  });
  await expect(page.getByRole("alert")).toContainText("ligner ikke en måledata-fil fra Eloverblik");
  // Back to the standard profile.
  await page.getByRole("button", { name: "Brug standardforbrug" }).click();
  await expect(page.getByRole("button", { name: OPEN })).toBeVisible();
});
