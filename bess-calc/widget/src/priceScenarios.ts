// Price scenarios (low / middle / high intraday price volatility). The result
// page renders the regular calculation first; the scenarios come from a second
// request with scenario.price_scenarios = true (the server reuses the first
// calculation and only simulates the two extra price series).
import { useCallback, useRef, useState } from "react";
import type { ApiClient } from "./api";
import type { PriceScenario, PriceScenarios, SimulationRequest } from "./types";

export type ScenarioState =
  | { status: "idle" }
  | { status: "loading" }
  | { status: "done"; data: PriceScenarios }
  | { status: "error" };

const finite = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);

/** The request with the scenarios switched on (everything else unchanged). */
export function withPriceScenarios(request: SimulationRequest): SimulationRequest {
  return { ...request, scenario: { ...request.scenario, price_scenarios: true } };
}

/** Low, middle and high scenario, or null when the block is missing or malformed. */
export function scenarioTriple(
  block: PriceScenarios | null | undefined,
): [PriceScenario, PriceScenario, PriceScenario] | null {
  if (!block || !Array.isArray(block.scenarios)) return null;
  const find = (key: string) => block.scenarios.find((s) => s?.key === key);
  const low = find("low");
  const middle = find("middle");
  const high = find("high");
  return low && middle && high ? [low, middle, high] : null;
}

/** Lifetime-average annual savings of a strategy in a scenario (null if absent). */
export function scenarioAvg(s: PriceScenario, strategy = "price_optimized"): number | null {
  const v = s.strategies?.[strategy]?.annual_savings_dkk_avg;
  return finite(v) ? v : null;
}

/** "lav–høj: 2.693–2.985 kr./år" for the headline strategy, or null. */
export function scenarioRangeText(
  block: PriceScenarios | null | undefined,
  strategy = "price_optimized",
): string | null {
  const triple = scenarioTriple(block);
  if (!triple) return null;
  const low = scenarioAvg(triple[0], strategy);
  const high = scenarioAvg(triple[2], strategy);
  if (low === null || high === null) return null;
  const [a, b] = low <= high ? [low, high] : [high, low];
  const fmt = (v: number) => Math.round(v).toLocaleString("da-DK");
  return `lav–høj: ${fmt(a)}–${fmt(b)} kr./år`;
}

/** "×0,8" etc. for the volatility factor. */
export function factorText(factor: number): string {
  return finite(factor) ? `×${factor.toLocaleString("da-DK", { maximumFractionDigits: 2 })}` : "";
}

/**
 * Fetches the scenarios for the shown result. Only the latest load counts, so
 * a slow answer for an earlier calculation never overwrites a newer one.
 */
export function usePriceScenarios(client: ApiClient) {
  const [state, setState] = useState<ScenarioState>({ status: "idle" });
  const seq = useRef(0);
  const load = useCallback(
    (request: SimulationRequest) => {
      const id = ++seq.current;
      setState({ status: "loading" });
      client
        .simulate(withPriceScenarios(request))
        .then((result) => {
          if (id !== seq.current) return;
          setState(
            scenarioTriple(result.price_scenarios)
              ? { status: "done", data: result.price_scenarios as PriceScenarios }
              : { status: "error" },
          );
        })
        .catch(() => {
          if (id === seq.current) setState({ status: "error" });
        });
    },
    [client],
  );
  const reset = useCallback(() => {
    seq.current++;
    setState({ status: "idle" });
  }, []);
  return { state, load, reset };
}
