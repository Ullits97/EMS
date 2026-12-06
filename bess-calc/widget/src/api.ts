import type { LeadContact, SimulationRequest, SimulationResult, TenantCatalog } from "./types";

const TIMEOUT_MS = 60_000;

export class ApiError extends Error {
  constructor(
    message: string,
    public status: number | null,
  ) {
    super(message);
  }
}

function statusMessage(what: string, status: number): string {
  if (status === 404) return `${what}: beregneren er ikke sat op for denne side (fejl 404).`;
  if (status === 422 || status === 400) {
    return `${what}: tjenesten kunne ikke bruge de indtastede oplysninger. Ret indtastningen og prøv igen (fejl ${status}).`;
  }
  if (status === 429)
    return `${what}: for mange forespørgsler lige nu. Vent et øjeblik og prøv igen.`;
  if (status >= 500) {
    return `${what}: der opstod en fejl hos beregningstjenesten. Prøv igen om lidt (fejl ${status}).`;
  }
  return `${what} (fejl ${status}).`;
}

async function request<T>(what: string, url: string, init?: RequestInit): Promise<T> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), TIMEOUT_MS);
  let resp: Response;
  try {
    resp = await fetch(url, { ...init, signal: controller.signal });
  } catch {
    throw new ApiError(
      controller.signal.aborted
        ? `${what}: beregningstjenesten svarede ikke i tide. Prøv igen om lidt.`
        : `${what}: kunne ikke kontakte beregningstjenesten. Tjek din internetforbindelse og prøv igen.`,
      null,
    );
  } finally {
    clearTimeout(timer);
  }
  if (!resp.ok) throw new ApiError(statusMessage(what, resp.status), resp.status);
  return resp.json() as Promise<T>;
}

export class ApiClient {
  constructor(
    private baseUrl: string,
    private tenantId: string,
  ) {}

  catalog(): Promise<TenantCatalog> {
    return request(
      "Beregneren kunne ikke indlæses",
      `${this.baseUrl}/api/v1/tenants/${encodeURIComponent(this.tenantId)}/catalog`,
    );
  }

  simulate(req: SimulationRequest, includeSensitivity = false): Promise<SimulationResult> {
    return request("Beregningen fejlede", `${this.baseUrl}/api/v1/simulate`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        tenant_id: this.tenantId,
        request: req,
        include_sensitivity: includeSensitivity,
      }),
    });
  }

  submitLead(
    contact: LeadContact,
    req: SimulationRequest,
    result: SimulationResult,
  ): Promise<{ id: number }> {
    return request(
      "Dine oplysninger kunne ikke sendes",
      `${this.baseUrl}/api/v1/tenants/${encodeURIComponent(this.tenantId)}/leads`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ contact, request: req, result }),
      },
    );
  }
}
