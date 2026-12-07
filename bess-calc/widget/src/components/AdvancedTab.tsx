import { useContext, useEffect, useMemo, useRef, useState } from "react";
import {
  FIELDS,
  SECTIONS,
  buildBaseRequest,
  buildOverrides,
  composedLoad,
  defaultValues,
  isChanged,
  validateAll,
  type FieldValue,
  type FormValues,
  type SectionId,
} from "../advanced/fields";
import { InstallerError, simulateAdvanced } from "../advanced/installerApi";
import { computeQuote } from "../advanced/quote";
import { parseScenario, scenarioText, scenarioToJson, toScenario } from "../advanced/scenario";
import type { AdvancedSimulationResult } from "../advanced/types";
import type { InstallerMode } from "../advanced/useInstallerMode";
import { dkk, dkkInterval, paybackYearsText } from "../format";
import { LangContext, strategyLabel, useT } from "../i18n";
import type { TenantCatalog } from "../types";
import { AdvancedField } from "./AdvancedField";
import { ParamsUsedTable } from "./ParamsUsedTable";
import { QuoteBreakdown } from "./QuoteBreakdown";
import { DEFAULT_QUOTE_TEXT, QuoteBuilder, quoteFromText, quoteToText, type QuoteText } from "./QuoteBuilder";
import { ResultStep } from "./ResultStep";

interface Props {
  catalog: TenantCatalog;
  installer: InstallerMode;
}

type Phase =
  | { step: "form" }
  | { step: "loading" }
  | { step: "result"; result: AdvancedSimulationResult }
  | { step: "error"; message: string };

const QUOTE_SECTION = "quote";

function sectionDisabled(id: string, values: FormValues): boolean {
  if (id.startsWith("pv.") && id !== "pv.enabled") return values["pv.enabled"] !== true;
  if (id.startsWith("ev.") && id !== "ev.has_ev") return values["ev.has_ev"] !== true;
  return false;
}

export function AdvancedTab({ catalog, installer }: Props) {
  const tAll = useT();
  const t = tAll.adv;
  const lang = useContext(LangContext);
  const [productName, setProductName] = useState(catalog.products[0]?.name ?? "");
  const product = catalog.products.find((p) => p.name === productName) ?? catalog.products[0];
  const defaults = useMemo(() => defaultValues(product), [product]);
  const [values, setValues] = useState<FormValues>(() => defaultValues(product));
  const [quoteText, setQuoteText] = useState<QuoteText>(DEFAULT_QUOTE_TEXT);
  const [useQuoteChoice, setUseQuoteChoice] = useState<boolean | null>(null);
  const [phase, setPhase] = useState<Phase>({ step: "form" });
  const [customerView, setCustomerView] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  const { quote, errors: quoteErrors } = quoteFromText(quoteText, t);
  const pvOn = values["pv.enabled"] === true;
  const quoteResult = computeQuote(quote, pvOn, t);
  const useQuote = (useQuoteChoice ?? quoteResult.customerTotalDkk > 0) && quoteResult.customerTotalDkk > 0;
  const composed = composedLoad(values);

  function lockNote(id: string): string | undefined {
    if (useQuote && (id === "battery.price_dkk" || id === "battery.installation_cost_dkk" || id === "pv.price_dkk")) {
      return t.lockedByQuote;
    }
    if (id === "household.profile" && composed) {
      return t.lockedProfile;
    }
    return undefined;
  }
  const isDisabled = (id: string): boolean => sectionDisabled(id, values) || lockNote(id) !== undefined;

  // Disabled fields are not sent, so their values cannot block a calculation.
  const errors = Object.fromEntries(
    Object.entries(validateAll(values, t)).filter(([id]) => !isDisabled(id)),
  );
  const errorCount = Object.keys(errors).length + Object.keys(quoteErrors).length;
  // usability hook: open the quote section when it holds an error (never auto-close it)
  const quoteRef = useRef<HTMLDetailsElement>(null);
  const quoteErrorCount = Object.keys(quoteErrors).length;
  useEffect(() => {
    if (quoteErrorCount > 0 && quoteRef.current) quoteRef.current.open = true;
  }, [quoteErrorCount]);

  function setValue(id: string, v: FieldValue): void {
    setValues((prev) => ({ ...prev, [id]: v }));
  }

  function changeProduct(name: string): void {
    const next = catalog.products.find((p) => p.name === name);
    if (!next) return;
    const oldDefaults = defaults;
    const newDefaults = defaultValues(next);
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
      ? { batteryPriceDkk: quoteResult.batteryShareDkk, pvPriceDkk: pvOn ? quoteResult.pvShareDkk : null }
      : null;
    try {
      const result = await simulateAdvanced(
        installer.apiBase,
        installer.tenantId,
        installer.token,
        { ...buildBaseRequest(product), advanced: buildOverrides(values, defaults, prices) },
        lang,
      );
      setPhase({ step: "result", result });
    } catch (err) {
      if (err instanceof InstallerError && err.status === 403) {
        installer.expire(t.expiredOrInvalid);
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
    setNotice(t.exported);
  }

  async function importJson(file: File): Promise<void> {
    try {
      const s = parseScenario(await file.text(), t);
      const nextProduct = catalog.products.find((p) => p.name === s.product) ?? product;
      setProductName(nextProduct.name);
      setValues({ ...defaultValues(nextProduct), ...s.values });
      setQuoteText(quoteToText(s.quote));
      setUseQuoteChoice(s.use_quote);
      setPhase({ step: "form" });
      setNotice(t.imported(file.name));
    } catch (err) {
      setNotice(t.importFailed((err as Error).message));
    }
  }

  async function copyText(): Promise<void> {
    let summary: { savings: string; payback: string; npv: string } | undefined;
    if (phase.step === "result") {
      const s = phase.result.strategies[values["economics.strategy"] as string];
      if (s) {
        summary = {
          savings: t.perYear(dkkInterval(s.annual_savings_dkk_low, s.annual_savings_dkk_high)),
          payback: paybackYearsText(
            s.payback_years_low,
            s.payback_years_high,
            tAll.paybackNever(phase.result.input_echo.battery.lifetime_years),
          ),
          npv: dkk(s.npv_dkk),
        };
      }
    }
    const text = scenarioText(product.name, values, defaults, quote, useQuote, summary, t);
    try {
      await navigator.clipboard.writeText(text);
      setNotice(t.copied);
    } catch {
      const ta = document.createElement("textarea");
      ta.value = text;
      document.body.appendChild(ta);
      ta.select();
      const ok = document.execCommand("copy");
      ta.remove();
      setNotice(ok ? t.copied : t.copyFailed);
    }
  }

  const toolbar = (
    <div className="bc-adv-toolbar">
      <button type="button" className="bc-adv-tool" onClick={exportJson}>
        {t.exportBtn}
      </button>
      <button type="button" className="bc-adv-tool" onClick={() => fileRef.current?.click()}>
        {t.importBtn}
      </button>
      <button type="button" className="bc-adv-tool" onClick={copyText}>
        {t.copyBtn}
      </button>
      <input
        ref={fileRef}
        type="file"
        accept="application/json,.json"
        className="bc-adv-file"
        aria-label={t.fileLabel}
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
        <p>{t.loading}</p>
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
            {t.editParams}
          </button>
          <label className="bc-check bc-adv-customer-toggle">
            <input
              type="checkbox"
              checked={customerView}
              onChange={(e) => setCustomerView(e.target.checked)}
            />{" "}
            {t.customerView}
          </label>
          <button className="bc-print-button" onClick={() => window.print()}>
            {t.print}
          </button>
        </div>
        {toolbar}
        <div className="bc-headline">
          <div className="bc-stat">
            <span className="bc-stat-label">{t.chosenStrategy}</span>
            <span className="bc-stat-value bc-adv-stat-small">{strategyLabel(tAll, chosen)}</span>
          </div>
          <div className="bc-stat">
            <span className="bc-stat-label">{t.avgSavings}</span>
            <span className="bc-stat-value">
              {Math.abs(chosen.annual_savings_dkk_high - chosen.annual_savings_dkk_low) < 50
                ? dkk(chosen.annual_savings_dkk_low)
                : dkkInterval(chosen.annual_savings_dkk_low, chosen.annual_savings_dkk_high)}
            </span>
          </div>
          <div className="bc-stat">
            <span className="bc-stat-label">{t.payback}</span>
            <span className="bc-stat-value">
              {paybackYearsText(chosen.payback_years_low, chosen.payback_years_high, tAll.paybackNever(lifetime))}
            </span>
          </div>
        </div>
        {useQuote ? (
          <>
            <h3 className="bc-section-title">{t.quoteTitle}</h3>
            <QuoteBreakdown quote={quoteResult} vatIncluded={quote.vatIncluded} customerView={customerView} />
          </>
        ) : null}
        <h3 className="bc-section-title">{t.paramsTitle}</h3>
        <ParamsUsedTable effective={effective} used={result.advanced_used ?? []} />
        <ResultStep
          result={result}
          battery={effective.battery}
          alternatives={null}
          pvAlternatives={null}
          branding={catalog.branding}
          inputValues={null}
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
      <div className="bc-field">
        <label className="bc-label" htmlFor="bc-adv-product">
          {t.productLabel}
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
          {t.productHint}{" "}
          <button
            type="button"
            className="bc-adv-reset"
            onClick={() => {
              setValues(defaultValues(product));
              setQuoteText(DEFAULT_QUOTE_TEXT);
              setUseQuoteChoice(null);
            }}
          >
            {t.resetAll}
          </button>
        </p>
      </div>

      {SECTIONS.map((section) => {
        const count = changedIn(section);
        const sectionErrors = FIELDS.filter((f) => f.section === section && errors[f.id]).length;
        return (
          <details key={section} className="bc-adv-section" open={section === "battery" || sectionErrors > 0}>
            <summary>
              <span>{t.sections[section]}</span>
              {count ? <span className="bc-adv-badge">{t.changedBadge(String(count))}</span> : null}
              {sectionErrors ? (
                <span className="bc-adv-badge bc-adv-badge--error">{t.errorBadge(String(sectionErrors))}</span>
              ) : null}
            </summary>
            <div className="bc-adv-grid">
              {FIELDS.filter((f) => f.section === section).map((f) => {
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
                    onChange={(v) => setValue(f.id, v)}
                    onReset={() => setValue(f.id, defaults[f.id])}
                  />
                );
              })}
            </div>
          </details>
        );
      })}

      <details
        className="bc-adv-section"
        id={`bc-adv-${QUOTE_SECTION}`}
        ref={quoteRef} // usability hook: opened when a quote field turns invalid
      >
        <summary>
          <span>{t.quoteSection}</span>
          {useQuote ? <span className="bc-adv-badge">{dkk(quoteResult.customerTotalDkk)}</span> : null}
          {quoteErrorCount ? ( // usability hook: same error badge as the other sections
            <span className="bc-adv-badge bc-adv-badge--error">{t.errorBadge(String(quoteErrorCount))}</span>
          ) : null}
        </summary>
        <QuoteBuilder
          text={quoteText}
          includePv={pvOn}
          useQuote={useQuote}
          onChange={setQuoteText}
          onUseQuote={setUseQuoteChoice}
        />
      </details>

      {phase.step === "error" ? <p className="bc-error" role="alert">{phase.message}</p> : null}
      {errorCount > 0 ? (
        <p className="bc-error" role="alert">
          {t.fixFields(errorCount)}
        </p>
      ) : null}
      <button type="submit" className="bc-button" disabled={errorCount > 0}>
        {t.calculate}
      </button>
    </form>
  );
}
