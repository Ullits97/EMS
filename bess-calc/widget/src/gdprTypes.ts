// GDPR types (mirror api/gdpr.py GdprPublic / LeadConsent).

/** Public GDPR settings in the tenant catalog; absent unless configured. */
export interface GdprPublic {
  consent_required: boolean;
  privacy_policy_url: string | null;
  consent_text_version: string;
}

/** Sent with a lead when the customer ticked the consent checkbox. */
export interface LeadConsent {
  given: boolean;
  text_version: string;
}
