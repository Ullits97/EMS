// Anonymous funnel analytics (opt-in per tenant via `analytics: true` in the
// tenant YAML, surfaced as `catalog.analytics`). When it is not exactly
// `true` this module makes no requests at all.
//
// Privacy: each event is a bare `{"event": "<name>"}` POST — no cookies
// (credentials omitted), no visitor/session ids, no inputs or results. The
// server only keeps daily counts per tenant.
import { useCallback, useEffect, useRef } from "react";
import type { FocusEvent } from "react";
import type { TenantCatalog } from "./types";

export type FunnelEvent =
  | "widget_loaded"
  | "calculation_started"
  | "result_shown"
  | "lead_form_opened"
  | "lead_submitted";

type AnalyticsCatalog = TenantCatalog & { analytics?: boolean };

function isEnabled(catalog: AnalyticsCatalog | null): boolean {
  return catalog?.analytics === true;
}

function send(apiBase: string, tenantId: string, event: FunnelEvent): void {
  // String body => text/plain "simple" request: no CORS preflight.
  void fetch(`${apiBase}/api/v1/tenants/${encodeURIComponent(tenantId)}/events`, {
    method: "POST",
    body: JSON.stringify({ event }),
    credentials: "omit",
    keepalive: true,
  }).catch(() => undefined); // analytics must never affect the calculator
}

export function useFunnelAnalytics(
  apiBase: string,
  tenantId: string,
  catalog: TenantCatalog | null,
  step: string,
): { track: (event: FunnelEvent) => void; onFocusCapture: (e: FocusEvent) => void } {
  const enabled = isEnabled(catalog);
  const loadedSent = useRef(false);
  const formOpenedSent = useRef(false);

  const track = useCallback(
    (event: FunnelEvent) => {
      if (enabled) send(apiBase, tenantId, event);
    },
    [enabled, apiBase, tenantId],
  );

  useEffect(() => {
    if (enabled && !loadedSent.current) {
      loadedSent.current = true;
      track("widget_loaded");
    }
  }, [enabled, track]);

  useEffect(() => {
    if (step === "loading") track("calculation_started");
    if (step === "result") {
      formOpenedSent.current = false;
      track("result_shown");
    }
    // Only step transitions count; `track` identity changes are not events.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [step]);

  const onFocusCapture = useCallback(
    (e: FocusEvent) => {
      const target = e.target as HTMLElement | null;
      if (!formOpenedSent.current && target?.closest?.(".bc-lead-form")) {
        formOpenedSent.current = true;
        track("lead_form_opened");
      }
    },
    [track],
  );

  return { track, onFocusCapture };
}
