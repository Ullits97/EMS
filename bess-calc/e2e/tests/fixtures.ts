// Shared helpers for the e2e specs.
//
// Robustness rule: specs never assert computed numbers (PV data, spot prices
// and tariffs change between branches). They assert structure, that amounts
// are well-formed, and that the UI and the API agree with each other.
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

export { expect, test };

export const TENANT = "e2e-plain";
export const BRAND = "Plain Test Energi";
export const LEADS_KEY = "e2e-leads-key-0123456789";
export const BATTERIES = ["Kompakt 5 kWh", "Standard 10 kWh"];

/** The API started by playwright.config.ts (set there, inherited by workers). */
export const API_URL = process.env.E2E_API_URL as string;

/** The fake installer site (served by e2e/serve.py) embeds the widget with
 * the script-tag contract. It is opened via "localhost" while the widget
 * talks to "127.0.0.1", so the embed runs cross-origin (CORS) like on a
 * customer's website. */
const SITE_ORIGIN = API_URL.replace("127.0.0.1", "localhost");
export const HOST_URL = `${SITE_ORIGIN}/e2e-installer-site?tenant=${TENANT}`;

/** Second test tenant: the plain one plus advanced (installer) mode. The key
 * is a throwaway value set by e2e/serve.py. */
export const INSTALLER_TENANT = "e2e-installer";
export const INSTALLER_BRAND = "Installer Test Energi";
export const INSTALLER_KEY = "e2e-installer-key-0123";

/** Danish UI strings the specs look for. Kept here on purpose: a changed
 * label should fail loudly. */
export const T = {
  submit: "Beregn besparelse",
  loading: "Simulerer et helt år kvarter for kvarter…",
  back: "Ret indtastning",
  pvConsidering: "Jeg overvejer solceller",
  pvExisting: "Ja, jeg har solceller",
  ownKwh: "Kender du dit præcise årsforbrug? Angiv det her →",
  unknownPostcode: "Ukendt postnummer.",
  leadTitle: "Vil du kontaktes om et tilbud?",
  leadSubmit: "Send mine oplysninger",
  leadThanks: `Tak! ${BRAND} kontakter dig snart.`,
  retry: "Prøv igen",
  installerLink: "Installatør",
  installerKey: "Installatørnøgle",
  unlock: "Lås op",
  tabOverview: "Overblik",
  tabAdvanced: "Avanceret",
  advCalculate: "Beregn",
  advParamsTitle: "Parametre brugt",
} as const;

/** Opens the fake installer page with the widget embedded and waits for the
 * tenant catalog to load. Requests to anything but the test server are
 * blocked so tests never hang on the network. */
export async function openWidget(page: Page, tenant = TENANT, brand = BRAND): Promise<void> {
  await page.route(/^https?:\/\//, (route) => {
    const url = route.request().url();
    if (url.startsWith(API_URL) || url.startsWith(SITE_ORIGIN)) return route.fallback();
    return route.abort();
  });
  await page.goto(`${SITE_ORIGIN}/e2e-installer-site?tenant=${tenant}`);
  await expect(page.locator(".bc-subtitle")).toContainText(brand);
  await expect(page.locator("#bc-postcode")).toBeVisible();
}

export function submitButton(page: Page) {
  return page.getByRole("button", { name: T.submit });
}

/** The result's headline stats (savings, payback, NPV). The PV package card
 * reuses the .bc-headline class further down, hence the first match. */
export function headline(page: Page) {
  return page.locator(".bc-result > .bc-headline").first();
}

/** Waits for the result step (the simulation can take a while on CI). */
export async function expectResult(page: Page): Promise<void> {
  await expect(headline(page)).toBeVisible({ timeout: 60_000 });
}

/** Fills the postcode and runs the calculation (other inputs as they are). */
export async function calculate(page: Page, postcode = "8000"): Promise<void> {
  await page.locator("#bc-postcode").fill(postcode);
  await expect(submitButton(page)).toBeEnabled();
  await submitButton(page).click();
  await expectResult(page);
}

/** "12.345 kr." / "-3.000 kr." as rendered by the widget (da-DK grouping). */
export const DKK_AMOUNT = /-?\d{1,3}(\.\d{3})* kr\./;

export function dkk(value: number): string {
  return `${Math.round(value).toLocaleString("da-DK")} kr.`;
}

/** Every visible text of the result must be free of broken number output. */
export async function expectNoBrokenNumbers(page: Page): Promise<void> {
  await expect(page.locator(".bc-root")).not.toContainText(/\bNaN\b|\bundefined\b|Infinity|\bnull\b/);
}

/** Fails when the page scrolls sideways (the widget overflows its host). */
export async function expectNoHorizontalScroll(page: Page, where: string): Promise<void> {
  const m = await page.evaluate(() => {
    const doc = document.documentElement;
    const offenders: string[] = [];
    if (doc.scrollWidth > doc.clientWidth) {
      for (const el of Array.from(document.querySelectorAll<HTMLElement>("body *"))) {
        const r = el.getBoundingClientRect();
        if (r.width > 0 && r.right > doc.clientWidth + 1) {
          offenders.push(`${el.tagName.toLowerCase()}.${String(el.className).split(" ")[0]}`);
          if (offenders.length >= 5) break;
        }
      }
    }
    return { scrollWidth: doc.scrollWidth, clientWidth: doc.clientWidth, offenders };
  });
  expect(
    m.scrollWidth,
    `horizontal scroll at ${where}: ${m.scrollWidth}px > ${m.clientWidth}px (${m.offenders.join(", ")})`,
  ).toBeLessThanOrEqual(m.clientWidth);
}

/** axe-core WCAG 2.x A/AA scan of the widget (or of `include`). */
export async function expectNoA11yViolations(
  page: Page,
  where: string,
  include = ".bc-root",
): Promise<void> {
  const results = await new AxeBuilder({ page })
    .include(include)
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
    .analyze();
  const summary = results.violations.map(
    (v) =>
      `${v.id} (${v.impact}): ${v.help}\n    ` +
      v.nodes
        .slice(0, 3)
        .map((n) => n.target.join(" "))
        .join("\n    "),
  );
  expect(summary, `axe violations at ${where}`).toEqual([]);
}
