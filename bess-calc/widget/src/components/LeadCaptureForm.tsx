import { useContext, useEffect, useRef, useState } from "react";
import { errorMessage } from "../api";
import { type Dict, LangContext, useT } from "../i18n";
import type { LeadContact } from "../types";
import type { GdprPublic, LeadConsent } from "../gdprTypes"; // GDPR
import { ConsentCheckbox, consentPayload } from "./ConsentCheckbox"; // GDPR

interface Props {
  installerName: string;
  onSubmit: (contact: LeadContact, consent?: LeadConsent) => Promise<void>;
  gdpr?: GdprPublic; // GDPR: consent checkbox when set
}

type LeadField = "phone" | "email";
type LeadErrors = Partial<Record<LeadField | "form" | "consent", string>>;

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

function validate(
  phone: string,
  email: string,
  t: Dict,
  consentMissing = false, // GDPR
): LeadErrors {
  const errors: LeadErrors = {};
  const p = phone.trim();
  const m = email.trim();
  if (!p && !m) errors.form = t.leadNeedContact;
  if (p && p.replace(/\D/g, "").length < 8) errors.phone = t.leadPhoneInvalid;
  if (m && !EMAIL_RE.test(m)) errors.email = t.leadEmailInvalid;
  if (consentMissing) errors.consent = t.gdpr.consentRequired; // GDPR
  return errors;
}

export function LeadCaptureForm({ installerName, onSubmit, gdpr }: Props) {
  const t = useT();
  const lang = useContext(LangContext);
  const [consent, setConsent] = useState(false); // GDPR: unticked by default
  const consentMissing = Boolean(gdpr) && !consent; // GDPR
  const [name, setName] = useState("");
  const [phone, setPhone] = useState("");
  const [email, setEmail] = useState("");
  const [attempted, setAttempted] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [submitted, setSubmitted] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const formRef = useRef<HTMLFormElement>(null);
  const thanksRef = useRef<HTMLParagraphElement>(null);

  const errors = attempted ? validate(phone, email, t, consentMissing) : {};

  useEffect(() => {
    if (submitted) thanksRef.current?.focus();
  }, [submitted]);

  async function handleSubmit(e: React.FormEvent): Promise<void> {
    e.preventDefault();
    if (submitting) return;
    setAttempted(true);
    const current = validate(phone, email, t, consentMissing);
    const first = current.phone
      ? "phone"
      : current.email
        ? "email"
        : current.form
          ? "phone"
          : current.consent
            ? "consent"
            : null;
    if (first) {
      formRef.current?.querySelector<HTMLElement>(`#bc-lead-${first}`)?.focus();
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      await onSubmit({
        name: name.trim() || undefined,
        phone: phone.trim() || undefined,
        email: email.trim() || undefined,
      }, consentPayload(gdpr, consent, lang));
      setSubmitted(true);
    } catch (err) {
      setError(err);
    } finally {
      setSubmitting(false);
    }
  }

  if (submitted) {
    return (
      <div className="bc-lead-form" role="status">
        <p className="bc-lead-thanks" tabIndex={-1} ref={thanksRef}>
          {t.leadThanks(installerName)}
        </p>
      </div>
    );
  }

  const describedBy = (field: LeadField): string | undefined =>
    [errors[field] ? `bc-lead-${field}-err` : null, errors.form ? "bc-lead-form-err" : null]
      .filter(Boolean)
      .join(" ") || undefined;

  return (
    <form
      className="bc-lead-form"
      onSubmit={handleSubmit}
      noValidate
      ref={formRef}
      aria-labelledby="bc-lead-title"
    >
      <h4 className="bc-section-title" id="bc-lead-title">
        {t.leadTitle}
      </h4>
      <p className="bc-hint">{t.leadPhoneOrEmail}</p>
      <div className="bc-field">
        <label className="bc-label" htmlFor="bc-lead-name">
          {t.leadName} <span className="bc-optional">{t.optional}</span>
        </label>
        <input
          id="bc-lead-name"
          className="bc-input"
          autoComplete="name"
          value={name}
          onChange={(e) => setName(e.target.value)}
        />
      </div>
      <div className="bc-row">
        <div className="bc-field">
          <label className="bc-label" htmlFor="bc-lead-phone">
            {t.leadPhone}
          </label>
          <input
            id="bc-lead-phone"
            className="bc-input"
            type="tel"
            inputMode="tel"
            autoComplete="tel"
            value={phone}
            onChange={(e) => setPhone(e.target.value)}
            aria-invalid={errors.phone || errors.form ? true : undefined}
            aria-describedby={describedBy("phone")}
          />
          {errors.phone ? (
            <p className="bc-error bc-field-error" id="bc-lead-phone-err">
              {errors.phone}
            </p>
          ) : null}
        </div>
        <div className="bc-field">
          <label className="bc-label" htmlFor="bc-lead-email">
            {t.leadEmail}
          </label>
          <input
            id="bc-lead-email"
            className="bc-input"
            type="email"
            autoComplete="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            aria-invalid={errors.email || errors.form ? true : undefined}
            aria-describedby={describedBy("email")}
          />
          {errors.email ? (
            <p className="bc-error bc-field-error" id="bc-lead-email-err">
              {errors.email}
            </p>
          ) : null}
        </div>
      </div>
      {errors.form ? (
        <p className="bc-error bc-field-error" id="bc-lead-form-err">
          {errors.form}
        </p>
      ) : null}
      {error ? (
        <p className="bc-error" role="alert">
          {errorMessage(error, t)}
        </p>
      ) : null}
      {gdpr ? (
        <ConsentCheckbox
          installerName={installerName}
          gdpr={gdpr}
          checked={consent}
          onChange={setConsent}
          error={errors.consent}
        />
      ) : (
        <p className="bc-hint">{t.leadConsent(installerName)}</p>
      )}
      <button className="bc-button" type="submit" disabled={submitting} aria-busy={submitting}>
        {submitting ? t.leadSending : t.leadSubmit}
      </button>
    </form>
  );
}
