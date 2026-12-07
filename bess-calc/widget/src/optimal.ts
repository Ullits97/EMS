// Opt-in strategy C ("Optimeret styring (avanceret)"). Mirrors
// engine/src/besscalc/optimal_economics.py; the API adds it only for tenants
// with optimal_dispatch and requests with strategies: [..., "optimal"].
import type { ApiClient } from "./api";
import type { Lang } from "./i18n";
import type { SimulationRequest, SimulationResult, TenantCatalog } from "./types";

export const OPTIMAL_EXTRA = { strategies: ["self_consumption", "price_optimized", "optimal"] };

type Simulate = (
  req: SimulationRequest,
  includeSensitivity?: boolean,
  language?: Lang,
) => Promise<SimulationResult>;

/** client.simulate, plus strategy C when the tenant offers it and `detailed`
 * (only the shown result; never the sizing sweep). */
export function withOptimal(
  client: ApiClient,
  catalog: TenantCatalog | null,
  detailed: boolean,
): Simulate {
  const on = detailed && !!catalog?.optimal_dispatch;
  return (req, sens, lang) => client.simulate(req, sens, lang, on ? OPTIMAL_EXTRA : {});
}
