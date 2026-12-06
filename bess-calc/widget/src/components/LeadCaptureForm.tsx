import { useState } from "react";
import { errorMessage } from "../api";
import { useT } from "../i18n";
import type { LeadContact } from "../types";

interface Props {
  installerName: string;
  onSubmit: (contact: LeadContact) => Promise<void>;
}

export function LeadCaptureForm({ installerName, onSubmit }: Props) {
  const t = useT();
  const [name, setName] = useState("");
  const [phone, setPhone] = useState("");
  const [email, setEmail] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [submitted, setSubmitted] = useState(false);
  const [error, setError] = useState<unknown>(null);

  const valid = Boolean(name.trim() || phone.trim() || email.trim());

  async function handleSubmit(e: React.FormEvent): Promise<void> {
    e.preventDefault();
    if (!valid || submitting) return;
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
      setError(err);
    } finally {
      setSubmitting(false);
    }
  }

  if (submitted) {
    return (
      <div className="bc-lead-form">
        <p className="bc-hint">{t.leadThanks(installerName)}</p>
      </div>
    );
  }

  return (
    <form className="bc-lead-form" onSubmit={handleSubmit}>
      <h4 className="bc-section-title">{t.leadTitle}</h4>
      <div className="bc-row">
        <div className="bc-field">
          <label className="bc-label" htmlFor="bc-lead-name">
            {t.leadName}
          </label>
          <input
            id="bc-lead-name"
            className="bc-input"
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
        </div>
        <div className="bc-field">
          <label className="bc-label" htmlFor="bc-lead-phone">
            {t.leadPhone}
          </label>
          <input
            id="bc-lead-phone"
            className="bc-input"
            inputMode="tel"
            value={phone}
            onChange={(e) => setPhone(e.target.value)}
          />
        </div>
      </div>
      <div className="bc-field">
        <label className="bc-label" htmlFor="bc-lead-email">
          {t.leadEmail}
        </label>
        <input
          id="bc-lead-email"
          className="bc-input"
          type="email"
          value={email}
          onChange={(e) => setEmail(e.target.value)}
        />
      </div>
      {error ? <p className="bc-error">{errorMessage(error, t)}</p> : null}
      <p className="bc-hint">
        {t.leadConsent(installerName)}
      </p>
      <button className="bc-button" type="submit" disabled={!valid || submitting}>
        {submitting ? t.leadSending : t.leadSubmit}
      </button>
    </form>
  );
}
