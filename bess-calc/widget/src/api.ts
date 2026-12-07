import { formatLanguage } from "./format";
import { DICTS, type Dict, type Lang } from "./i18n";
import type { LeadContact, SimulationRequest, SimulationResult, TenantCatalog } from "./types";
import type { LeadConsent } from "./gdprTypes"; // GDPR

const TIMEOUT_MS = 60_000;

export type ApiCall = keyof Dict["apiErrors"]["what"];
export type ApiFailure = "http" | "timeout" | "network";

/** Request failure. `message` is rendered in the language that was active when
 * it failed; `errorMessage` re-renders it in the current language. */
export class ApiError extends Error {
  constructor(
    public call: ApiCall,
    public failure: ApiFailure,
    public status: number | null,
  ) {
    super(renderApiError(DICTS[formatLanguage()], call, failure, status));
  }
}

function renderApiError(
  t: Dict,
  call: ApiCall,
  failure: ApiFailure,
  status: number | null,
): string {
  const e = t.apiErrors;
  const what = e.what[call];
  if (failure === "timeout") return e.timeout(what);
  if (failure === "network" || status == null) return e.network(what);
  if (status === 404) return e.notFound(what);
  if (status === 422 || status === 400) return e.invalid(what, status);
  if (status === 429) return e.rateLimited(what);
  if (status >= 500) return e.server(what, status);
  return e.other(what, status);
}

export function errorMessage(err: unknown, t: Dict): string {
  if (err instanceof ApiError) return renderApiError(t, err.call, err.failure, err.status);
  return (err as Error).message;
}

async function request<T>(call: ApiCall, url: string, init?: RequestInit): Promise<T> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), TIMEOUT_MS);
  let resp: Response;
  try {
    resp = await fetch(url, { ...init, signal: controller.signal });
  } catch {
    throw new ApiError(call, controller.signal.aborted ? "timeout" : "network", null);
  } finally {
    clearTimeout(timer);
  }
  if (!resp.ok) throw new ApiError(call, "http", resp.status);
  return resp.json() as Promise<T>;
}

export class ApiClient {
  constructor(
    private baseUrl: string,
    private tenantId: string,
  ) {}

  catalog(): Promise<TenantCatalog> {
    return request(
      "catalog",
      `${this.baseUrl}/api/v1/tenants/${encodeURIComponent(this.tenantId)}/catalog`,
    );
  }

  /** `language` only changes the engine's texts (assumptions, disclaimer,
   * hints, sensitivity labels); the numbers are identical. */
  simulate(
    req: SimulationRequest,
    includeSensitivity = false,
    language: Lang = "da",
    extra: Record<string, unknown> = {}, // optimal-dispatch hook: e.g. { strategies: [...] }
  ): Promise<SimulationResult> {
    return request("simulate", `${this.baseUrl}/api/v1/simulate`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        tenant_id: this.tenantId,
        request: req,
        include_sensitivity: includeSensitivity,
        language,
        ...extra,
      }),
    });
  }

  submitLead(
    contact: LeadContact,
    req: SimulationRequest,
    result: SimulationResult,
    consent?: LeadConsent, // GDPR
  ): Promise<{ id: number }> {
    return request(
      "lead",
      `${this.baseUrl}/api/v1/tenants/${encodeURIComponent(this.tenantId)}/leads`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ contact, request: req, result, ...(consent ? { consent } : {}) }),
      },
    );
  }
}
