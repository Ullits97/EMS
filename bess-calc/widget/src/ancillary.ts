// Ancillary services ("systemydelser") via an aggregator: market list, form
// state and request mapping (engine: ancillary.py, config/ancillary.yaml,
// docs/systemydelser.md). Opt-in; without it no `ancillary` block is sent.
import type { AncillarySpec } from "./types";

export type PriceArea = "DK1" | "DK2";

export interface AncillaryMarketInfo {
  id: AncillarySpec["market"];
  label: string;
  area: PriceArea;
  available: boolean;
  /** Why a household cannot take part (shown next to the disabled option). */
  reason?: string;
}

const NOT_FOR_HOUSEHOLDS_AFRR =
  "Ikke for private: mindste bud 1 MW, styresignal fra Energinet hvert 4. sekund, og ingen " +
  "aggregator tager hjemmebatterier med endnu.";
const NOT_FOR_HOUSEHOLDS_MFRR =
  "Ikke for private: mindste bud 1 MW, kræver op til 8 timers energi og balanceansvar.";

// Mirrors config/ancillary.yaml (the engine rejects unavailable markets).
export const ANCILLARY_MARKETS: AncillaryMarketInfo[] = [
  { id: "fcr_dk1", label: "FCR (frekvensreserve)", area: "DK1", available: true },
  { id: "fcr_d_up_dk2", label: "FCR-D op (ved lav frekvens)", area: "DK2", available: true },
  { id: "fcr_d_down_dk2", label: "FCR-D ned (ved høj frekvens)", area: "DK2", available: true },
  {
    id: "fcr_n_dk2",
    label: "FCR-N (normaldrift)",
    area: "DK2",
    available: false,
    reason:
      "Ingen aggregator tilbyder det for hjemmebatterier, og det kræver 1 times energi i begge retninger.",
  },
  { id: "afrr_dk1", label: "aFRR (automatisk reserve)", area: "DK1", available: false, reason: NOT_FOR_HOUSEHOLDS_AFRR },
  { id: "afrr_dk2", label: "aFRR (automatisk reserve)", area: "DK2", available: false, reason: NOT_FOR_HOUSEHOLDS_AFRR },
  { id: "mfrr_dk1", label: "mFRR (manuel reserve)", area: "DK1", available: false, reason: NOT_FOR_HOUSEHOLDS_MFRR },
  { id: "mfrr_dk2", label: "mFRR (manuel reserve)", area: "DK2", available: false, reason: NOT_FOR_HOUSEHOLDS_MFRR },
];

export const DEFAULT_MARKET: Record<PriceArea, AncillarySpec["market"]> = {
  DK1: "fcr_dk1",
  DK2: "fcr_d_up_dk2",
};

export function marketsFor(area: PriceArea): AncillaryMarketInfo[] {
  return ANCILLARY_MARKETS.filter((m) => m.area === area);
}

/** Overblik toggle: the area's default market, everything else engine defaults. */
export function overviewAncillary(area: PriceArea): AncillarySpec {
  return { market: DEFAULT_MARKET[area] };
}

export const HOUR_PRESETS = {
  all: { label: "Hele døgnet", start: 0, end: 24 },
  night: { label: "Om natten (kl. 22–06)", start: 22, end: 6 },
  day: { label: "Om dagen (kl. 06–22)", start: 6, end: 22 },
} as const;
export type HourPreset = keyof typeof HOUR_PRESETS;

export interface AncillaryForm {
  enabled: boolean;
  market: string; // "" = the area's default
  reservedKw: string; // "" = engine default (half the battery power, within the rules)
  sharePct: string;
  feeDkk: string;
  hours: HourPreset;
  days: "all" | "weekdays" | "weekends";
}

export const ANCILLARY_FORM_DEFAULT: AncillaryForm = {
  enabled: false,
  market: "",
  reservedKw: "",
  sharePct: "25",
  feeDkk: "0",
  hours: "all",
  days: "all",
};

/** The chosen market when it belongs to the area, else the area's default. */
export function effectiveMarket(form: AncillaryForm, area: PriceArea): AncillarySpec["market"] {
  const chosen = ANCILLARY_MARKETS.find((m) => m.id === form.market);
  return chosen && chosen.area === area ? chosen.id : DEFAULT_MARKET[area];
}

const parse = (text: string): number => (text.trim() === "" ? NaN : Number(text.replace(",", ".")));

/** Danish error texts per field (empty when valid or switched off). */
export function ancillaryFormErrors(form: AncillaryForm, area: PriceArea): Record<string, string> {
  const errors: Record<string, string> = {};
  if (!form.enabled) return errors;
  const market = ANCILLARY_MARKETS.find((m) => m.id === effectiveMarket(form, area));
  if (!market) errors.market = `Vælg et marked i ${area}.`;
  else if (!market.available) errors.market = market.reason ?? "Ikke tilgængeligt for private.";
  if (form.reservedKw.trim() !== "") {
    const kw = parse(form.reservedKw);
    if (!(kw > 0 && kw <= 50)) errors.reservedKw = "Angiv 0,1–50 kW, eller lad feltet stå tomt.";
  }
  const share = parse(form.sharePct);
  if (!(share >= 0 && share < 100)) errors.sharePct = "Angiv 0–99 %.";
  const fee = parse(form.feeDkk);
  if (!(fee >= 0 && fee <= 20000)) errors.feeDkk = "Angiv 0–20.000 kr./år.";
  return errors;
}

/** Request block for the Avanceret form; null when switched off. */
export function ancillaryFromForm(form: AncillaryForm, area: PriceArea): AncillarySpec | null {
  if (!form.enabled) return null;
  const preset = HOUR_PRESETS[form.hours];
  const spec: AncillarySpec = {
    market: effectiveMarket(form, area),
    aggregator_share: parse(form.sharePct) / 100,
    fixed_fee_dkk_yr: parse(form.feeDkk),
    start_hour: preset.start,
    end_hour: preset.end,
    days: form.days,
  };
  if (form.reservedKw.trim() !== "") spec.reserved_kw = parse(form.reservedKw);
  return spec;
}

/** Finite number or null (results from older engines lack the block). */
export function finite(v: unknown): number | null {
  return typeof v === "number" && Number.isFinite(v) ? v : null;
}
