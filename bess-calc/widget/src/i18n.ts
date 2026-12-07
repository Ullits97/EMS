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
  simulating: "Simulerer et helt år kvarter for kvarter…",
  retry: "Prøv igen",
  unknownBattery: "Ukendt batterimodel",
  unknownPv: "Ukendt solcelleanlæg",
  apiErrors: {
    what: {
      catalog: "Beregneren kunne ikke indlæses",
      simulate: "Beregningen fejlede",
      lead: "Dine oplysninger kunne ikke sendes",
    },
    notFound: (what: string) => `${what}: beregneren er ikke sat op for denne side (fejl 404).`,
    invalid: (what: string, status: number) =>
      `${what}: tjenesten kunne ikke bruge de indtastede oplysninger. Ret indtastningen og prøv igen (fejl ${status}).`,
    rateLimited: (what: string) =>
      `${what}: for mange forespørgsler lige nu. Vent et øjeblik og prøv igen.`,
    server: (what: string, status: number) =>
      `${what}: der opstod en fejl hos beregningstjenesten. Prøv igen om lidt (fejl ${status}).`,
    other: (what: string, status: number) => `${what} (fejl ${status}).`,
    timeout: (what: string) => `${what}: beregningstjenesten svarede ikke i tide. Prøv igen om lidt.`,
    network: (what: string) =>
      `${what}: kunne ikke kontakte beregningstjenesten. Tjek din internetforbindelse og prøv igen.`,
  },

  // Formatting words (format.ts)
  approx: "ca.",
  yearsUnit: "år",
  orMore: "eller mere",
  perYear: "/år",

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
  editInput: "Ret indtastning",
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
  secSources: "Hvor kommer besparelsen fra? (kr., år 1)",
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
  consumptionText: (kwh: string, profile: string) => `${kwh} kWh/år (${profile})`,
  pv: "Solceller",
  pvText: (kwp: string, orientation: string) => `${kwp}, orientering ${orientation}`,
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
    `Ved at sende accepterer du, at ${name} kontakter dig baseret på disse oplysninger.`,
  leadSending: "Sender…",
  leadSubmit: "Send mine oplysninger",

  // Formatting helpers shared by several components
  pct: (value: string) => `${value} %`,
  overYears: (n: number) => `over ${n} år`,
  important: "Vigtigt:",
  optional: "(valgfrit)",
  profiles: {
    base: "almindelig husstand",
    base_ev: "husstand med elbil",
    base_hp: "husstand med varmepumpe",
    base_ev_hp: "husstand med elbil og varmepumpe",
  },
  taxScenarios: {
    low_2026_27: "Nedsat elafgift 2026–27, derefter fuld sats",
    normalized_post_2027: "Fuld elafgift alle år",
  },

  // Loading / announcements (App)
  calculating: "Beregner…",
  resultAnnouncement: (battery: string, savings: string, payback: string) =>
    `Resultat klar for ${battery}: besparelse ${savings}, tilbagebetalingstid ${payback}.`,
  progressLabel: "Beregninger gennemført",
  progress: (done: number, total: number) => `${done} af ${total} kombinationer beregnet`,
  slow: "Det tager lidt længere end normalt — vi regner stadig. Du behøver ikke at genindlæse siden.",
  backToInput: "Tilbage til indtastning",

  // Input validation
  errPostcodeMissing: "Indtast dit postnummer (4 cifre).",
  errPostcodeShort: "Postnummeret skal have 4 cifre.",
  errPostcodeUnknown:
    "Ukendt postnummer. Beregneren dækker danske postnumre (ikke Færøerne og Grønland).",
  errKwh: "Angiv et årsforbrug mellem 1 og 99.999 kWh.",
  errKwp: "Angiv anlæggets størrelse mellem 0,1 og 50 kWp.",
  errPrice: "Prisen skal være større end 0 kr.",

  // Grid company (DSO) choice
  siteApproxNote: (dso: string, tariff: string) =>
    `Dit netselskab (${dso}) er ikke med i beregneren endnu – vi bruger tarifferne for ${tariff} som tilnærmelse.`,
  dso: "Netselskab",
  dsoTipLabel: "Forklaring: netselskab",
  dsoTip:
    "Netselskabet er gættet ud fra postnummeret og kan være forkert nær grænserne mellem netområder. Du finder dit netselskab på elregningen.",
  dsoFromPostcode: (name: string) => `Ud fra postnummer (${name})`,
  dsoApproximatedSuffix: "(tilnærmet)",
  dsoApproximatedWith: (dso: string, tariff: string) => `${dso} (tariffer tilnærmet med ${tariff})`,

  // Electric car charging
  evCharging: "Opladning af elbil",
  evChargingTipLabel: "Forklaring: opladning af elbil",
  evChargingTip:
    "Hvornår lader elbilen typisk? Lader den, når du kommer hjem, falder forbruget i de dyre aftentimer, hvor batteriet skal dække mest. Med smart natladning flyttes opladningen til de billige nattetimer.",
  evChargingOptions: {
    evening: "Om aftenen ved hjemkomst (ca. kl. 17–22)",
    night: "Smart natladning (billige nattetimer)",
  },
  evChargingEcho: {
    evening: "elbil: opladning ved hjemkomst",
    night: "elbil: smart natladning",
  },

  // Result step extras
  resultHeading: (battery: string) => `Dit resultat med ${battery}`,
  recommendedSuffix: (label: string) => `${label} (anbefalet)`,

  // Lead form validation
  leadPhoneOrEmail: "Udfyld telefon eller email (eller begge).",
  leadNeedContact: "Angiv telefonnummer eller email, så vi kan kontakte dig.",
  leadPhoneInvalid: "Telefonnummeret skal have mindst 8 cifre.",
  leadEmailInvalid: "Emailadressen ser ikke rigtig ud (fx navn@mail.dk).",

  // Savings chart (screen-reader summary)
  chartSummaryLead: "Søjlediagram over besparelsen i år 1.",
  chartSummaryRow: (name: string, self: string, tariff: string, arbitrage: string) =>
    `${name}: egetforbrug ${self}, tarifbesparelse ${tariff}, arbitrage ${arbitrage}.`,

  // Price uncertainty (sensitivity) notes
  puWith: "Med prisusikkerhed:",
  puWhy: "Hvorfor?",
  puNeverWithin: (n: number) => `tjener sig ikke hjem inden for ${n} år`,
  puToMoreThan: (low: string, n: number) => `${low} år til mere end ${n} år`,
  puNpvRange: (low: string, high: string) => `${low} til ${high}`,

  // Sensitivity section
  sensTitle: "Følsomhed: hvad hvis priserne bliver anderledes?",
  sensLead: (n: number) =>
    `Elpriser og tariffer kendes ikke for de næste ${n} år. Her ændres én forudsætning ad gangen, og vi viser, hvor meget nutidsværdien (prisoptimeret styring) flytter sig. Den længste bjælke er den største usikkerhed.`,
  sensSummaryPayback: "Samlet med prisusikkerhed: tilbagebetaling",
  sensSummaryNpv: "nutidsværdi",
  sensLower: "Lavere end hovedberegningen",
  sensHigher: "Højere end hovedberegningen",
  sensSwing: (amount: string) => `spænd ${amount}`,
  sensBase: "Hovedberegning",
  sensBaseLine: (amount: string) => `Fuldt optrukket lodret streg: hovedberegningen (${amount}).`,
  sensZeroLine: (zero: string) => `Stiplet streg: ${zero} (batteriet tjener sig netop hjem).`,
  sensAssumptionsTitle: "Følsomhedsanalyse og prisusikkerhed",

  // Battery life section
  lifeTitle: "Batteriets levetid",
  lifeLead: (calPct: string, thresholdPct: string) =>
    `Et batteri mister kapacitet på to måder: med alderen (${calPct} om året) og hver gang det lades op og ud. Prisoptimeret styring bruger batteriet mere og slider det derfor hurtigere. ${thresholdPct} kapacitet er typisk grænsen i producentens garanti; beregningen regner videre med den lavere kapacitet.`,
  lifeThreshold: (value: string) => `${value} %-grænse`,
  lifeChartLabel: (summary: string) => `Batteriets kapacitet over tid. ${summary}.`,
  lifeSummary: (label: string, pct: string, n: number) => `${label}: fra 100 % til ${pct} efter ${n} år`,
  lifeSummaryEol: (pct: string, year: number) => `, når ${pct} i år ${year}`,
  lifeStart: "start",
  lifeAfterYear: (i: number) => `efter år ${i}`,
  lifeCyclesTitle: "Opladninger pr. år",
  lifeCycles: (year1: string, avg: string) =>
    `ca. ${year1} fulde cyklusser i år 1, ${avg} i snit`,
  lifeRemainingTitle: (n: number) => `Restkapacitet efter ${n} år`,
  lifeRemaining: (pct: string, kwh: string, capacity: string) =>
    `${pct} (ca. ${kwh} af ${capacity} kWh)`,
  lifeEolTitle: (pct: string) => `Når ${pct} kapacitet`,
  lifeEolYear: (year: number) => `i år ${year}`,
  lifeEolNotWithin: (n: number) => `ikke inden for ${n} år`,
  lifeWarrantyTitle: "Brugt af cyklusgarantien",
  lifeWarranty: (total: string, cycleLife: string, pct: string) =>
    `${total} af ${cycleLife} cyklusser (${pct})`,
  lifeWarrantyExceeded: "mere end producenten angiver",
  lifeLossSplit: (total: string, calendar: string, cycles: string) =>
    `Kapacitetstab i alt ${total} %-point: ${calendar} fra alder og ${cycles} fra brug`,
  lifeAge: "alder",
  lifeUse: "brug",
  lifeFloorNote: (pct: string) =>
    `Beregningen holder kapaciteten på mindst ${pct}; i praksis ville batteriet nok blive udskiftet før.`,

  // Share link + printable report actions
  share: {
    saveReport: "Gem / print rapport",
    copyLink: "Kopiér link til resultatet",
    copied: "Linket er kopieret. Det gemmer dine indtastninger — ikke dine kontaktoplysninger.",
    copyManually: "Kopiér linket herunder:",
    dialogLabel: "Rapport til udskrift",
    pdfHint: "Vælg “Gem som PDF” i udskriftsdialogen for at gemme rapporten.",
    print: "Udskriv / gem som PDF",
    close: "Luk",
  },

  // Printable report
  report: {
    ariaLabel: "Rapport",
    prepared: "Udarbejdet",
    title: "Beregning af hjemmebatteri",
    lead: (pkg: string, year: number) =>
      `Vejledende beregning af besparelse og tilbagebetalingstid for ${pkg}, simuleret kvarter for kvarter over et helt år med historiske elpriser (referenceår ${year}).`,
    note: "Bemærk:",
    overview: "Resultat i overblik",
    packageChosen: "Valgt pakke",
    packageRecommended: "Anbefalet pakke",
    packageName: (battery: string, kwp: string) => `${battery} + ${kwp} kWp solceller`,
    kpiSavings: "Besparelse, prisoptimeret styring (gns.)",
    kpiPayback: "Tilbagebetalingstid (batteri)",
    kpiNpv: (n: number) => `Nutidsværdi efter ${n} år`,
    batteryPrice: "Batteri, installeret pris",
    expectedLifetime: "Forventet levetid",
    pvPrice: "Solceller, installeret pris",
    packagePrice: "Samlet pris (pakke)",
    packageSavings: "Samlet besparelse (gns.)",
    packagePayback: "Samlet tilbagebetalingstid",
    packageNpv: "Samlet nutidsværdi",
    areaAndDso: "Elområde og netselskab",
    household: "Husstand",
    annualConsumption: "Årsforbrug",
    yes: "Ja",
    no: "Nej",
    pvYesRecommended: "Ja · størrelse anbefalet af beregneren",
    batteryChoice: "Batterivalg",
    batteryRecommended: "Størrelse anbefalet af beregneren (bedste økonomi)",
    batteryChosen: "Valgt af dig",
    billWithout: "Elregning uden batteri (år 1)",
    billWith: "Elregning med batteri (år 1)",
    ofWhichSelf: "Heraf egetforbrug",
    ofWhichTariff: "Heraf tarifbesparelse",
    ofWhichArbitrage: "Heraf arbitrage",
    intervalNote:
      "Intervallerne spænder fra en forsigtig vurdering af den prisoptimerede styring til den teoretiske øvre grænse med perfekt prisviden.",
    pvAlone: "Solceller alene",
    footer: (name: string, date: string, year: number, version: string) =>
      `${name} · udarbejdet ${date} · referenceår ${year} · motor v${version}`,
  },

  // GDPR (opt-in per tenant: consent checkbox on the lead form)
  gdpr: {
    consent: (name: string) =>
      `Jeg giver samtykke til, at ${name} som dataansvarlig behandler mit navn, mine kontaktoplysninger og min beregning for at kontakte mig om et tilbud.`,
    readMoreIn: "Læs mere i",
    privacyPolicy: "privatlivspolitikken",
    withdrawNote: (name: string) =>
      `Samtykket er frivilligt og kan til enhver tid trækkes tilbage ved at kontakte ${name}.`,
    consentRequired: "Sæt flueben for at give samtykke, før du sender.",
  },

  // Financing (opt-in per tenant: `financing.offered`)
  financing: {
    title: "Finansiering",
    toggle: "Vis eksempel med lån",
    intro: (withPv: boolean, partner: string | null) =>
      `Se hvad det koster om måneden, hvis anlægget ${withPv ? "(solceller + batteri) " : ""}finansieres med lån${partner ? ` via ${partner}` : ""}.`,
    downPayment: "Udbetaling (kr.)",
    term: "Løbetid",
    termYears: (n: number) => `${n} år`,
    rate: "Rente (% p.a.)",
    calculate: "Beregn",
    calculating: "Beregner…",
    calculatingFinancing: "Beregner finansiering…",
    errDown: "Angiv en udbetaling på 0 kr. eller mere.",
    errDownTooHigh: (price: string) => `Udbetalingen skal være mindre end prisen (${price}).`,
    errRate: (max: number) => `Angiv en rente mellem 0 og ${max} %.`,
    failed: (msg: string) => `Beregningen fejlede: ${msg}`,
    rangeTo: "til",
    summaryPayment: "Månedlig ydelse",
    summarySavings: "forventet månedlig besparelse",
    savingsNote: (horizon: number, year1: string) =>
      `Besparelsen er gennemsnittet over batteriets levetid (${horizon} år). År 1: ${year1} pr. måned.`,
    netYear1: "Netto pr. måned i år 1",
    breakEven: "Tjent hjem (med lån)",
    npv: "Nutidsværdi med lån",
    notWithin: (n: number) => `Ikke inden for ${n} år`,
    yearN: (n: number) => `År ${n}`,
    yearRange: (lo: number, hi: number) => `År ${lo}–${hi}`,
    yearOrLater: (n: number) => `År ${n} eller senere`,
    exampleTitle: "Illustrativt eksempel – ikke et kredittilbud",
    price: "Anlæggets pris",
    down: "Udbetaling",
    loan: "Lånebeløb",
    termLabel: "Løbetid",
    months: (n: number) => `${n} måneder`,
    fixedRate: "Fast debitorrente",
    perAnnum: "p.a.",
    fee: "Etableringsgebyr",
    aaop: "ÅOP",
    creditCost: "Samlede kreditomkostninger",
    repayable: "Samlet beløb at tilbagebetale",
    totalCost: "Samlet pris inkl. udbetaling",
    yearByYear: "År for år",
    colYear: "År",
    colPayments: "Ydelser (kr.)",
    colSavings: "Besparelse (kr.)",
    colCumulative: "Akkumuleret (kr.)*",
    cumulativeNote: "* Akkumuleret netto: besparelser minus ydelser og udbetaling.",
  },

  // Grid services via aggregator (opt-in per tenant: `grid_services_offered`)
  gridServices: {
    legend: "Netydelser (valgfrit)",
    optIn: "Tilmeld netydelser (aggregator)",
    explain:
      "En aggregator kan samle mange hjemmebatterier og sælge dem som reserve til Energinet (fx FCR-D), og du får en andel af betalingen. Til gengæld reserveres en del af batteriets effekt og opladning, så det sparer lidt mindre på din elregning. Indtægten er meget usikker, og priserne har været faldende — vi viser den som et separat interval, der ikke indregnes i batteriets besparelse og tilbagebetalingstid.",
    title: "Netydelser via aggregator (scenarie)",
    warning: (verified: boolean) =>
      `Scenarie med stor usikkerhed. Priserne på netydelser svinger kraftigt og er faldet, efterhånden som flere batterier byder ind${verified ? "" : "; beregningen bygger på syntetiske antagelser (ikke verificeret)"}. Beløbet er ikke garanteret og indgår ikke i besparelsen ovenfor.`,
    netAvg: (years: number) => `Netto ekstra pr. år med netydelser (gns. over ${years} år)`,
    reservation: (
      label: string,
      reservedKw: string,
      powerKw: string,
      bandLow: string,
      bandHigh: string,
      hhKw: string,
      hhKwh: string,
    ) =>
      `${label}: ${reservedKw} af ${powerKw} kW og opladningsniveauet ${bandLow}–${bandHigh} % reserveres til aggregatoren; din styring bruger resten (${hhKw} kW, ${hhKwh} kWh).`,
    payoutYear1: (ownerPct: string) => `Udbetaling fra aggregator, år 1 (${ownerPct} % til dig)`,
    payoutAvg: "Udbetaling, gns. pr. år med faldende priser",
    lostSavings: "− Mistet besparelse på elregningen (gns. pr. år)",
    wear: "− Ekstra slid på batteriet (pr. år)",
    netTotal: "= Netto ekstra pr. år",
    signedRange: (low: string, high: string) => `${low} til ${high} kr./år`,
  },

  // Battery size comparison (opt-in per tenant: `size_comparison`)
  sizeCompare: {
    heading: "Hvad hvis du vælger mindre eller større?",
    ariaLabel: "Sammenligning af batteristørrelser",
    joinAnd: " og ",
    intro: (selected: string, others: string) =>
      `Se ${selected} side om side med ${others} beregnet for din husstand.`,
    load: "Sammenlign batteristørrelser",
    loading: "Beregner…",
    recommended: "Anbefalet",
    yourChoice: "Dit valg",
    caption: (count: number, selected: string, label: string) =>
      `Sammenligning af ${count} batteristørrelser med prisoptimeret styring. ${selected} er markeret som ${label.toLowerCase()}.`,
    metricCapacity: "Kapacitet / effekt",
    metricPrice: "Pris installeret",
    metricSavings: "Besparelse pr. år",
    metricPayback: "Tilbage­betalingstid",
    metricNpv: "Nutidsværdi (NPV)",
    upgradeTitle: "Merværdi ved at opgradere",
    footnote:
      "Besparelser over levetiden er summen af de årlige besparelser (ikke tilbagediskonteret). Nutidsværdien tager højde for renten.",
    amount: (n: string) => `${n} kr.`,
    costMore: (amount: string) => `koster ${amount}`,
    costLess: (amount: string) => `koster ${amount} mindre`,
    costSame: "koster det samme",
    savesNone: "giver ingen ekstra besparelse over levetiden",
    savesApprox: (amount: string) => `sparer ca. ${amount} over levetiden`,
    savesUpTo: (amount: string) => `sparer op til ${amount} over levetiden`,
    savesRange: (low: string, high: string) => `sparer ${low}–${high} kr. over levetiden`,
    sentence: (kwh: string, cost: string, saves: string) => `De ekstra ${kwh} ${cost} og ${saves}.`,
    verdict: {
      pays_off: "Merbesparelsen dækker merprisen.",
      maybe: "Merbesparelsen dækker måske merprisen.",
      does_not_pay_off: "Merbesparelsen dækker ikke merprisen.",
    },
  },
  // capacity-tariff hook (CapacityTariffCheckbox / CapacityTariffNote)
  capacityTariff: {
    optIn: "Vis scenarie med effektbetaling",
    tipLabel: "Forklaring: effektbetaling",
    tip:
      "Netselskaberne har drøftet at lade husholdninger betale for deres højeste " +
      "effektforbrug (kW), fx i tidsrummet kl. 17-21. Scenariet er hypotetisk og viser, " +
      "hvor meget batteriet kunne spare ekstra ved at barbere forbrugstoppene.",
    title: "Scenarie med effektbetaling (hypotetisk):",
    saves: (range: string) =>
      `Hvis netselskabet indfører betaling for spidsbelastning, kan batteriet spare yderligere ${range} om året (år 1).`,
    noSavings:
      "Med denne form for effektbetaling giver batteriet ingen ekstra besparelse — den kan tværtimod koste lidt i tabt arbitrage.",
    charges: (without: string, withBattery: string) =>
      `Effektbetaling uden batteri: ${without}/år, med batteri: ${withBattery}/år`,
    lostArbitrage: (amount: string) => `; tabt arbitrage på ${amount} er fratrukket`,
    footer: "Ingen netselskaber opkræver i dag effektbetaling af husholdninger — se forudsætningerne.",
  },
  // meter-data hook (MeterDataUpload / meterData.ts)
  meter: {
    open: "Brug dit eget forbrug fra Eloverblik (valgfrit) →",
    title: "Brug dit eget forbrug fra Eloverblik",
    steps: [
      ["Log ind på ", "eloverblik.dk", " med MitID."],
      ["Vælg ", "Måledata", " og dit målepunkt."],
      ["Vælg de seneste 12 måneder, opløsning “Time”, og download som CSV.", "", ""],
      ["Vælg filen herunder.", "", ""],
    ],
    privacy:
      "Filen læses kun i din browser. Kun selve forbruget pr. time sendes til beregningen " +
      "— ikke målepunkt-id, navn eller adresse.",
    fileLabel: "Vælg CSV-fil fra Eloverblik",
    reading: "Læser filen…",
    excel: "Excel-filer kan ikke læses direkte. Gem filen som CSV og prøv igen.",
    tooLarge: "Filen er for stor. Hent timedata for de seneste 12 måneder.",
    readError: "Filen kunne ikke læses. Kontrollér, at det er en CSV-fil fra Eloverblik.",
    pvNote:
      "Har du allerede solceller, viser Eloverblik kun det, du køber fra nettet. Så kan " +
      "beregningen undervurdere dit egetforbrug og din besparelse.",
    period: "Periode",
    consumption: "Forbrug",
    kwhPerYear: (kwh: string) => `${kwh} kWh/år`,
    missingHours: "Manglende timer",
    replaces: "Dit eget forbrug erstatter husstandstype og årsforbrug i beregningen.",
    remove: "Fjern fil og brug standardprofil",
    monthlyCaption: "Forbrug pr. måned",
    monthlyAria: (list: string) => `Forbrug pr. måned: ${list}`,
    monthNames: [
      "januar", "februar", "marts", "april", "maj", "juni",
      "juli", "august", "september", "oktober", "november", "december",
    ],
    monthLabels: ["J", "F", "M", "A", "M", "J", "J", "A", "S", "O", "N", "D"],
    date: (day: number, month: string, year: number) => `${day}. ${month.slice(0, 3)}. ${year}`,
    hours: (n: number, text: string) => `${text} ${n === 1 ? "time" : "timer"}`,
    errNoValues: "Filen indeholder ingen måleværdier.",
    errNoTimestamp: "Kunne ikke finde en kolonne med dato og tidspunkt.",
    errNoKwh: "Kunne ikke finde en kolonne med forbrug i kWh.",
    errEmpty: "Filen er tom.",
    errNegative: "Filen indeholder negative værdier (produktion?).",
    errResolution: "Ukendt tidsopløsning i filen.",
    errNoValid: "Filen indeholder ingen gyldige måleværdier.",
    errUnreadable: "Mange linjer i filen kunne ikke læses — er det den rigtige fil?",
    errTooManyMissing: (pct: string) =>
      `Der mangler for mange måleværdier (${pct} % af de seneste 12 måneder). Hent timedata for et helt år og prøv igen.`,
    errTooHigh: "Filen indeholder urealistisk høje værdier — er enheden kWh (ikke Wh)?",
    errZero: "Forbruget i filen summerer til 0 kWh.",
    errAnnualTooHigh: "Årsforbruget i filen er urealistisk højt — er enheden kWh?",
    errNoUsable: "Filen indeholder ingen brugbare måleværdier.",
    warnTooLong: "Filen dækker mere end 12 måneder — kun de seneste 12 måneder bruges.",
    warnFilled: (hours: string, pct: string) =>
      `${hours} manglede (${pct} %) og er udfyldt ud fra dit typiske døgnforbrug.`,
    warnMissing: (pct: string, hours: string) =>
      `Bemærk: ${pct} % af måleværdierne mangler (${hours}). De er udfyldt ud fra dit typiske døgnforbrug, men resultatet bliver mere usikkert.`,
    warnDuplicates: (n: string) => `${n} dublerede måleværdier blev ignoreret.`,
  },
  // day-view hook (DayViewSection / DayChart / dayView/caption.ts)
  dayView: {
    locale: "da-DK",
    summary: "Se et døgn med batteriet",
    intro: "Sådan arbejder batteriet kvarter for kvarter på udvalgte dage fra beregningen.",
    tabsLabel: "Vælg dag",
    strategyGroup: "Styring",
    tableToggle: "Vis tallene som tabel",
    tableCaption: (day: string, strategy: string) => `${day}, time for time (${strategy})`,
    colTime: "Tid",
    colPrice: "Pris (kr./kWh)",
    colLoad: "Forbrug (kWh)",
    colPv: "Sol (kWh)",
    colCharge: "Lader (kWh)",
    colDischarge: "Aflader (kWh)",
    colSoc: "Ladetilstand",
    noteSuffix:
      "Pris er den samlede købspris inkl. nettarif, afgifter og moms. Ladetilstand er i procent af batteriets brugbare kapacitet.",
    legendLoad: "Forbrug",
    legendPv: "Solceller",
    legendCharge: "Lader (ned)",
    legendDischarge: "Aflader (op)",
    legendPrice: "Pris (højre akse)",
    chartAria: (day: string) =>
      `Diagram over ${day.toLowerCase()} kvarter for kvarter. Brug piletasterne for at se værdierne.`,
    priceUnit: "kr./kWh",
    socTitle: "Batteriets ladetilstand",
    tipPrice: "Pris",
    tipLoad: "Forbrug",
    tipPv: "Solceller",
    tipCharge: "Lader",
    tipDischarge: "Aflader",
    tipBattery: "Batteri",
    tipIdle: "hviler",
    tipSoc: "Ladetilstand",
    at: (time: string) => `kl. ${time}`,
    tapHint: "Tryk på diagrammet for at se værdierne.",
    price: (value: string) => `${value} kr./kWh`,
    windows: (ranges: string) => `kl. ${ranges}`,
    joinAnd: " og ",
    idleNoSurplus:
      "Batteriet står stille denne dag: der er intet solcelleoverskud at gemme, og prisforskellen er for lille til, at det betaler sig at lade fra nettet.",
    idleFull:
      "Batteriet står stille denne dag, fordi det allerede er fuldt eller styringen vurderer, at det ikke betaler sig.",
    chargePv: (w: string) => `Batteriet lader fra solcellerne ${w}`,
    chargeGrid: (w: string, price: string) =>
      `Batteriet lader fra nettet ${w}, hvor strømmen koster ${price},`,
    chargeMixed: (w: string) => `Batteriet lader fra solcellerne og nettet ${w}`,
    chargeLittle: "Batteriet lader næsten ikke denne dag,",
    useAfterCharge: (w: string, price: string) => `og bruger strømmen ${w}, hvor prisen er ${price}.`,
    useOnly: (w: string, price: string) =>
      `men bruger den gemte strøm ${w}, hvor prisen er ${price}.`,
    keeps: "og gemmer strømmen til senere.",
  },
  flexAlt: {
    summary: "Billigere alternativer",
    colAlternative: "Alternativ",
    colSavings: "Besparelse pr. år",
    colCost: "Udgift",
    colPayback: "Tilbagebetaling",
    immediately: "Straks (ingen udgift)",
    notRelevant: (notes: string) => `Ikke relevant for dig: ${notes}`,
  },
};

export type Dict = typeof da;

const en: Dict = {
  languageLabel: "Language",
  languageNames: { da: "Dansk", en: "English" },

  title: "Battery calculator",
  subtitle: "Calculate your savings with a home battery",
  loadingTenant: "Loading…",
  simulating: "Simulating a full year, quarter-hour by quarter-hour…",
  retry: "Try again",
  unknownBattery: "Unknown battery model",
  unknownPv: "Unknown solar PV system",
  apiErrors: {
    what: {
      catalog: "The calculator could not be loaded",
      simulate: "The calculation failed",
      lead: "Your details could not be sent",
    },
    notFound: (what) => `${what}: the calculator is not set up for this page (error 404).`,
    invalid: (what, status) =>
      `${what}: the service could not use the details entered. Correct your inputs and try again (error ${status}).`,
    rateLimited: (what) => `${what}: too many requests right now. Wait a moment and try again.`,
    server: (what, status) =>
      `${what}: an error occurred in the calculation service. Try again shortly (error ${status}).`,
    other: (what, status) => `${what} (error ${status}).`,
    timeout: (what) => `${what}: the calculation service did not respond in time. Try again shortly.`,
    network: (what) =>
      `${what}: could not reach the calculation service. Check your internet connection and try again.`,
  },

  approx: "approx.",
  yearsUnit: "years",
  orMore: "or more",
  perYear: "/year",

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

  editInput: "Edit inputs",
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
  secSources: "Where do the savings come from? (DKK, year 1)",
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
  consumptionText: (kwh, profile) => `${kwh} kWh/year (${profile})`,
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

  pct: (value) => `${value}%`,
  overYears: (n) => `over ${n} years`,
  important: "Important:",
  optional: "(optional)",
  profiles: {
    base: "standard household",
    base_ev: "household with electric car",
    base_hp: "household with heat pump",
    base_ev_hp: "household with electric car and heat pump",
  },
  taxScenarios: {
    low_2026_27: "Reduced electricity tax 2026–27, then full rate",
    normalized_post_2027: "Full electricity tax in all years",
  },

  calculating: "Calculating…",
  resultAnnouncement: (battery, savings, payback) =>
    `Result ready for ${battery}: savings ${savings}, payback time ${payback}.`,
  progressLabel: "Calculations completed",
  progress: (done, total) => `${done} of ${total} combinations calculated`,
  slow: "This is taking a little longer than usual — we are still calculating. There is no need to reload the page.",
  backToInput: "Back to inputs",

  errPostcodeMissing: "Enter your postcode (4 digits).",
  errPostcodeShort: "The postcode must have 4 digits.",
  errPostcodeUnknown:
    "Unknown postcode. The calculator covers Danish postcodes (not the Faroe Islands or Greenland).",
  errKwh: "Enter an annual consumption between 1 and 99,999 kWh.",
  errKwp: "Enter a system size between 0.1 and 50 kWp.",
  errPrice: "The price must be greater than DKK 0.",

  siteApproxNote: (dso, tariff) =>
    `Your grid company (${dso}) is not yet included in the calculator – we use the tariffs of ${tariff} as an approximation.`,
  dso: "Grid company",
  dsoTipLabel: "Explanation: grid company",
  dsoTip:
    "The grid company is guessed from your postcode and may be wrong near the borders between grid areas. You can find your grid company on your electricity bill.",
  dsoFromPostcode: (name) => `From postcode (${name})`,
  dsoApproximatedSuffix: "(approximated)",
  dsoApproximatedWith: (dso, tariff) => `${dso} (tariffs approximated with ${tariff})`,

  evCharging: "Electric car charging",
  evChargingTipLabel: "Explanation: electric car charging",
  evChargingTip:
    "When does the car usually charge? If it charges when you get home, consumption rises in the expensive evening hours, when the battery has the most to cover. Smart night charging moves charging to the cheap night hours.",
  evChargingOptions: {
    evening: "In the evening on arrival home (approx. 17:00–22:00)",
    night: "Smart night charging (cheap night hours)",
  },
  evChargingEcho: {
    evening: "electric car: charging on arrival home",
    night: "electric car: smart night charging",
  },

  resultHeading: (battery) => `Your result with ${battery}`,
  recommendedSuffix: (label) => `${label} (recommended)`,

  leadPhoneOrEmail: "Fill in phone or email (or both).",
  leadNeedContact: "Enter a phone number or email so we can contact you.",
  leadPhoneInvalid: "The phone number must have at least 8 digits.",
  leadEmailInvalid: "The email address does not look right (e.g. name@mail.com).",

  chartSummaryLead: "Bar chart of the savings in year 1.",
  chartSummaryRow: (name, self, tariff, arbitrage) =>
    `${name}: self-consumption ${self}, tariff savings ${tariff}, arbitrage ${arbitrage}.`,

  puWith: "With price uncertainty:",
  puWhy: "Why?",
  puNeverWithin: (n) => `does not pay back within ${n} years`,
  puToMoreThan: (low, n) => `${low} years to more than ${n} years`,
  puNpvRange: (low, high) => `${low} to ${high}`,

  sensTitle: "Sensitivity: what if prices turn out differently?",
  sensLead: (n) =>
    `Electricity prices and tariffs are not known for the next ${n} years. Here one assumption is changed at a time, and we show how much the net present value (price-optimised control) moves. The longest bar is the largest uncertainty.`,
  sensSummaryPayback: "Overall, with price uncertainty: payback",
  sensSummaryNpv: "net present value",
  sensLower: "Lower than the main calculation",
  sensHigher: "Higher than the main calculation",
  sensSwing: (amount) => `range ${amount}`,
  sensBase: "Main calculation",
  sensBaseLine: (amount) => `Solid vertical line: the main calculation (${amount}).`,
  sensZeroLine: (zero) => `Dashed line: ${zero} (the battery just pays for itself).`,
  sensAssumptionsTitle: "Sensitivity analysis and price uncertainty",

  lifeTitle: "Battery lifetime",
  lifeLead: (calPct, thresholdPct) =>
    `A battery loses capacity in two ways: with age (${calPct} per year) and every time it is charged and discharged. Price-optimised control uses the battery more and therefore wears it faster. ${thresholdPct} capacity is typically the limit in the manufacturer's warranty; the calculation continues with the lower capacity.`,
  lifeThreshold: (value) => `${value}% limit`,
  lifeChartLabel: (summary) => `Battery capacity over time. ${summary}.`,
  lifeSummary: (label, pct, n) => `${label}: from 100% to ${pct} after ${n} years`,
  lifeSummaryEol: (pct, year) => `, reaches ${pct} in year ${year}`,
  lifeStart: "start",
  lifeAfterYear: (i) => `after year ${i}`,
  lifeCyclesTitle: "Charge cycles per year",
  lifeCycles: (year1, avg) => `approx. ${year1} full cycles in year 1, ${avg} on average`,
  lifeRemainingTitle: (n) => `Remaining capacity after ${n} years`,
  lifeRemaining: (pct, kwh, capacity) => `${pct} (approx. ${kwh} of ${capacity} kWh)`,
  lifeEolTitle: (pct) => `Reaches ${pct} capacity`,
  lifeEolYear: (year) => `in year ${year}`,
  lifeEolNotWithin: (n) => `not within ${n} years`,
  lifeWarrantyTitle: "Share of the cycle warranty used",
  lifeWarranty: (total, cycleLife, pct) => `${total} of ${cycleLife} cycles (${pct})`,
  lifeWarrantyExceeded: "more than the manufacturer specifies",
  lifeLossSplit: (total, calendar, cycles) =>
    `Total capacity loss ${total} percentage points: ${calendar} from age and ${cycles} from use`,
  lifeAge: "age",
  lifeUse: "use",
  lifeFloorNote: (pct) =>
    `The calculation keeps the capacity at no less than ${pct}; in practice the battery would probably be replaced before then.`,

  share: {
    saveReport: "Save / print report",
    copyLink: "Copy link to the result",
    copied: "The link has been copied. It stores your inputs — not your contact details.",
    copyManually: "Copy the link below:",
    dialogLabel: "Printable report",
    pdfHint: "Choose “Save as PDF” in the print dialog to save the report.",
    print: "Print / save as PDF",
    close: "Close",
  },

  report: {
    ariaLabel: "Report",
    prepared: "Prepared",
    title: "Home battery calculation",
    lead: (pkg, year) =>
      `Indicative calculation of savings and payback time for ${pkg}, simulated quarter-hour by quarter-hour over a full year with historical electricity prices (reference year ${year}).`,
    note: "Note:",
    overview: "Result at a glance",
    packageChosen: "Selected package",
    packageRecommended: "Recommended package",
    packageName: (battery, kwp) => `${battery} + ${kwp} kWp solar PV`,
    kpiSavings: "Savings, price-optimised control (avg.)",
    kpiPayback: "Payback time (battery)",
    kpiNpv: (n) => `Net present value after ${n} years`,
    batteryPrice: "Battery, installed price",
    expectedLifetime: "Expected lifetime",
    pvPrice: "Solar PV, installed price",
    packagePrice: "Total price (package)",
    packageSavings: "Total savings (avg.)",
    packagePayback: "Total payback time",
    packageNpv: "Total net present value",
    areaAndDso: "Price area and grid company",
    household: "Household",
    annualConsumption: "Annual consumption",
    yes: "Yes",
    no: "No",
    pvYesRecommended: "Yes · size recommended by the calculator",
    batteryChoice: "Battery choice",
    batteryRecommended: "Size recommended by the calculator (best economics)",
    batteryChosen: "Chosen by you",
    billWithout: "Electricity bill without battery (year 1)",
    billWith: "Electricity bill with battery (year 1)",
    ofWhichSelf: "Of which self-consumption",
    ofWhichTariff: "Of which tariff savings",
    ofWhichArbitrage: "Of which arbitrage",
    intervalNote:
      "The intervals range from a cautious estimate of price-optimised control to the theoretical upper bound with perfect price knowledge.",
    pvAlone: "Solar PV alone",
    footer: (name, date, year, version) =>
      `${name} · prepared ${date} · reference year ${year} · engine v${version}`,
  },

  gdpr: {
    consent: (name) =>
      `I consent to ${name}, as data controller, processing my name, my contact details and my calculation in order to contact me about a quote.`,
    readMoreIn: "Read more in the",
    privacyPolicy: "privacy policy",
    withdrawNote: (name) =>
      `Consent is voluntary and can be withdrawn at any time by contacting ${name}.`,
    consentRequired: "Tick the box to give your consent before sending.",
  },

  financing: {
    title: "Financing",
    toggle: "Show example with a loan",
    intro: (withPv, partner) =>
      `See the monthly cost if the system ${withPv ? "(solar PV + battery) " : ""}is financed with a loan${partner ? ` via ${partner}` : ""}.`,
    downPayment: "Down payment (DKK)",
    term: "Term",
    termYears: (n) => `${n} years`,
    rate: "Interest rate (% p.a.)",
    calculate: "Calculate",
    calculating: "Calculating…",
    calculatingFinancing: "Calculating financing…",
    errDown: "Enter a down payment of DKK 0 or more.",
    errDownTooHigh: (price) => `The down payment must be less than the price (${price}).`,
    errRate: (max) => `Enter an interest rate between 0 and ${max} %.`,
    failed: (msg) => `The calculation failed: ${msg}`,
    rangeTo: "to",
    summaryPayment: "Monthly payment",
    summarySavings: "expected monthly savings",
    savingsNote: (horizon, year1) =>
      `Savings are the average over the battery's lifetime (${horizon} years). Year 1: ${year1} per month.`,
    netYear1: "Net per month in year 1",
    breakEven: "Paid back (with loan)",
    npv: "Net present value with loan",
    notWithin: (n) => `Not within ${n} years`,
    yearN: (n) => `Year ${n}`,
    yearRange: (lo, hi) => `Year ${lo}–${hi}`,
    yearOrLater: (n) => `Year ${n} or later`,
    exampleTitle: "Illustrative example – not a credit offer",
    price: "System price",
    down: "Down payment",
    loan: "Loan amount",
    termLabel: "Term",
    months: (n) => `${n} months`,
    fixedRate: "Fixed borrowing rate",
    perAnnum: "p.a.",
    fee: "Establishment fee",
    aaop: "APR",
    creditCost: "Total cost of credit",
    repayable: "Total amount repayable",
    totalCost: "Total price incl. down payment",
    yearByYear: "Year by year",
    colYear: "Year",
    colPayments: "Payments (DKK)",
    colSavings: "Savings (DKK)",
    colCumulative: "Cumulative (DKK)*",
    cumulativeNote: "* Cumulative net: savings minus payments and down payment.",
  },

  gridServices: {
    legend: "Grid services (optional)",
    optIn: "Sign up for grid services (aggregator)",
    explain:
      "An aggregator can pool many home batteries and sell them as reserve capacity to Energinet (e.g. FCR-D), and you receive a share of the payment. In return, part of the battery's power and charge is reserved, so it saves a little less on your electricity bill. The revenue is very uncertain and prices have been falling — we show it as a separate interval that is not included in the battery's savings and payback time.",
    title: "Grid services via an aggregator (scenario)",
    warning: (verified) =>
      `Scenario with high uncertainty. Prices for grid services fluctuate strongly and have fallen as more batteries bid in${verified ? "" : "; the calculation is based on synthetic assumptions (not verified)"}. The amount is not guaranteed and is not included in the savings above.`,
    netAvg: (years) => `Net extra per year with grid services (average over ${years} years)`,
    reservation: (label, reservedKw, powerKw, bandLow, bandHigh, hhKw, hhKwh) =>
      `${label}: ${reservedKw} of ${powerKw} kW and the charge level ${bandLow}–${bandHigh} % are reserved for the aggregator; your control uses the rest (${hhKw} kW, ${hhKwh} kWh).`,
    payoutYear1: (ownerPct) => `Payout from the aggregator, year 1 (${ownerPct} % to you)`,
    payoutAvg: "Payout, average per year with falling prices",
    lostSavings: "− Lost savings on the electricity bill (average per year)",
    wear: "− Extra battery wear (per year)",
    netTotal: "= Net extra per year",
    signedRange: (low, high) => `DKK ${low} to ${high}/year`,
  },

  sizeCompare: {
    heading: "What if you choose smaller or larger?",
    ariaLabel: "Comparison of battery sizes",
    joinAnd: " and ",
    intro: (selected, others) =>
      `See ${selected} side by side with ${others}, calculated for your household.`,
    load: "Compare battery sizes",
    loading: "Calculating…",
    recommended: "Recommended",
    yourChoice: "Your choice",
    caption: (count, selected, label) =>
      `Comparison of ${count} battery sizes with price-optimised control. ${selected} is marked as ${label.toLowerCase()}.`,
    metricCapacity: "Capacity / power",
    metricPrice: "Installed price",
    metricSavings: "Savings per year",
    metricPayback: "Payback time",
    metricNpv: "Net present value (NPV)",
    upgradeTitle: "Added value of upgrading",
    footnote:
      "Lifetime savings are the sum of the annual savings (not discounted). The net present value takes the interest rate into account.",
    amount: (n) => `DKK ${n}`,
    costMore: (amount) => `cost ${amount}`,
    costLess: (amount) => `cost ${amount} less`,
    costSame: "cost the same",
    savesNone: "give no extra savings over the lifetime",
    savesApprox: (amount) => `save approx. ${amount} over the lifetime`,
    savesUpTo: (amount) => `save up to ${amount} over the lifetime`,
    savesRange: (low, high) => `save DKK ${low}–${high} over the lifetime`,
    sentence: (kwh, cost, saves) => `The extra ${kwh} ${cost} and ${saves}.`,
    verdict: {
      pays_off: "The extra savings cover the extra price.",
      maybe: "The extra savings may cover the extra price.",
      does_not_pay_off: "The extra savings do not cover the extra price.",
    },
  },
  // capacity-tariff hook (CapacityTariffCheckbox / CapacityTariffNote)
  capacityTariff: {
    optIn: "Show a scenario with a capacity tariff",
    tipLabel: "Explanation: capacity tariff",
    tip:
      "Grid companies have discussed charging households for their highest power " +
      "demand (kW), e.g. between 17:00 and 21:00. The scenario is hypothetical and shows " +
      "how much extra the battery could save by shaving the consumption peaks.",
    title: "Scenario with a capacity tariff (hypothetical):",
    saves: (range: string) =>
      `If the grid company introduces a charge for peak demand, the battery could save an additional ${range} per year (year 1).`,
    noSavings:
      "With this kind of capacity tariff the battery gives no extra savings — it may even cost a little in lost arbitrage.",
    charges: (without: string, withBattery: string) =>
      `Capacity charge without battery: ${without}/year, with battery: ${withBattery}/year`,
    lostArbitrage: (amount: string) => `; lost arbitrage of ${amount} has been deducted`,
    footer: "No grid company charges households a capacity tariff today — see the assumptions.",
  },
  // meter-data hook (MeterDataUpload / meterData.ts)
  meter: {
    open: "Use your own consumption from Eloverblik (optional) →",
    title: "Use your own consumption from Eloverblik",
    steps: [
      ["Log in to ", "eloverblik.dk", " with MitID."],
      ["Choose ", "Meter data", " and your metering point."],
      ["Choose the last 12 months, resolution “Time” (hour), and download as CSV.", "", ""],
      ["Select the file below.", "", ""],
    ],
    privacy:
      "The file is only read in your browser. Only the consumption per hour is sent to the " +
      "calculation — not the metering point ID, name or address.",
    fileLabel: "Select a CSV file from Eloverblik",
    reading: "Reading the file…",
    excel: "Excel files cannot be read directly. Save the file as CSV and try again.",
    tooLarge: "The file is too large. Download hourly data for the last 12 months.",
    readError: "The file could not be read. Check that it is a CSV file from Eloverblik.",
    pvNote:
      "If you already have solar panels, Eloverblik only shows what you buy from the grid. " +
      "The calculation may then underestimate your self-consumption and your savings.",
    period: "Period",
    consumption: "Consumption",
    kwhPerYear: (kwh: string) => `${kwh} kWh/year`,
    missingHours: "Missing hours",
    replaces: "Your own consumption replaces household type and annual consumption in the calculation.",
    remove: "Remove file and use the standard profile",
    monthlyCaption: "Consumption per month",
    monthlyAria: (list: string) => `Consumption per month: ${list}`,
    monthNames: [
      "January", "February", "March", "April", "May", "June",
      "July", "August", "September", "October", "November", "December",
    ],
    monthLabels: ["J", "F", "M", "A", "M", "J", "J", "A", "S", "O", "N", "D"],
    date: (day: number, month: string, year: number) => `${day} ${month.slice(0, 3)} ${year}`,
    hours: (n: number, text: string) => `${text} ${n === 1 ? "hour" : "hours"}`,
    errNoValues: "The file contains no meter readings.",
    errNoTimestamp: "Could not find a column with date and time.",
    errNoKwh: "Could not find a column with consumption in kWh.",
    errEmpty: "The file is empty.",
    errNegative: "The file contains negative values (production?).",
    errResolution: "Unknown time resolution in the file.",
    errNoValid: "The file contains no valid meter readings.",
    errUnreadable: "Many lines in the file could not be read — is it the right file?",
    errTooManyMissing: (pct: string) =>
      `Too many meter readings are missing (${pct} % of the last 12 months). Download hourly data for a full year and try again.`,
    errTooHigh: "The file contains unrealistically high values — is the unit kWh (not Wh)?",
    errZero: "The consumption in the file sums to 0 kWh.",
    errAnnualTooHigh: "The annual consumption in the file is unrealistically high — is the unit kWh?",
    errNoUsable: "The file contains no usable meter readings.",
    warnTooLong: "The file covers more than 12 months — only the last 12 months are used.",
    warnFilled: (hours: string, pct: string) =>
      `${hours} were missing (${pct} %) and have been filled in from your typical daily consumption.`,
    warnMissing: (pct: string, hours: string) =>
      `Note: ${pct} % of the meter readings are missing (${hours}). They have been filled in from your typical daily consumption, but the result is less certain.`,
    warnDuplicates: (n: string) => `${n} duplicate meter readings were ignored.`,
  },
  // day-view hook (DayViewSection / DayChart / dayView/caption.ts)
  dayView: {
    locale: "en-GB",
    summary: "See a day with the battery",
    intro: "How the battery works quarter-hour by quarter-hour on selected days from the calculation.",
    tabsLabel: "Choose day",
    strategyGroup: "Control",
    tableToggle: "Show the figures as a table",
    tableCaption: (day: string, strategy: string) => `${day}, hour by hour (${strategy})`,
    colTime: "Time",
    colPrice: "Price (DKK/kWh)",
    colLoad: "Consumption (kWh)",
    colPv: "Solar (kWh)",
    colCharge: "Charging (kWh)",
    colDischarge: "Discharging (kWh)",
    colSoc: "State of charge",
    noteSuffix:
      "The price is the total purchase price incl. grid tariff, taxes and VAT. State of charge is a percentage of the battery's usable capacity.",
    legendLoad: "Consumption",
    legendPv: "Solar panels",
    legendCharge: "Charging (down)",
    legendDischarge: "Discharging (up)",
    legendPrice: "Price (right axis)",
    chartAria: (day: string) =>
      `Chart of a ${day.toLowerCase()}, quarter-hour by quarter-hour. Use the arrow keys to see the values.`,
    priceUnit: "DKK/kWh",
    socTitle: "Battery state of charge",
    tipPrice: "Price",
    tipLoad: "Consumption",
    tipPv: "Solar panels",
    tipCharge: "Charging",
    tipDischarge: "Discharging",
    tipBattery: "Battery",
    tipIdle: "idle",
    tipSoc: "State of charge",
    at: (time: string) => `at ${time}`,
    tapHint: "Tap the chart to see the values.",
    price: (value: string) => `DKK ${value}/kWh`,
    windows: (ranges: string) => `at ${ranges}`,
    joinAnd: " and ",
    idleNoSurplus:
      "The battery is idle on this day: there is no solar surplus to store, and the price difference is too small for charging from the grid to pay off.",
    idleFull:
      "The battery is idle on this day because it is already full or the control judges that it does not pay off.",
    chargePv: (w: string) => `The battery charges from the solar panels ${w}`,
    chargeGrid: (w: string, price: string) =>
      `The battery charges from the grid ${w}, when electricity costs ${price},`,
    chargeMixed: (w: string) => `The battery charges from the solar panels and the grid ${w}`,
    chargeLittle: "The battery hardly charges on this day,",
    useAfterCharge: (w: string, price: string) => `and uses the power ${w}, when the price is ${price}.`,
    useOnly: (w: string, price: string) =>
      `but uses the stored power ${w}, when the price is ${price}.`,
    keeps: "and keeps the power for later.",
  },
  flexAlt: {
    summary: "Cheaper alternatives",
    colAlternative: "Alternative",
    colSavings: "Savings per year",
    colCost: "Cost",
    colPayback: "Payback",
    immediately: "Immediately (no cost)",
    notRelevant: (notes) => `Not relevant for you: ${notes}`,
  },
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
