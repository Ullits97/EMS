import { useEffect, useRef, useState } from "react";
import type { LeadContact } from "../types";

interface Props {
  installerName: string;
  onSubmit: (contact: LeadContact) => Promise<void>;
}

type LeadField = "phone" | "email";

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

function validate(phone: string, email: string): Partial<Record<LeadField | "form", string>> {
  const errors: Partial<Record<LeadField | "form", string>> = {};
  const p = phone.trim();
  const m = email.trim();
  if (!p && !m) errors.form = "Angiv telefonnummer eller email, så vi kan kontakte dig.";
  if (p && p.replace(/\D/g, "").length < 8) {
    errors.phone = "Telefonnummeret skal have mindst 8 cifre.";
  }
  if (m && !EMAIL_RE.test(m)) errors.email = "Emailadressen ser ikke rigtig ud (fx navn@mail.dk).";
  return errors;
}

export function LeadCaptureForm({ installerName, onSubmit }: Props) {
  const [name, setName] = useState("");
  const [phone, setPhone] = useState("");
  const [email, setEmail] = useState("");
  const [attempted, setAttempted] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [submitted, setSubmitted] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const formRef = useRef<HTMLFormElement>(null);
  const thanksRef = useRef<HTMLParagraphElement>(null);

  const errors = attempted ? validate(phone, email) : {};

  useEffect(() => {
    if (submitted) thanksRef.current?.focus();
  }, [submitted]);

  async function handleSubmit(e: React.FormEvent): Promise<void> {
    e.preventDefault();
    if (submitting) return;
    setAttempted(true);
    const current = validate(phone, email);
    const first = current.phone ? "phone" : current.email ? "email" : current.form ? "phone" : null;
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
      });
      setSubmitted(true);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setSubmitting(false);
    }
  }

  if (submitted) {
    return (
      <div className="bc-lead-form" role="status">
        <p className="bc-lead-thanks" tabIndex={-1} ref={thanksRef}>
          Tak! {installerName} kontakter dig snart.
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
        Vil du kontaktes om et tilbud?
      </h4>
      <p className="bc-hint">Udfyld telefon eller email (eller begge).</p>
      <div className="bc-field">
        <label className="bc-label" htmlFor="bc-lead-name">
          Navn <span className="bc-optional">(valgfrit)</span>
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
            Telefon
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
            Email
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
          {error}
        </p>
      ) : null}
      <p className="bc-hint">
        Ved at sende accepterer du, at {installerName} kontakter dig baseret på disse oplysninger.
      </p>
      <button className="bc-button" type="submit" disabled={submitting} aria-busy={submitting}>
        {submitting ? "Sender…" : "Send mine oplysninger"}
      </button>
    </form>
  );
}
