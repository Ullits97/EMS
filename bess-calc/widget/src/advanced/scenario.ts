// Scenario export/import (JSON file) and "copy as text" for the advanced tab.
// Nothing is stored server-side: the installer keeps the file.

import { dkk } from "../format";
import { DICTS, type Dict } from "../i18n";
import { FIELDS, FIELD_BY_ID, displayValue, fieldLabel, isChanged, type FormValues } from "./fields";
import { EMPTY_QUOTE, computeQuote, type QuoteInput } from "./quote";

type Adv = Dict["adv"];
const DA: Adv = DICTS.da.adv;

export const SCENARIO_KIND = "besscalc-scenario";
export const SCENARIO_VERSION = 1;

export interface Scenario {
  kind: typeof SCENARIO_KIND;
  version: number;
  tenant_id: string;
  product: string;
  created_at: string;
  values: FormValues;
  quote: QuoteInput;
  use_quote: boolean;
}

export function toScenario(
  tenantId: string,
  product: string,
  values: FormValues,
  quote: QuoteInput,
  useQuote: boolean,
  now: Date = new Date(),
): Scenario {
  return {
    kind: SCENARIO_KIND,
    version: SCENARIO_VERSION,
    tenant_id: tenantId,
    product,
    created_at: now.toISOString(),
    values: { ...values },
    quote: { ...quote },
    use_quote: useQuote,
  };
}

export function scenarioToJson(s: Scenario): string {
  return JSON.stringify(s, null, 2);
}

/**
 * Parse an uploaded scenario. Only known field ids with the right type are
 * kept; anything else is dropped. Throws a message (active language, Danish
 * by default) on invalid files.
 */
export function parseScenario(text: string, t: Adv = DA): Scenario {
  let data: unknown;
  try {
    data = JSON.parse(text);
  } catch {
    throw new Error(t.badJson);
  }
  const d = data as Partial<Scenario> | null;
  if (!d || typeof d !== "object" || d.kind !== SCENARIO_KIND) {
    throw new Error(t.notScenario);
  }
  if (typeof d.version !== "number" || d.version > SCENARIO_VERSION) {
    throw new Error(t.newerVersion);
  }
  const values: FormValues = {};
  for (const [id, v] of Object.entries(d.values ?? {})) {
    const f = FIELD_BY_ID[id];
    if (!f) continue;
    if (f.kind === "bool" && typeof v === "boolean") values[id] = v;
    if (f.kind !== "bool" && (typeof v === "string" || typeof v === "number")) values[id] = String(v);
  }
  const quote: QuoteInput = { ...EMPTY_QUOTE };
  for (const key of Object.keys(EMPTY_QUOTE) as (keyof QuoteInput)[]) {
    const v = (d.quote as Record<string, unknown> | undefined)?.[key];
    if (key === "vatIncluded") {
      if (typeof v === "boolean") quote.vatIncluded = v;
    } else if (typeof v === "number" && Number.isFinite(v)) {
      quote[key] = v;
    }
  }
  return {
    kind: SCENARIO_KIND,
    version: d.version,
    tenant_id: typeof d.tenant_id === "string" ? d.tenant_id : "",
    product: typeof d.product === "string" ? d.product : "",
    created_at: typeof d.created_at === "string" ? d.created_at : "",
    values,
    quote,
    use_quote: d.use_quote === true,
  };
}

// Plain text: ordinary spaces instead of the UI's non-breaking ones.
const kr = (v: number): string => dkk(v).replace(/\u00a0/g, " ");

/** Plain-text summary for e-mail/notes. Never includes cost or margin. */
export function scenarioText(
  product: string,
  values: FormValues,
  defaults: FormValues,
  quote: QuoteInput,
  useQuote: boolean,
  summary?: { savings: string; payback: string; npv: string },
  t: Adv = DA,
): string {
  const lines = [t.textHeader(product)];
  const changed = FIELDS.filter((f) => isChanged(f.id, values, defaults));
  if (changed.length) {
    lines.push("", t.textChanged);
    for (const f of changed) lines.push(`- ${fieldLabel(t, f)}: ${displayValue(f, values[f.id], t)}`);
  }
  if (useQuote) {
    const q = computeQuote(quote, values["pv.enabled"] === true, t);
    lines.push("", t.textQuote(kr(q.customerTotalDkk), quote.vatIncluded ? t.inclVat : t.exclVat));
    if (q.discountDkk > 0) lines.push(t.textDiscount(kr(q.discountDkk)));
  }
  if (summary) {
    lines.push(
      "",
      t.textSavings(summary.savings),
      t.textPayback(summary.payback),
      t.textNpv(summary.npv),
    );
  }
  lines.push("", t.textDisclaimer);
  return lines.join("\n");
}
