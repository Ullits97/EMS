// Shared fixtures and helpers for the e2e specs.
import AxeBuilder from "@axe-core/playwright";
import { expect, test as base, type Page } from "@playwright/test";

export type Lang = "da" | "en";
export type Tenant = "e2e-plain" | "e2e-full";

export interface Options {
  lang: Lang;
}

export const LEADS_KEY = "e2e-leads-key-0123456789";
export const INSTALLER_KEY = "e2e-installer-key";

/** User-visible strings the specs look for, per language. Kept independent
 * of widget/src/i18n.ts on purpose: a missing translation should fail here. */
export const TEXT = {
  da: {
    submit: "Beregn besparelse",
    resultHeading: /Dit resultat med /,
    back: "Ret indtastning",
    leadTitle: "Vil du kontaktes om et tilbud?",
    leadSubmit: "Send mine oplysninger",
    leadThanks: (name: string) => `Tak! ${name} kontakter dig snart.`,
    saveReport: "Gem / print rapport",
    copyLink: "Kopiér link til resultatet",
    copied: /Linket er kopieret/,
    reportDialog: "Rapport til udskrift",
    reportPrint: "Udskriv / gem som PDF",
    reportClose: "Luk",
    installerLink: "Installatør",
    installerKey: "Installatørnøgle",
    unlock: "Lås op",
    tabAdvanced: "Avanceret",
    tabOverview: "Overblik",
    advCalculate: "Beregn",
    advParamsTitle: "Parametre brugt",
    meterOpen: "Brug dit eget forbrug fra Eloverblik (valgfrit) →",
    meterFile: "Vælg CSV-fil fra Eloverblik",
    hasPv: "Jeg har (eller får) solceller",
  },
  en: {
    submit: "Calculate savings",
    resultHeading: /Your result with /,
    back: "Edit inputs",
    leadTitle: "Would you like to be contacted about a quote?",
    leadSubmit: "Send my details",
    leadThanks: (name: string) => `Thank you! ${name} will contact you soon.`,
    saveReport: "Save / print report",
    copyLink: "Copy link to the result",
    copied: /The link has been copied/,
    reportDialog: "Printable report",
    reportPrint: "Print / save as PDF",
    reportClose: "Close",
    installerLink: "Installer",
    installerKey: "Installer key",
    unlock: "Unlock",
    tabAdvanced: "Advanced",
    tabOverview: "Overview",
    advCalculate: "Calculate",
    advParamsTitle: "Parameters used",
    meterOpen: "Use your own consumption from Eloverblik (optional) →",
    meterFile: "Select a CSV file from Eloverblik",
    hasPv: "I have (or will get) solar panels",
  },
} as const;

export const BRAND: Record<Tenant, string> = {
  "e2e-plain": "Plain Test Energi",
  "e2e-full": "Fuld Test Energi",
};

/** Selectors of every opt-in feature's UI, on the input and the result step.
 * With the plain tenant none of them may appear. */
export const FEATURE_SELECTORS = {
  input: {
    "language toggle": ".bc-lang-toggle",
    "meter-data upload": ".bc-meter, button.bc-disclosure:has-text('Eloverblik')",
    "grid services opt-in": ".bc-gs-explain",
    "installer link": ".bc-adv-link",
  },
  result: {
    "size comparison": ".bc-sc",
    financing: ".bc-fin",
    "optimal dispatch": ".bc-optimal",
    "day view": ".bc-dayview-tabs",
    "flex alternatives": ".bc-flex-summary",
    "GDPR consent": "#bc-lead-consent",
    "installer link": ".bc-adv-link",
    "language toggle": ".bc-lang-toggle",
  },
} as const;

type Fixtures = {
  t: (typeof TEXT)[Lang];
};

export const test = base.extend<Options & Fixtures>({
  lang: ["da", { option: true }],
  t: async ({ lang }, use) => use(TEXT[lang]),
});

export { expect };

/** Opens the hosted embed page (/embed/{tenant}) in the project's language.
 * Third-party requests (none expected) are blocked so tests never hang. */
export async function openWidget(
  page: Page,
  tenant: Tenant,
  lang: Lang,
  opts: { query?: string; hash?: string } = {},
): Promise<void> {
  await page.route(/^https?:\/\/(?!127\.0\.0\.1|localhost)/, (r) => r.abort());
  const qs = new URLSearchParams(opts.query ?? "");
  qs.set("lang", lang);
  await page.goto(`/embed/${tenant}?${qs}${opts.hash ?? ""}`);
  await expect(page.locator(".bc-root")).toHaveAttribute("lang", lang);
}

/** Fills the minimal consumer form and runs the calculation. */
export async function calculate(
  page: Page,
  t: (typeof TEXT)[Lang],
  opts: { postcode?: string } = {},
): Promise<void> {
  await page.locator("#bc-postcode").fill(opts.postcode ?? "8000");
  await page.getByRole("button", { name: t.submit }).click();
  await expect(page.locator(".bc-result-heading")).toBeVisible({ timeout: 60_000 });
  await expect(page.locator(".bc-result-heading")).toHaveText(t.resultHeading);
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
