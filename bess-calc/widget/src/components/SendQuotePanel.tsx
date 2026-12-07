// quotes hook: "Send tilbud" panel on the advanced tab's result screen.
// Shown only when the tenant catalog has `quotes: true`.
import { useContext, useState } from "react";
import type { QuoteResult } from "../advanced/quote";
import {
  DEFAULT_VALIDITY_DAYS,
  MAX_VALIDITY_DAYS,
  NOTE_MAX,
  QuoteSendError,
  SEND_QUOTE_TEXTS,
  buildQuotePayload,
  createQuote,
  customerPrice,
  defaultValidUntil,
  isoDate,
  quoteLink,
  validate,
} from "../advanced/sendQuote";
import type { AdvancedSimulationResult } from "../advanced/types";
import type { InstallerMode } from "../advanced/useInstallerMode";
import { dkk } from "../format";
import { LangContext } from "../i18n";
import "../sendQuote.css";

interface Props {
  installer: InstallerMode;
  productName: string;
  result: AdvancedSimulationResult;
  strategyKey: string;
  strategyLabel: string;
  quote: QuoteResult;
  useQuote: boolean;
  includePv: boolean;
  onExpired: () => void;
}

type State =
  | { step: "closed" }
  | { step: "form"; sending: boolean; error: string | null }
  | { step: "done"; link: string; copied: boolean };

export function SendQuotePanel(props: Props) {
  const lang = useContext(LangContext);
  const t = SEND_QUOTE_TEXTS[lang] ?? SEND_QUOTE_TEXTS.da;
  const [state, setState] = useState<State>({ step: "closed" });
  const [customerName, setCustomerName] = useState("");
  const [leadId, setLeadId] = useState("");
  const [validUntil, setValidUntil] = useState(() => defaultValidUntil(new Date(), DEFAULT_VALIDITY_DAYS));
  const [note, setNote] = useState("");

  const ready = props.useQuote && props.quote.netExVatDkk > 0;
  const args = {
    productName: props.productName,
    quote: props.quote,
    result: props.result,
    strategyKey: props.strategyKey,
    strategyLabel: props.strategyLabel,
    includePv: props.includePv,
    customerName,
    leadId,
    validUntil,
    note,
  };
  const errors = validate(args);

  async function send(e: React.FormEvent): Promise<void> {
    e.preventDefault();
    if (errors.length || !props.installer.token) return;
    setState({ step: "form", sending: true, error: null });
    try {
      const created = await createQuote(
        props.installer.apiBase,
        props.installer.tenantId,
        props.installer.token,
        buildQuotePayload(args),
        t.failed,
      );
      setState({ step: "done", link: quoteLink(props.installer.apiBase, created.path), copied: false });
    } catch (err) {
      if (err instanceof QuoteSendError && err.status === 403 && /Installer-Token/.test(err.message)) {
        props.onExpired();
        return;
      }
      setState({ step: "form", sending: false, error: (err as Error).message || t.failed });
    }
  }

  async function copy(link: string): Promise<void> {
    try {
      await navigator.clipboard.writeText(link);
      setState({ step: "done", link, copied: true });
    } catch {
      /* the link is visible and selectable */
    }
  }

  if (state.step === "closed") {
    return (
      <div className="bc-sq">
        <button
          type="button"
          className="bc-button bc-sq-open"
          disabled={!ready}
          onClick={() => setState({ step: "form", sending: false, error: null })}
        >
          {t.open}
        </button>
        {ready ? null : <p className="bc-hint">{t.needsQuote}</p>}
      </div>
    );
  }

  if (state.step === "done") {
    const mailto = `mailto:?subject=${encodeURIComponent(t.mailSubject)}&body=${encodeURIComponent(t.mailBody(state.link))}`;
    return (
      <div className="bc-sq bc-sq-card" role="status">
        <p className="bc-sq-ok">{t.created}</p>
        <input className="bc-input bc-sq-link" readOnly value={state.link} aria-label={t.openLink} onFocus={(e) => e.target.select()} />
        <div className="bc-sq-actions">
          <button type="button" className="bc-button" onClick={() => copy(state.link)}>
            {state.copied ? t.copied : t.copy}
          </button>
          <a className="bc-adv-tool bc-sq-a" href={state.link} target="_blank" rel="noopener noreferrer">
            {t.openLink}
          </a>
          <a className="bc-adv-tool bc-sq-a" href={mailto}>
            {t.mail}
          </a>
          <button
            type="button"
            className="bc-adv-tool"
            onClick={() => {
              setNote("");
              setState({ step: "form", sending: false, error: null });
            }}
          >
            {t.another}
          </button>
        </div>
      </div>
    );
  }

  const err = (key: (typeof errors)[number]) => (errors.includes(key) ? t.errors[key] : null);
  const today = new Date();
  return (
    <form className="bc-sq bc-sq-card" onSubmit={send} noValidate aria-labelledby="bc-sq-title">
      <h3 className="bc-section-title" id="bc-sq-title">
        {t.title}
      </h3>
      <p className="bc-hint">{t.intro}</p>
      <p className="bc-sq-price">{t.priceLine(dkk(customerPrice(props.quote).incl_vat_dkk))}</p>
      <div className="bc-sq-grid">
        <div className="bc-field">
          <label className="bc-label" htmlFor="bc-sq-name">
            {t.customerName}
          </label>
          <input
            id="bc-sq-name"
            className="bc-input"
            maxLength={100}
            autoComplete="off"
            value={customerName}
            onChange={(e) => setCustomerName(e.target.value)}
          />
        </div>
        <div className="bc-field">
          <label className="bc-label" htmlFor="bc-sq-lead">
            {t.leadId}
          </label>
          <input
            id="bc-sq-lead"
            className="bc-input"
            inputMode="numeric"
            value={leadId}
            aria-invalid={err("leadId") ? true : undefined}
            aria-describedby="bc-sq-lead-hint"
            onChange={(e) => setLeadId(e.target.value)}
          />
          <p className="bc-hint" id="bc-sq-lead-hint">
            {err("leadId") ?? t.leadIdHint}
          </p>
        </div>
        <div className="bc-field">
          <label className="bc-label" htmlFor="bc-sq-valid">
            {t.validUntil}
          </label>
          <input
            id="bc-sq-valid"
            className="bc-input"
            type="date"
            min={isoDate(today)}
            max={defaultValidUntil(today, MAX_VALIDITY_DAYS)}
            value={validUntil}
            aria-invalid={err("validUntil") ? true : undefined}
            onChange={(e) => setValidUntil(e.target.value)}
          />
          {err("validUntil") ? <p className="bc-error">{err("validUntil")}</p> : null}
        </div>
      </div>
      <div className="bc-field">
        <label className="bc-label" htmlFor="bc-sq-note">
          {t.note}
        </label>
        <textarea
          id="bc-sq-note"
          className="bc-input bc-sq-note"
          maxLength={NOTE_MAX}
          value={note}
          onChange={(e) => setNote(e.target.value)}
        />
      </div>
      {state.error ? (
        <p className="bc-error" role="alert">
          {state.error}
        </p>
      ) : null}
      {err("price") ? <p className="bc-error">{err("price")}</p> : null}
      <div className="bc-sq-actions">
        <button type="submit" className="bc-button" disabled={state.sending || errors.length > 0}>
          {state.sending ? t.sending : t.send}
        </button>
        <button type="button" className="bc-adv-tool" onClick={() => setState({ step: "closed" })}>
          {t.cancel}
        </button>
      </div>
    </form>
  );
}
