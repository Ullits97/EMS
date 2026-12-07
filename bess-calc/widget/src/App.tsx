import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useFunnelAnalytics } from "./analytics"; // observability hook
import { gridServicesRequest } from "./gridServices"; // grid-services hook
import { capacityTariffAvailable, withCapacityTariff } from "./capacityTariff"; // capacity-tariff hook
import { withMeterSeries, withoutMeterSeries } from "./meterRequest"; // meter-data hook
import { withDaySamples } from "./dayView/types"; // day-view hook
import { ApiClient, errorMessage } from "./api";
import { InputStep, type InputValues } from "./components/InputStep";
import { InstallerArea, InstallerLink, useInstallerMode } from "./components/InstallerArea"; // advanced-mode hook
import { withOptimal } from "./optimal"; // optimal-dispatch hook
import { ResultStep } from "./components/ResultStep";
import { SizeComparison } from "./components/SizeComparison"; // size-comparison hook
import { dkkPerYearInterval, paybackYearsText, setFormatLanguage } from "./format";
import { DICTS, LangContext, isLang, type Dict, type Lang } from "./i18n";
import { resolveSite } from "./postcode";
import { decodeShareHash, fitToCatalog } from "./shareLink";
import type {
  BatterySpec,
  PVProduct,
  PVSpec,
  SimulationRequest,
  SimulationResult,
  TenantCatalog,
} from "./types";

interface Props {
  tenantId: string;
  apiBase: string;
  lang?: Lang; // from data-lang on the embed div; wins over the tenant default
}

type Alternative = { product: BatterySpec; result: SimulationResult };
type PvAlternative = { product: PVProduct; result: SimulationResult };

type Phase =
  | { step: "input" }
  | { step: "loading"; done: number; total: number }
  | {
      step: "result";
      result: SimulationResult;
      battery: BatterySpec;
      alternatives: Alternative[] | null;
      pvAlternatives: PvAlternative[] | null;
    }
  | { step: "error"; error: unknown };

function buildRequest(
  values: InputValues,
  battery: BatterySpec,
  pv: PVSpec | null,
): SimulationRequest {
  const site = resolveSite(values.postcode, values.dsoOverride)!;
  return {
    battery,
    pv,
    consumption: withMeterSeries(
      // meter-data hook: own series (if uploaded) replaces the synthetic profile
      {
        annual_kwh: values.annualKwh,
        profile: values.profile,
        ...(values.profile.includes("ev") ? { ev_charging: values.evCharging } : {}),
      },
      values.meterSeries,
    ),
    site: {
      price_area: site.price_area,
      dso: site.dso,
      ...(site.approximated ? { dso_display_name: site.dsoName } : {}),
    },
    scenario: { tax_scenario: "low_2026_27" },
  };
}

interface PvCandidate {
  product: PVProduct | null;
  spec: PVSpec | null;
}

function batteryCandidates(values: InputValues, catalog: TenantCatalog, t: Dict): BatterySpec[] {
  if (values.batteryName === "auto") return catalog.products;
  const catalogBattery = catalog.products.find((p) => p.name === values.batteryName);
  if (!catalogBattery) throw new Error(t.unknownBattery);
  return [
    values.batteryPriceDkk != null
      ? { ...catalogBattery, price_dkk_installed: values.batteryPriceDkk }
      : catalogBattery,
  ];
}

// values.pvName is undefined in the free-form fallback mode (no PV catalog
// configured for this tenant), "auto" to sweep the whole PV catalog, or a
// specific catalog product name — mirrors batteryCandidates above.
function pvCandidates(values: InputValues, catalog: TenantCatalog, t: Dict): PvCandidate[] {
  if (!values.hasPv) return [{ product: null, spec: null }];

  if (values.pvName == null) {
    return [
      {
        product: null,
        spec: {
          kwp: values.pvKwp,
          orientation: values.pvOrientation,
          tilt_deg: 35,
          price_dkk_installed: values.pvPriceDkk ?? null,
        },
      },
    ];
  }

  if (values.pvName === "auto") {
    return catalog.pv_products.map((product) => ({
      product,
      spec: {
        kwp: product.kwp,
        orientation: values.pvOrientation,
        tilt_deg: 35,
        price_dkk_installed: product.price_dkk_installed,
      },
    }));
  }

  const product = catalog.pv_products.find((p) => p.name === values.pvName);
  if (!product) throw new Error(t.unknownPv);
  return [
    {
      product,
      spec: {
        kwp: product.kwp,
        orientation: values.pvOrientation,
        tilt_deg: 35,
        price_dkk_installed: values.pvPriceDkk ?? product.price_dkk_installed,
      },
    },
  ];
}

// Ranks a combination by the combined PV+battery investment when a priced
// PV is part of it, else falls back to the battery-only NPV (unchanged
// behavior when there's no priced PV in the picture).
function metric(result: SimulationResult): number {
  return result.package_economics?.npv_dkk ?? result.strategies.price_optimized.npv_dkk;
}

const SLOW_AFTER_MS = 8000;

function resultAnnouncement(result: SimulationResult, battery: BatterySpec, t: Dict): string {
  const s = result.strategies.price_optimized;
  const savings = dkkPerYearInterval(s.annual_savings_dkk_low, s.annual_savings_dkk_high);
  const payback = paybackYearsText(
    s.payback_years_low,
    s.payback_years_high,
    t.overYears(battery.lifetime_years),
  );
  return t.resultAnnouncement(battery.name, savings, payback);
}

export function App({ tenantId, apiBase, lang: embedLang }: Props) {
  const client = useMemo(() => new ApiClient(apiBase, tenantId), [apiBase, tenantId]);
  const [catalog, setCatalog] = useState<TenantCatalog | null>(null);
  const [catalogError, setCatalogError] = useState<unknown>(null);
  const [phase, setPhase] = useState<Phase>({ step: "input" });
  const [slow, setSlow] = useState(false);
  const [announcement, setAnnouncement] = useState("");
  const rootRef = useRef<HTMLDivElement>(null);
  const focusPending = useRef(false);
  // Last submitted inputs: prefill the form on "Ret indtastning" and feed
  // the share link / report. Never contains contact details.
  const [lastValues, setLastValues] = useState<InputValues | null>(null);
  const restoredFromHash = useRef(false);
  // Bumped when inputs are restored from a share link, so the (kept-mounted)
  // input form remounts with those values.
  const [formKey, setFormKey] = useState(0);
  const [langChoice, setLangChoice] = useState<Lang | undefined>(embedLang);
  const funnel = useFunnelAnalytics(apiBase, tenantId, catalog, phase.step); // observability hook

  // data-lang (or the user's toggle) > tenant default_language > "da".
  const tenantLang = catalog?.default_language;
  const lang: Lang = langChoice ?? (isLang(tenantLang) ? tenantLang : "da");
  setFormatLanguage(lang);
  const t = DICTS[lang];
  const installer = useInstallerMode(apiBase, tenantId, lang); // advanced-mode hook
  const toggleLangs = (catalog?.languages ?? []).filter(isLang);

  const loadCatalog = useCallback(() => {
    setCatalogError(null);
    client
      .catalog()
      .then(setCatalog)
      .catch((err: unknown) => setCatalogError(err));
  }, [client]);

  useEffect(loadCatalog, [loadCatalog]);

  useEffect(() => {
    if (phase.step !== "loading") {
      setSlow(false);
      return;
    }
    const timer = setTimeout(() => setSlow(true), SLOW_AFTER_MS);
    return () => clearTimeout(timer);
  }, [phase.step]);

  // Move focus to the new step so keyboard and screen-reader users land on
  // the content that replaced the control they just activated.
  useEffect(() => {
    if (!focusPending.current) return;
    const selector = {
      input: "#bc-postcode",
      loading: ".bc-loading",
      result: ".bc-result-heading",
      error: ".bc-error-panel",
    }[phase.step];
    const target = rootRef.current?.querySelector<HTMLElement>(selector);
    if (!target) return;
    focusPending.current = false;
    target.focus({ preventScroll: true });
    const top = rootRef.current!.getBoundingClientRect().top;
    if (top < 0) rootRef.current!.scrollIntoView({ block: "start" });
  }, [phase]);

  function go(next: Phase): void {
    focusPending.current = true;
    setPhase(next);
  }

  // Shared link (#bc_v=1&…): restore the inputs once and recalculate.
  // Bad/old/foreign hashes are ignored silently.
  useEffect(() => {
    if (!catalog || restoredFromHash.current) return;
    restoredFromHash.current = true;
    const decoded = decodeShareHash(window.location.hash);
    const values = decoded ? fitToCatalog(decoded, catalog) : null;
    if (values) {
      setLastValues(values);
      setFormKey((k) => k + 1);
      void onSubmit(values);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [catalog]);

  const brandColor = catalog?.branding.primary_color ?? "#1d7a5f";

  async function onSubmit(values: InputValues, language: Lang = lang): Promise<void> {
    if (!catalog) return;
    setLastValues(values);
    const tl = DICTS[language];
    try {
      const batteries = batteryCandidates(values, catalog, tl);
      const pvs = pvCandidates(values, catalog, tl);
      const combos = batteries.flatMap((battery) => pvs.map((pv) => ({ battery, pv })));

      setAnnouncement(tl.calculating);
      go({ step: "loading", done: 0, total: combos.length });
      const tick = () => setPhase((p) => (p.step === "loading" ? { ...p, done: p.done + 1 } : p));

      // Opt-in scenarios ride only on the shown (detailed) run, never on the
      // sizing sweep: each one adds work to the run.
      const gs = gridServicesRequest(values.gridServices); // grid-services hook
      const flex = catalog.flex_alternatives ? { include_flex_alternatives: true } : {}; // flex-alternatives hook
      const detailedRequest = (battery: BatterySpec, pv: PVSpec | null): SimulationRequest =>
        withDaySamples(
          // day-view hook: sample days only for the shown result
          withCapacityTariff(
            // capacity-tariff hook
            { ...buildRequest(values, battery, pv), ...(gs ? { grid_services: gs } : {}), ...flex },
            catalog,
            values.capacityTariff,
          ),
          catalog,
        );

      // A single combination gets the sensitivity block right away; in a
      // sweep only the shown (best) combination gets it, in one extra run.
      const single = combos.length === 1;
      const runs = await Promise.all(
        combos.map(async (combo) => {
          const result = await withOptimal(client, catalog, single)( // optimal-dispatch hook
            single
              ? detailedRequest(combo.battery, combo.pv.spec)
              : buildRequest(values, combo.battery, combo.pv.spec),
            single,
            language,
          );
          tick();
          return { ...combo, result };
        }),
      );

      if (runs.length === 1) {
        const { battery, result } = runs[0];
        setAnnouncement(resultAnnouncement(result, battery, tl));
        go({ step: "result", result, battery, alternatives: null, pvAlternatives: null });
        return;
      }

      const best = runs.reduce((a, b) => (metric(b.result) > metric(a.result) ? b : a));

      // Two separate 1D comparisons rather than a full N×M grid: each
      // dimension held at the overall winner's choice for the other.
      const alternatives =
        batteries.length > 1
          ? runs
              .filter((r) => r.pv.spec === best.pv.spec)
              .map((r) => ({ product: r.battery, result: r.result }))
          : null;
      const pvAlternatives =
        values.pvName === "auto"
          ? runs
              .filter((r) => r.battery === best.battery)
              .map((r) => ({ product: r.pv.product!, result: r.result }))
          : null;

      // Sensitivity roughly doubles runtime, so only the shown combination
      // gets it (one extra run); fall back to the plain result on failure.
      const detailed = await withOptimal(client, catalog, true)( // optimal-dispatch hook
        detailedRequest(best.battery, best.pv.spec),
        true,
        language,
      ).catch(() => best.result);

      setAnnouncement(resultAnnouncement(detailed, best.battery, tl));
      go({
        step: "result",
        result: detailed,
        battery: best.battery,
        alternatives,
        pvAlternatives,
      });
    } catch (err) {
      setAnnouncement("");
      go({ step: "error", error: err });
    }
  }

  // Engine texts (assumptions, disclaimer, hints, sensitivity) come back in
  // the requested language, so a shown result is recomputed on a switch.
  function switchLanguage(next: Lang): void {
    if (next === lang) return;
    setLangChoice(next);
    setFormatLanguage(next);
    if (phase.step === "result" && lastValues) void onSubmit(lastValues, next);
  }

  return (
    <LangContext.Provider value={lang}>
    <div
      className="bc-root"
      ref={rootRef}
      lang={lang}
      style={{ ["--bc-primary" as string]: brandColor }}
      onFocusCapture={funnel.onFocusCapture} // observability hook
    >
      <header className="bc-header">
        {catalog?.branding.logo_url ? (
          <img
            className="bc-logo"
            src={catalog.branding.logo_url}
            alt={catalog.branding.name}
            onError={(e) => {
              e.currentTarget.style.display = "none";
            }}
          />
        ) : null}
        <div>
          <h2 className="bc-title">{t.title}</h2>
          <p className="bc-subtitle">
            {catalog ? `${catalog.branding.name} · ` : ""}
            {t.subtitle}
          </p>
        </div>
        {toggleLangs.length > 1 ? (
          <div className="bc-lang-toggle" role="group" aria-label={t.languageLabel}>
            {toggleLangs.map((l) => (
              <button
                key={l}
                type="button"
                className="bc-lang-button"
                aria-pressed={l === lang}
                title={t.languageNames[l]}
                disabled={phase.step === "loading"}
                onClick={() => switchLanguage(l)}
              >
                {l.toUpperCase()}
              </button>
            ))}
          </div>
        ) : null}
      </header>
      <InstallerArea installer={installer} catalog={catalog} /* advanced-mode hook */ />

      <div className="bc-sr-only" role="status" aria-live="polite" aria-atomic="true">
        {announcement}
      </div>

      {!catalog && !catalogError ? (
        <div className="bc-loading">
          <div className="bc-spinner" aria-hidden="true" />
          <p>{t.loadingTenant}</p>
        </div>
      ) : null}

      {catalogError ? (
        <div className="bc-error-panel" role="alert">
          <p className="bc-error">{errorMessage(catalogError, t)}</p>
          <button type="button" className="bc-button bc-button--secondary" onClick={loadCatalog}>
            {t.retry}
          </button>
        </div>
      ) : null}

      {catalog ? (
        <div hidden={phase.step !== "input"}>
          <InputStep
            key={formKey}
            products={catalog.products}
            pvProducts={catalog.pv_products}
            initialValues={lastValues}
            onSubmit={(values) => onSubmit(values)}
            gridServicesOffered={catalog.grid_services_offered} // grid-services hook
            showCapacityTariff={capacityTariffAvailable(catalog)} // capacity-tariff hook
            meterDataReferenceYear={
              catalog.meter_data_upload ? catalog.reference_year : undefined // meter-data hook
            }
          />
        </div>
      ) : null}

      {phase.step === "loading" ? (
        <div className="bc-loading" tabIndex={-1} aria-busy="true">
          <div className="bc-spinner" aria-hidden="true" />
          <p>{t.simulating}</p>
          {phase.total > 1 ? (
            <>
              <progress
                className="bc-progress"
                max={phase.total + 1} // usability hook: +1 = detailed run after the sweep, so the bar is not full while it runs
                value={phase.done}
                aria-label={t.progressLabel}
              />
              <p className="bc-hint">{t.progress(phase.done, phase.total)}</p>
            </>
          ) : null}
          {slow ? (
            <p className="bc-hint">{t.slow}</p>
          ) : null}
        </div>
      ) : null}

      {phase.step === "error" ? (
        <div className="bc-error-panel" role="alert" tabIndex={-1}>
          <p className="bc-error">{errorMessage(phase.error, t)}</p>
          <button
            type="button"
            className="bc-button bc-button--secondary"
            onClick={() => go({ step: "input" })}
          >
            {t.backToInput}
          </button>
        </div>
      ) : null}

      {phase.step === "result" && catalog ? (
        <ResultStep
          result={phase.result}
          battery={phase.battery}
          alternatives={phase.alternatives}
          pvAlternatives={phase.pvAlternatives}
          branding={catalog.branding}
          inputValues={lastValues}
          leadsEnabled={catalog.leads_enabled}
          gdpr={catalog.gdpr} // GDPR
          financingOffer={catalog.financing} // financing hook
          onSimulate={(request) => client.simulate(request, false, lang)} // financing hook
          sizeComparison={
            // size-comparison hook (tenant catalog size_comparison: true)
            catalog.size_comparison ? (
              <SizeComparison
                products={catalog.products}
                selected={phase.battery}
                selectedResult={phase.result}
                known={phase.alternatives}
                recommended={phase.alternatives != null}
                simulate={(battery) =>
                  client.simulate(
                    // Same household inputs; opt-in scenarios are not re-run per size.
                    {
                      ...phase.result.input_echo,
                      battery,
                      grid_services: undefined,
                      financing: undefined,
                      capacity_tariff: undefined, // capacity-tariff hook
                      include_day_samples: undefined, // day-view hook
                      include_flex_alternatives: undefined, // flex-alternatives hook
                    },
                    false,
                    lang,
                  )
                }
              />
            ) : undefined
          }
          onSubmitLead={async (contact, consent) => {
            // meter-data hook: the raw per-hour series is never stored with a lead
            const { request, result } = withoutMeterSeries(phase.result);
            await client.submitLead(contact, request, result, consent);
            funnel.track("lead_submitted");
          }}
          onBack={() => {
            setAnnouncement("");
            go({ step: "input" });
          }}
        />
      ) : null}
      <InstallerLink installer={installer} /* advanced-mode hook */ />
    </div>
    </LangContext.Provider>
  );
}
