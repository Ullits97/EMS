import type { GdprPublic, LeadConsent } from "../gdprTypes";
import "../gdpr.css";

// The wording below is versioned: `gdpr.consent_text_version` from the
// catalog (api/gdpr.py CONSENT_TEXT_VERSION) is stored with each lead, so
// any change to this text must bump that constant. Legal review pending.

interface Props {
  installerName: string;
  gdpr: GdprPublic;
  checked: boolean;
  onChange: (checked: boolean) => void;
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

export function consentPayload(gdpr: GdprPublic | null | undefined, checked: boolean): LeadConsent | undefined {
  if (!gdpr || !checked) return undefined;
  return { given: true, text_version: gdpr.consent_text_version };
}

export function ConsentCheckbox({ installerName, gdpr, checked, onChange }: Props) {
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
        />
        <span>
          Jeg giver samtykke til, at {installerName} som dataansvarlig behandler mit navn, mine
          kontaktoplysninger og min beregning for at kontakte mig om et tilbud.{" "}
          {policy ? (
            <>
              Læs mere i{" "}
              <a href={policy} target="_blank" rel="noopener noreferrer">
                privatlivspolitikken
              </a>
              .
            </>
          ) : null}
        </span>
      </label>
      <p className="bc-hint bc-consent-note">
        Samtykket er frivilligt og kan til enhver tid trækkes tilbage ved at kontakte{" "}
        {installerName}.
      </p>
    </>
  );
}
