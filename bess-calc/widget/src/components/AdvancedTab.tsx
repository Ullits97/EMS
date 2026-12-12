import { useEffect, useMemo, useRef, useState } from "react";
import {
  FIELDS,
  SECTIONS,
  buildBaseRequest,
  buildOverrides,
  composedLoad,
  isChanged,
  POSTCODE_ID,
  PV_OWNERSHIP_ID,
  validateAll,
  withPostcode,
  type FieldValue,
  type FormValues,
  type SectionId,
} from "../advanced/fields";
import { InstallerError, simulateAdvanced } from "../advanced/installerApi";
import { contractDisabledNote, contractFieldDisabled, isContractField } from "../advanced/contractFields"; // electricity-contract hook
import {
  makeSeed,
  seedKey,
  seedProduct,
  seededDefaults,
  type OverviewDraft,
  type Seed,
} from "../advanced/prefill";
import { computeQuote } from "../advanced/quote";
import { parseScenario, scenarioText, scenarioToJson, toScenario } from "../advanced/scenario";
import type { AdvancedSimulationResult } from "../advanced/types";
import type { InstallerMode } from "../advanced/useInstallerMode";
import { dkk, paybackYearsText } from "../format";
import { mapPostcode } from "../postcode";
import type { TenantCatalog } from "../types";
import { AdvancedField } from "./AdvancedField";
import { ParamsUsedTable } from "./ParamsUsedTable";
import { QuoteBreakdown } from "./QuoteBreakdown";
import { DEFAULT_QUOTE_TEXT, QuoteBuilder, quoteFromText, quoteToText, type QuoteText } from "./QuoteBuilder";
import { ResultStep } from "./ResultStep";
import { AncillarySection } from "./AncillarySection"; // ancillary hook
import { ANCILLARY_FORM_DEFAULT, type PriceArea, ancillaryFormErrors, ancillaryFromForm } from "../ancillary";

interface Props {
  catalog: TenantCatalog;
  installer: InstallerMode;
  /** Current Overblik inputs; Avanceret starts from them. */
  draft?: OverviewDraft | null;
  /** True while the Avanceret tab is the visible one. */
  active?: boolean;
}

type Phase =
  | { step: "form" }
  | { step: "loading" }
  | { step: "result"; result: AdvancedSimulationResult }
  | { step: "error"; message: string };

const QUOTE_SECTION = "quote";

function sectionDisabled(id: string, values: FormValues): boolean {
  if (isContractField(id)) return contractFieldDisabled(id, values); // electricity-contract hook
  if (id.startsWith("pv.") && id !== "pv.enabled") return values["pv.enabled"] !== true;
  if (id.startsWith("ev.") && id !== "ev.has_ev") return values["ev.has_ev"] !== true;
  return false;
}

export function AdvancedTab({ catalog, installer, draft = null, active = true }: Props) {
  // Overblik prefill: the seed layers the customer's inputs on the catalog defaults.
  const [seed, setSeed] = useState<Seed>(() => makeSeed(draft, catalog));
  const [productName, setProductName] = useState(() => seedProduct(seed, catalog)?.name ?? "");
  const product = catalog.products.find((p) => p.name === productName) ?? catalog.products[0];
  const defaults = useMemo(() => seededDefaults(product, seed), [product, seed]);
  const [values, setValues] = useState<FormValues>(() => seededDefaults(product, seed));
  const [stale, setStale] = useState(false); // Overblik changed while Avanceret has edits
  const [confirmResync, setConfirmResync] = useState(false);
  const [quoteText, setQuoteText] = useState<QuoteText>(DEFAULT_QUOTE_TEXT);
  const [useQuoteChoice, setUseQuoteChoice] = useState<boolean | null>(null);
  const [phase, setPhase] = useState<Phase>({ step: "form" });
  const [customerView, setCustomerView] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [anc, setAnc] = useState(ANCILLARY_FORM_DEFAULT); // ancillary hook
  const ancArea: PriceArea = values["grid.price_area"] === "DK2" ? "DK2" : "DK1"; // ancillary hook
  const fileRef = useRef<HTMLInputElement>(null);

  const { quote, errors: quoteErrors } = quoteFromText(quoteText);
  const pvOn = values["pv.enabled"] === true;
  const pvExisting = pvOn && values[PV_OWNERSHIP_ID] === "existing"; // already paid: not in the quote
  const pvPaid = pvOn && !pvExisting;
  const quoteResult = computeQuote(quote, pvPaid);
  const useQuote = (useQuoteChoice ?? quoteResult.customerTotalDkk > 0) && quoteResult.customerTotalDkk > 0;
  const composed = composedLoad(values);

  function lockNote(id: string): string | undefined {
    if (useQuote && (id === "battery.price_dkk" || id === "battery.installation_cost_dkk" || id === "pv.price_dkk")) {
      return "Styres af tilbuddet nedenfor.";
    }
    if (id === "pv.price_dkk" && pvExisting) {
      return "Eksisterende solceller er allerede betalt — prisen indgår ikke.";
    }
    if (id === "household.profile" && composed) {
      return "Standardprofil — elbil/varmepumpe lægges til separat.";
    }
    return contractDisabledNote(id, values); // electricity-contract hook
  }
  const isDisabled = (id: string): boolean => sectionDisabled(id, values) || lockNote(id) !== undefined;

  // Disabled fields are not sent, so their values cannot block a calculation.
  const errors = Object.fromEntries(
    Object.entries(validateAll(values)).filter(([id]) => !isDisabled(id)),
  );
  const errorCount = Object.keys(errors).length + Object.keys(quoteErrors).length
    + Object.keys(ancillaryFormErrors(anc, ancArea)).length; // ancillary hook

  function setValue(id: string, v: FieldValue): void {
    if (id === POSTCODE_ID) {
      setValues((prev) => withPostcode(prev, String(v).replace(/\D/g, "")));
      return;
    }
    setValues((prev) => ({ ...prev, [id]: v }));
  }

  // --- Overblik sync -------------------------------------------------------
  const dirty =
    FIELDS.some((f) => isChanged(f.id, values, defaults)) ||
    productName !== seedProduct(seed, catalog)?.name ||
    JSON.stringify(quoteText) !== JSON.stringify(DEFAULT_QUOTE_TEXT);

  function applySeed(next: Seed): void {
    const p = seedProduct(next, catalog);
    setSeed(next);
    setProductName(p.name);
    setValues(seededDefaults(p, next));
    setStale(false);
    setConfirmResync(false);
    setPhase({ step: "form" });
  }

  // Opening the tab picks up changes made in Overblik meanwhile: silently when
  // the form is untouched, otherwise only flagged (never overwrites edits).
  const wasActive = useRef(false);
  useEffect(() => {
    if (active && !wasActive.current) {
      const next = makeSeed(draft, catalog);
      if (seedKey(next) !== seedKey(seed)) {
        if (dirty) setStale(true);
        else applySeed(next);
      }
    }
    wasActive.current = active;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [active]);

  function changeProduct(name: string): void {
    const next = catalog.products.find((p) => p.name === name);
    if (!next) return;
    const oldDefaults = defaults;
    const newDefaults = seededDefaults(next, seed);
    // Keep the installer's edits; move untouched fields to the new product's defaults.
    setValues((prev) => {
      const out: FormValues = { ...prev };
      for (const f of FIELDS) {
        if (!isChanged(f.id, prev, oldDefaults)) out[f.id] = newDefaults[f.id];
      }
      return out;
    });
    setProductName(name);
  }

  function changedIn(section: SectionId): number {
    return FIELDS.filter((f) => f.section === section && isChanged(f.id, values, defaults)).length;
  }

  async function calculate(e: React.FormEvent): Promise<void> {
    e.preventDefault();
    if (errorCount > 0 || !installer.token) return;
    setPhase({ step: "loading" });
    const prices = useQuote
      ? { batteryPriceDkk: quoteResult.batteryShareDkk, pvPriceDkk: pvPaid ? quoteResult.pvShareDkk : null }
      : null;
    try {
      const result = await simulateAdvanced(installer.apiBase, installer.tenantId, installer.token, {
        ...buildBaseRequest(product, defaults, values),
        advanced: buildOverrides(values, defaults, prices),
        ...(anc.enabled ? { ancillary: ancillaryFromForm(anc, ancArea)! } : {}), // ancillary hook
      });
      setPhase({ step: "result", result });
    } catch (err) {
      if (err instanceof InstallerError && err.status === 403) {
        installer.expire("Installatøradgangen er udløbet eller ugyldig. Indtast nøglen igen.");
        setPhase({ step: "form" });
        return;
      }
      setPhase({ step: "error", message: (err as Error).message });
    }
  }

  function exportJson(): void {
    const json = scenarioToJson(
      toScenario(installer.tenantId, product.name, values, quote, useQuote),
    );
    const url = URL.createObjectURL(new Blob([json], { type: "application/json" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = `batteriscenarie-${new Date().toISOString().slice(0, 10)}.json`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
    setNotice("Scenariet er hentet som JSON-fil.");
  }

  async function importJson(file: File): Promise<void> {
    try {
      const s = parseScenario(await file.text());
      const nextProduct = catalog.products.find((p) => p.name === s.product) ?? product;
      setProductName(nextProduct.name);
      setValues({ ...seededDefaults(nextProduct, seed), ...s.values });
      setQuoteText(quoteToText(s.quote));
      setUseQuoteChoice(s.use_quote);
      setPhase({ step: "form" });
      setNotice(`Scenariet "${file.name}" er indlæst.`);
    } catch (err) {
      setNotice(`Kunne ikke indlæse: ${(err as Error).message}`);
    }
  }

  async function copyText(): Promise<void> {
    let summary: { savings: string; payback: string; npv: string } | undefined;
    if (phase.step === "result") {
      const s = phase.result.strategies[values["economics.strategy"] as string];
      if (s) {
        summary = {
          savings: `${dkk(s.annual_savings_dkk_low)}–${dkk(s.annual_savings_dkk_high)} pr. år`,
          payback: paybackYearsText(s.payback_years_low, s.payback_years_high, "ikke inden for levetiden"),
          npv: dkk(s.npv_dkk),
        };
      }
    }
    const text = scenarioText(product.name, values, defaults, quote, useQuote, summary);
    try {
      await navigator.clipboard.writeText(text);
      setNotice("Opsummeringen er kopieret som tekst.");
    } catch {
      const ta = document.createElement("textarea");
      ta.value = text;
      document.body.appendChild(ta);
      ta.select();
      const ok = document.execCommand("copy");
      ta.remove();
      setNotice(ok ? "Opsummeringen er kopieret som tekst." : "Kopiering mislykkedes i denne browser.");
    }
  }

  const pcText = String(values[POSTCODE_ID] ?? "");
  const pcSite = /^\d{4}$/.test(pcText) ? mapPostcode(parseInt(pcText, 10)) : null;
  const postcodeHint = pcSite
    ? `Netområde: ${pcSite.label}`
    : pcText === ""
      ? "Uden postnummer bruges elområdet og netselskabet nedenfor (som standard DK1 og N1)."
      : undefined;

  const toolbar = (
    <div className="bc-adv-toolbar">
      <button type="button" className="bc-adv-tool" onClick={exportJson}>
        Eksportér scenarie
      </button>
      <button type="button" className="bc-adv-tool" onClick={() => fileRef.current?.click()}>
        Importér scenarie
      </button>
      <button type="button" className="bc-adv-tool" onClick={copyText}>
        Kopiér som tekst
      </button>
      <input
        ref={fileRef}
        type="file"
        accept="application/json,.json"
        className="bc-adv-file"
        aria-label="Vælg scenariefil (JSON)"
        onChange={(e) => {
          const file = e.target.files?.[0];
          if (file) void importJson(file);
          e.target.value = "";
        }}
      />
      {notice ? (
        <p className="bc-hint bc-adv-notice" role="status">
          {notice}
        </p>
      ) : null}
    </div>
  );

  if (phase.step === "loading") {
    return (
      <div className="bc-loading" role="status">
        <div className="bc-spinner" aria-hidden="true" />
        <p>Simulerer med dine parametre…</p>
      </div>
    );
  }

  if (phase.step === "result") {
    const result = phase.result;
    const effective = result.effective_input ?? result.input_echo;
    const strategyKey = (values["economics.strategy"] as string) || "price_optimized";
    const chosen = result.strategies[strategyKey] ?? result.strategies.price_optimized;
    const lifetime = effective.battery.lifetime_years;
    return (
      <div className="bc-adv-result">
        <div className="bc-result-actions">
          <button className="bc-back" onClick={() => setPhase({ step: "form" })}>
            ← Ret parametre
          </button>
          <label className="bc-check bc-adv-customer-toggle">
            <input
              type="checkbox"
              checked={customerView}
              onChange={(e) => setCustomerView(e.target.checked)}
            />{" "}
            Kundevisning (skjul kostpris og avance)
          </label>
          <button className="bc-print-button" onClick={() => window.print()}>
            Udskriv
          </button>
        </div>
        {toolbar}
        <div className="bc-headline">
          <div className="bc-stat">
            <span className="bc-stat-label">Valgt styring</span>
            <span className="bc-stat-value bc-adv-stat-small">{chosen.label_da}</span>
          </div>
          <div className="bc-stat">
            <span className="bc-stat-label">Gns. besparelse pr. år</span>
            <span className="bc-stat-value">
              {Math.abs(chosen.annual_savings_dkk_high - chosen.annual_savings_dkk_low) < 50
                ? dkk(chosen.annual_savings_dkk_low)
                : `${dkk(chosen.annual_savings_dkk_low)}–${dkk(chosen.annual_savings_dkk_high)}`}
            </span>
          </div>
          <div className="bc-stat">
            <span className="bc-stat-label">Tilbagebetalingstid</span>
            <span className="bc-stat-value">
              {paybackYearsText(chosen.payback_years_low, chosen.payback_years_high, `over ${lifetime} år`)}
            </span>
          </div>
        </div>
        {useQuote ? (
          <>
            <h3 className="bc-section-title">Tilbud og pris</h3>
            <QuoteBreakdown quote={quoteResult} vatIncluded={quote.vatIncluded} customerView={customerView} />
          </>
        ) : null}
        <h3 className="bc-section-title">Parametre brugt</h3>
        <ParamsUsedTable effective={effective} used={result.advanced_used ?? []} />
        <ResultStep
          result={result}
          battery={effective.battery}
          alternatives={null}
          pvAlternatives={null}
          branding={catalog.branding}
          leadsEnabled={false}
          onSubmitLead={async () => undefined}
          onBack={() => setPhase({ step: "form" })}
        />
      </div>
    );
  }

  return (
    <form className="bc-form bc-adv-form" onSubmit={calculate} noValidate>
      {toolbar}
      {draft ? (
        <div className="bc-adv-sync" data-testid="adv-sync">
          <p className="bc-adv-sync-title">
            <strong>Udfyldt fra Overblik</strong>
            {seed.summary ? `: ${seed.summary}` : null}
          </p>
          {seed.notes.map((n) => (
            <p key={n} className="bc-adv-hint">
              {n}
            </p>
          ))}
          {stale ? (
            <p className="bc-adv-hint" role="status">
              Overblik er ændret, siden formularen blev udfyldt. Dine ændringer her er bevaret.
            </p>
          ) : null}
          {confirmResync ? (
            <p className="bc-adv-hint" role="alert">
              Dine ændringer i Avanceret overskrives.{" "}
              <button type="button" className="bc-adv-reset" onClick={() => applySeed(makeSeed(draft, catalog))}>
                Overskriv
              </button>{" "}
              <button type="button" className="bc-adv-reset" onClick={() => setConfirmResync(false)}>
                Behold mine ændringer
              </button>
            </p>
          ) : (
            <button
              type="button"
              className="bc-adv-tool"
              onClick={() => (dirty ? setConfirmResync(true) : applySeed(makeSeed(draft, catalog)))}
            >
              Opdatér fra Overblik
            </button>
          )}
        </div>
      ) : null}
      <div className="bc-field">
        <label className="bc-label" htmlFor="bc-adv-product">
          Udgangspunkt (batterimodel fra kataloget)
        </label>
        <select
          id="bc-adv-product"
          className="bc-input"
          value={product.name}
          onChange={(e) => changeProduct(e.target.value)}
        >
          {catalog.products.map((p) => (
            <option key={p.name} value={p.name}>
              {p.name}
            </option>
          ))}
        </select>
        <p className="bc-adv-hint">
          Felterne starter på modellens værdier og dine indtastninger i Overblik. Kun ændrede felter sendes som avancerede
          parametre.{" "}
          <button
            type="button"
            className="bc-adv-reset"
            onClick={() => {
              setValues(defaults);
              setQuoteText(DEFAULT_QUOTE_TEXT);
              setUseQuoteChoice(null);
            }}
          >
            Nulstil alt
          </button>
        </p>
      </div>

      {SECTIONS.map((section) => {
        const count = changedIn(section.id);
        const sectionErrors = FIELDS.filter((f) => f.section === section.id && errors[f.id]).length;
        return (
          <details key={section.id} className="bc-adv-section" open={section.id === "battery" || section.id === "grid" || sectionErrors > 0 || (section.id === "contract" && count > 0) /* electricity-contract hook: stays open once edited */}>
            <summary>
              <span>{section.title}</span>
              {count ? <span className="bc-adv-badge">{count} ændret</span> : null}
              {sectionErrors ? <span className="bc-adv-badge bc-adv-badge--error">{sectionErrors} fejl</span> : null}
            </summary>
            <div className="bc-adv-grid">
              {FIELDS.filter((f) => f.section === section.id).map((f) => {
                const disabled = isDisabled(f.id);
                return (
                  <AdvancedField
                    key={f.id}
                    field={f}
                    value={values[f.id]}
                    defaultValue={defaults[f.id]}
                    changed={isChanged(f.id, values, defaults)}
                    error={errors[f.id] ?? null}
                    disabled={disabled}
                    disabledNote={lockNote(f.id)}
                    extraHint={f.id === POSTCODE_ID ? postcodeHint : undefined}
                    onChange={(v) => setValue(f.id, v)}
                    onReset={() => setValue(f.id, defaults[f.id])}
                  />
                );
              })}
            </div>
          </details>
        );
      })}

      <AncillarySection form={anc} onChange={setAnc} priceArea={ancArea} /* ancillary hook */ />

      <details className="bc-adv-section" id={`bc-adv-${QUOTE_SECTION}`}>
        <summary>
          <span>Tilbud/pris</span>
          {useQuote ? <span className="bc-adv-badge">{dkk(quoteResult.customerTotalDkk)}</span> : null}
        </summary>
        <QuoteBuilder
          text={quoteText}
          includePv={pvPaid}
          useQuote={useQuote}
          onChange={setQuoteText}
          onUseQuote={setUseQuoteChoice}
        />
      </details>

      {phase.step === "error" ? <p className="bc-error" role="alert">{phase.message}</p> : null}
      {errorCount > 0 ? (
        <p className="bc-error" role="alert">
          Ret {errorCount === 1 ? "1 felt" : `${errorCount} felter`} før beregning.
        </p>
      ) : null}
      <button type="submit" className="bc-button" disabled={errorCount > 0}>
        Beregn
      </button>
    </form>
  );
}
