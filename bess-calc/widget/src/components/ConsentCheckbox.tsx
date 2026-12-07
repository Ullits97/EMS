import type { GdprPublic, LeadConsent } from "../gdprTypes";
import { type Lang, useT } from "../i18n";
import "../gdpr.css";

// The wording (i18n.ts `gdpr.*`) is versioned: `gdpr.consent_text_version`
// from the catalog (api/gdpr.py CONSENT_TEXT_VERSION, "da-…") is stored with
// each lead, with the language prefix swapped for the language actually shown,
// so any change to the text must bump that constant. Legal review pending.

interface Props {
  installerName: string;
  gdpr: GdprPublic;
  checked: boolean;
  onChange: (checked: boolean) => void;
  error?: string;
}

function safeUrl(url: string | null | undefined): string | null {
  if (!url) return null;
  try {
    const parsed = new URL(url);
    return parsed.protocol === "https:" || parsed.protocol === "http:" ? parsed.href : null;
  } catch {
    return null;
  }
}

/** Consent text version for the shown language ("da-2026-12-v1" -> "en-2026-12-v1"). */
export function consentTextVersion(version: string, lang: Lang): string {
  return lang === "da" ? version : version.replace(/^da-/, `${lang}-`);
}

export function consentPayload(
  gdpr: GdprPublic | null | undefined,
  checked: boolean,
  lang: Lang = "da",
): LeadConsent | undefined {
  if (!gdpr || !checked) return undefined;
  return { given: true, text_version: consentTextVersion(gdpr.consent_text_version, lang) };
}

export function ConsentCheckbox({ installerName, gdpr, checked, onChange, error }: Props) {
  const t = useT();
  const policy = safeUrl(gdpr.privacy_policy_url);
  return (
    <>
      <label className="bc-consent" htmlFor="bc-lead-consent">
        <input
          id="bc-lead-consent"
          type="checkbox"
          required
          checked={checked}
          onChange={(e) => onChange(e.target.checked)}
          aria-invalid={error ? true : undefined}
          aria-describedby={error ? "bc-lead-consent-err" : undefined}
        />
        <span>
          {t.gdpr.consent(installerName)}{" "}
          {policy ? (
            <>
              {t.gdpr.readMoreIn}{" "}
              <a href={policy} target="_blank" rel="noopener noreferrer">
                {t.gdpr.privacyPolicy}
              </a>
              .
            </>
          ) : null}
        </span>
      </label>
      {error ? (
        <p className="bc-error bc-field-error" id="bc-lead-consent-err">
          {error}
        </p>
      ) : null}
      <p className="bc-hint bc-consent-note">{t.gdpr.withdrawNote(installerName)}</p>
    </>
  );
}
