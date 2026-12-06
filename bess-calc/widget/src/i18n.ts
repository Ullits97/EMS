// UI text dictionary (no i18n library). Danish is the default and the source
// of truth: `Dict` is derived from the `da` object, so `en` fails to type-check
// (`npm run typecheck`) if it misses a key or adds an unknown one.
//
// Language precedence (see App.tsx): data-lang on the embed div, else the
// tenant catalog's `default_language`, else "da". Engine-generated texts
// (assumptions, disclaimer) are requested in the same language from the API.

import { createContext, useContext } from "react";

export type Lang = "da" | "en";
export const LANGS: readonly Lang[] = ["da", "en"];

export function isLang(value: unknown): value is Lang {
  return typeof value === "string" && (LANGS as readonly string[]).includes(value);
}

const da = {
  // Language toggle
  languageLabel: "Sprog",
  languageNames: { da: "Dansk", en: "English" } as Record<Lang, string>,

  // App shell
  title: "Batteriberegner",
  subtitle: "Beregn din besparelse med et hjemmebatteri",
  loadingTenant: "Indlæser…",
  catalogError: (msg: string) => `Kunne ikke kontakte beregningstjenesten: ${msg}`,
  simulating: "Simulerer et helt år kvarter for kvarter…",
  retry: "Prøv igen",
  unknownBattery: "Ukendt batterimodel",
  unknownPv: "Ukendt solcelleanlæg",
  apiErrors: {
    catalog: (status: number) => `Katalog kunne ikke hentes (${status})`,
    simulate: (status: number) => `Beregningen fejlede (${status})`,
    lead: (status: number) => `Kunne ikke sende oplysningerne (${status})`,
  },

  // Formatting words (format.ts)
  approx: "ca.",
  yearsUnit: "år",
  orMore: "eller mere",
  perYear: "/år",
  perYearRange: (low: string, high: string) => `${low}–${high} kr./år`,
  perYearApprox: (value: string) => `ca. ${value} kr./år`,
  axisPerYear: "kr./år",

  // Strategy labels (by engine strategy key; mirror the engine's label_da)
  strategies: {
    self_consumption: "Standardstyring (egetforbrug)",
    price_optimized: "Prisoptimeret styring",
  },

  // Input step
  legendHome: "Om din bolig",
  postcode: "Postnummer",
  postcodeTipLabel: "Forklaring: postnummer",
  postcodeTip:
    "Postnummeret bestemmer dit netselskab og elprisområde (DK1/DK2), som påvirker tariffer og elpris i beregningen.",
  postcodePlaceholder: "fx 8000",
  gridArea: (label: string) => `Netområde: ${label}`,
  unknownPostcode: "Ukendt postnummer.",
  regions: {
    radius: "Radius (Storkøbenhavn/Nordsjælland)",
    bornholm: "Cerius (tilnærmet, Bornholm)",
    cerius: "Cerius (Sjælland/Lolland-Falster)",
    n1: "N1 (Jylland/Fyn, tilnærmet)",
  },
  household: "Husstandstype",
  households: {
    apartment: "Lejlighed (2.000 kWh/år)",
    house: "Hus uden elbil/varmepumpe (4.500 kWh/år)",
    house_ev: "Hus med elbil (8.000 kWh/år)",
    house_hp: "Hus med varmepumpe (9.000 kWh/år)",
    house_ev_hp: "Hus med elbil og varmepumpe (12.500 kWh/år)",
  },
  customKwh: "Årsforbrug (kWh) — valgfrit, overstyrer husstandstypen",
  customKwhToggle: "Kender du dit præcise årsforbrug? Angiv det her →",
  legendPv: "Solceller",
  hasPv: "Jeg har (eller får) solceller",
  pvSystem: "Solcelleanlæg",
  recommendTipLabel: "Forklaring: anbefal størrelse",
  pvRecommendTip:
    "Beregneren afprøver alle solcellestørrelser i kataloget og vælger den, der giver den højeste nutidsværdi for hele pakken (solceller og batteri tilsammen).",
  recommend: "Anbefal størrelse (bedste økonomi)",
  installed: (price: string) => `${price} installeret`,
  orientation: "Orientering",
  orientations: { S: "Syd", SE_SW: "Sydøst/Sydvest", E_W: "Øst/Vest" },
  installedPrice: "Installeret pris (kr.)",
  pvPriceTipLabel: "Forklaring: solcellepris",
  catalogPriceTip:
    "Forudfyldt med katalogprisen — ret den, hvis du vil tilpasse tilbuddet til kunden.",
  pvKwp: "Solcelleanlæg (kWp)",
  pvPriceOptional: "Installeret pris for solcelleanlæg (kr.) — valgfrit",
  pvPriceFreeformTip:
    "Angiv prisen for at se om solceller alene betaler sig, uafhængigt af batteriet.",
  pvPricePlaceholder: "fx 54000",
  legendBattery: "Batteri",
  battery: "Batteri",
  batteryRecommendTip:
    'Beregneren afprøver alle batteristørrelser i kataloget og vælger den, der giver den højeste nutidsværdi (NPV) over batteriets levetid. Står solceller også på "anbefal størrelse", afprøves alle kombinationer samlet.',
  batteryPriceTipLabel: "Forklaring: batteripris",
  submit: "Beregn besparelse",

  // Result step
  editInput: "← Ret indtastning",
  print: "Udskriv resultat",
  seeAllAssumptions: "Se alle forudsætninger nedenfor.",
  someUnverified: "Nogle satser i beregningen er endnu ikke verificeret.",
  savingsWithB: "Besparelse med prisoptimeret styring",
  payback: "Tilbagebetalingstid",
  paybackNever: (lifetime: number) => `over ${lifetime} år (batteriets levetid)`,
  npvAfter: (lifetime: number, name: string) => `Nutidsværdi efter ${lifetime} år (${name})`,
  upTo: (value: string) => ` til ${value}`,
  secWorked: "Sådan hænger tallene sammen (år 1)",
  secPvAlone: "Giver solceller alene mening?",
  secSystems: "Ingen anlæg vs. kun solceller vs. solceller + batteri",
  secSources: "Hvor kommer besparelsen fra? (år 1)",
  chartSelf: "Egetforbrug",
  chartTariff: "Tarifbesparelse",
  chartArbitrage: "Arbitrage",
  chartCaption: (label: string) => `Bjælken for '${label}' svarer til tallene ovenfor.`,
  secBatteries: "Sammenligning af batteristørrelser (nutidsværdi)",
  secPvSizes: "Sammenligning af solcellestørrelser (nutidsværdi)",
  secPackage: "Samlet pakke-økonomi (solceller + batteri)",
  secStrategies: "Standard vs. prisoptimeret styring",
  recommended: "Anbefalet",
  savingsYear1: "Besparelse år 1",
  avgSavings: (lifetime: number) => `Gns. årlig besparelse (${lifetime} år)`,
  npv: "Nutidsværdi (NPV)",
  yourInputs: "Dine indtastninger",
  priceArea: "Elområde",
  priceAreaText: (area: string, dso: string) => `${area} · netselskab ${dso}`,
  consumption: "Forbrug",
  consumptionText: (kwh: string, profile: string) => `${kwh} kWh/år (profil "${profile}")`,
  pv: "Solceller",
  pvText: (kwp: number, orientation: string) => `${kwp} kWp, orientering ${orientation}`,
  noPv: "Ingen solceller",
  taxScenario: "Afgiftsscenarie",
  assumptions: "Forudsætninger",
  referenceFooter: (year: number, version: string) => `Referenceår ${year} · motor v${version}`,

  // WorkedExample / PV / package cards / comparison tables
  billWithoutBattery: "Din elregning uden batteri (år 1)",
  billWithBattery: (label: string) => `Din elregning med batteri (${label}, år 1)`,
  savingsYear1Total: "= Besparelse år 1",
  pvPriceMissing:
    "Angiv installeret pris for solcelleanlægget i formularen for at se, om solceller alene betaler sig, uafhængigt af batteriet.",
  paybackOrNever: (lifetime: number) => `over ${lifetime} år (eller aldrig)`,
  billNoSystem: "Elregning uden anlæg (år 1)",
  billPvOnly: "Elregning med kun solceller (år 1)",
  totalInvestment: "Samlet investering (solceller + batteri)",
  paybackTotal: "Tilbagebetalingstid (samlet)",
  npvTotal: "Nutidsværdi (samlet)",
  noSystem: "Ingen anlæg",
  pvOnly: "Kun solceller",
  pvAndBattery: "Solceller + batteri",
  billYear1: "Elregning (år 1)",
  savingsVsNone: "Besparelse vs. ingen anlæg",
  capacity: "Kapacitet",
  priceInstalled: "Pris installeret",
  selected: "Valgt",
  npvPackage: "Nutidsværdi (samlet pakke)",
  npvPvAlone: "Nutidsværdi (solceller alene)",

  // Contact / lead capture
  contact: (name: string) => `Kontakt ${name}`,
  leadThanks: (name: string) => `Tak! ${name} kontakter dig snart.`,
  leadTitle: "Vil du kontaktes om et tilbud?",
  leadName: "Navn",
  leadPhone: "Telefon",
  leadEmail: "Email",
  leadConsent: (name: string) =>
    `Ved at sende accepterer du at ${name} kontakter dig baseret på disse oplysninger.`,
  leadSending: "Sender…",
  leadSubmit: "Send mine oplysninger",
};

export type Dict = typeof da;

const en: Dict = {
  languageLabel: "Language",
  languageNames: { da: "Dansk", en: "English" },

  title: "Battery calculator",
  subtitle: "Calculate your savings with a home battery",
  loadingTenant: "Loading…",
  catalogError: (msg) => `Could not reach the calculation service: ${msg}`,
  simulating: "Simulating a full year, quarter-hour by quarter-hour…",
  retry: "Try again",
  unknownBattery: "Unknown battery model",
  unknownPv: "Unknown solar PV system",
  apiErrors: {
    catalog: (status) => `Could not load the catalogue (${status})`,
    simulate: (status) => `The calculation failed (${status})`,
    lead: (status) => `Could not send your details (${status})`,
  },

  approx: "approx.",
  yearsUnit: "years",
  orMore: "or more",
  perYear: "/year",
  perYearRange: (low, high) => `DKK ${low}–${high}/year`,
  perYearApprox: (value) => `approx. DKK ${value}/year`,
  axisPerYear: "DKK/year",

  strategies: {
    self_consumption: "Standard control (self-consumption)",
    price_optimized: "Price-optimised control",
  },

  legendHome: "About your home",
  postcode: "Postcode",
  postcodeTipLabel: "Explanation: postcode",
  postcodeTip:
    "Your postcode determines your grid company and electricity price area (DK1/DK2), which affect tariffs and electricity prices in the calculation.",
  postcodePlaceholder: "e.g. 8000",
  gridArea: (label) => `Grid area: ${label}`,
  unknownPostcode: "Unknown postcode.",
  regions: {
    radius: "Radius (Greater Copenhagen/North Zealand)",
    bornholm: "Cerius (approximate, Bornholm)",
    cerius: "Cerius (Zealand/Lolland-Falster)",
    n1: "N1 (Jutland/Funen, approximate)",
  },
  household: "Household type",
  households: {
    apartment: "Apartment (2,000 kWh/year)",
    house: "House without EV/heat pump (4,500 kWh/year)",
    house_ev: "House with EV (8,000 kWh/year)",
    house_hp: "House with heat pump (9,000 kWh/year)",
    house_ev_hp: "House with EV and heat pump (12,500 kWh/year)",
  },
  customKwh: "Annual consumption (kWh) — optional, overrides the household type",
  customKwhToggle: "Know your exact annual consumption? Enter it here →",
  legendPv: "Solar PV",
  hasPv: "I have (or will get) solar panels",
  pvSystem: "Solar PV system",
  recommendTipLabel: "Explanation: recommend size",
  pvRecommendTip:
    "The calculator tries every solar PV size in the catalogue and picks the one with the highest net present value for the whole package (solar PV and battery together).",
  recommend: "Recommend size (best economics)",
  installed: (price) => `${price} installed`,
  orientation: "Orientation",
  orientations: { S: "South", SE_SW: "South-east/South-west", E_W: "East/West" },
  installedPrice: "Installed price (DKK)",
  pvPriceTipLabel: "Explanation: solar PV price",
  catalogPriceTip:
    "Prefilled with the catalogue price — adjust it if you want to tailor the quote to the customer.",
  pvKwp: "Solar PV system (kWp)",
  pvPriceOptional: "Installed price of the solar PV system (DKK) — optional",
  pvPriceFreeformTip:
    "Enter the price to see whether solar PV pays off on its own, independently of the battery.",
  pvPricePlaceholder: "e.g. 54000",
  legendBattery: "Battery",
  battery: "Battery",
  batteryRecommendTip:
    'The calculator tries every battery size in the catalogue and picks the one with the highest net present value (NPV) over the battery\'s lifetime. If solar PV is also set to "recommend size", all combinations are tried together.',
  batteryPriceTipLabel: "Explanation: battery price",
  submit: "Calculate savings",

  editInput: "← Edit inputs",
  print: "Print result",
  seeAllAssumptions: "See all assumptions below.",
  someUnverified: "Some rates in the calculation have not been verified yet.",
  savingsWithB: "Savings with price-optimised control",
  payback: "Payback time",
  paybackNever: (lifetime) => `over ${lifetime} years (battery lifetime)`,
  npvAfter: (lifetime, name) => `Net present value after ${lifetime} years (${name})`,
  upTo: (value) => ` to ${value}`,
  secWorked: "How the numbers add up (year 1)",
  secPvAlone: "Does solar PV alone make sense?",
  secSystems: "No system vs. solar PV only vs. solar PV + battery",
  secSources: "Where do the savings come from? (year 1)",
  chartSelf: "Self-consumption",
  chartTariff: "Tariff savings",
  chartArbitrage: "Arbitrage",
  chartCaption: (label) => `The bar for '${label}' matches the figures above.`,
  secBatteries: "Battery size comparison (net present value)",
  secPvSizes: "Solar PV size comparison (net present value)",
  secPackage: "Combined package economics (solar PV + battery)",
  secStrategies: "Standard vs. price-optimised control",
  recommended: "Recommended",
  savingsYear1: "Savings year 1",
  avgSavings: (lifetime) => `Avg. annual savings (${lifetime} years)`,
  npv: "Net present value (NPV)",
  yourInputs: "Your inputs",
  priceArea: "Price area",
  priceAreaText: (area, dso) => `${area} · grid company ${dso}`,
  consumption: "Consumption",
  consumptionText: (kwh, profile) => `${kwh} kWh/year (profile "${profile}")`,
  pv: "Solar PV",
  pvText: (kwp, orientation) => `${kwp} kWp, orientation ${orientation}`,
  noPv: "No solar PV",
  taxScenario: "Tax scenario",
  assumptions: "Assumptions",
  referenceFooter: (year, version) => `Reference year ${year} · engine v${version}`,

  billWithoutBattery: "Your electricity bill without a battery (year 1)",
  billWithBattery: (label) => `Your electricity bill with a battery (${label}, year 1)`,
  savingsYear1Total: "= Savings year 1",
  pvPriceMissing:
    "Enter the installed price of the solar PV system in the form to see whether solar PV pays off on its own, independently of the battery.",
  paybackOrNever: (lifetime) => `over ${lifetime} years (or never)`,
  billNoSystem: "Electricity bill without a system (year 1)",
  billPvOnly: "Electricity bill with solar PV only (year 1)",
  totalInvestment: "Total investment (solar PV + battery)",
  paybackTotal: "Payback time (combined)",
  npvTotal: "Net present value (combined)",
  noSystem: "No system",
  pvOnly: "Solar PV only",
  pvAndBattery: "Solar PV + battery",
  billYear1: "Electricity bill (year 1)",
  savingsVsNone: "Savings vs. no system",
  capacity: "Capacity",
  priceInstalled: "Installed price",
  selected: "Selected",
  npvPackage: "Net present value (combined package)",
  npvPvAlone: "Net present value (solar PV alone)",

  contact: (name) => `Contact ${name}`,
  leadThanks: (name) => `Thank you! ${name} will contact you soon.`,
  leadTitle: "Would you like to be contacted about a quote?",
  leadName: "Name",
  leadPhone: "Phone",
  leadEmail: "Email",
  leadConsent: (name) =>
    `By submitting, you agree that ${name} may contact you based on these details.`,
  leadSending: "Sending…",
  leadSubmit: "Send my details",
};

export const DICTS: Record<Lang, Dict> = { da, en };

/** Display label for an engine strategy; falls back to the engine's label_da. */
export function strategyLabel(t: Dict, s: { strategy: string; label_da: string }): string {
  return t.strategies[s.strategy as keyof Dict["strategies"]] ?? s.label_da;
}

/** Display label for a PV orientation code (S, SE_SW, E_W). */
export function orientationLabel(t: Dict, code: string): string {
  return t.orientations[code as keyof Dict["orientations"]] ?? code;
}

export const LangContext = createContext<Lang>("da");

/** Current UI dictionary; re-renders when the provider's language changes. */
export function useT(): Dict {
  return DICTS[useContext(LangContext)];
}
