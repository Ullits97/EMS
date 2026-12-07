// Installer endpoints (api/installer.py). Separate from ../api.ts so the
// consumer client stays untouched. The token lives in React state only.

import type {
  AdvancedSimulationRequest,
  AdvancedSimulationResult,
  InstallerStatus,
} from "./types";

export class InstallerError extends Error {
  constructor(
    message: string,
    public status: number,
  ) {
    super(message);
  }
}

async function detail(resp: Response, fallback: string): Promise<string> {
  try {
    const body = await resp.json();
    if (typeof body?.detail === "string") return body.detail;
    if (Array.isArray(body?.detail)) {
      return "Ugyldige parametre: " + body.detail.map((d: { msg?: string }) => d.msg).join("; ");
    }
  } catch {
    /* ignore */
  }
  return `${fallback} (${resp.status})`;
}

const tenantUrl = (base: string, tenant: string, path: string): string =>
  `${base}/api/v1/tenants/${encodeURIComponent(tenant)}/${path}`;

export async function fetchInstallerStatus(base: string, tenant: string): Promise<InstallerStatus> {
  const resp = await fetch(tenantUrl(base, tenant, "installer"));
  if (!resp.ok) return { enabled: false, available: false, message: null };
  return resp.json();
}

export async function verifyInstallerKey(
  base: string,
  tenant: string,
  key: string,
): Promise<{ token: string; expires_at: number }> {
  const resp = await fetch(tenantUrl(base, tenant, "installer/verify"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ key }),
  });
  if (!resp.ok) throw new InstallerError(await detail(resp, "Nøglen kunne ikke bekræftes"), resp.status);
  return resp.json();
}

export async function simulateAdvanced(
  base: string,
  tenant: string,
  token: string,
  request: AdvancedSimulationRequest,
): Promise<AdvancedSimulationResult> {
  const resp = await fetch(`${base}/api/v1/simulate`, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Installer-Token": token },
    body: JSON.stringify({ tenant_id: tenant, request }),
  });
  if (!resp.ok) throw new InstallerError(await detail(resp, "Beregningen fejlede"), resp.status);
  return resp.json();
}
