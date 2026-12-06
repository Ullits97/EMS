import type { Dict, Lang } from "./i18n";
import type { LeadContact, SimulationRequest, SimulationResult, TenantCatalog } from "./types";

/** HTTP failure; rendered in the active language via `errorMessage`. */
export class ApiError extends Error {
  constructor(
    public kind: keyof Dict["apiErrors"],
    public status: number,
  ) {
    super(`${kind} failed (${status})`);
  }
}

export function errorMessage(err: unknown, t: Dict): string {
  if (err instanceof ApiError) return t.apiErrors[err.kind](err.status);
  return (err as Error).message;
}

export class ApiClient {
  constructor(
    private baseUrl: string,
    private tenantId: string,
  ) {}

  async catalog(): Promise<TenantCatalog> {
    const resp = await fetch(
      `${this.baseUrl}/api/v1/tenants/${encodeURIComponent(this.tenantId)}/catalog`,
    );
    if (!resp.ok) throw new ApiError("catalog", resp.status);
    return resp.json();
  }

  async simulate(request: SimulationRequest, language: Lang = "da"): Promise<SimulationResult> {
    const resp = await fetch(`${this.baseUrl}/api/v1/simulate`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ tenant_id: this.tenantId, request, language }),
    });
    if (!resp.ok) throw new ApiError("simulate", resp.status);
    return resp.json();
  }

  async submitLead(
    contact: LeadContact,
    request: SimulationRequest,
    result: SimulationResult,
  ): Promise<{ id: number }> {
    const resp = await fetch(
      `${this.baseUrl}/api/v1/tenants/${encodeURIComponent(this.tenantId)}/leads`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ contact, request, result }),
      },
    );
    if (!resp.ok) throw new ApiError("lead", resp.status);
    return resp.json();
  }
}
