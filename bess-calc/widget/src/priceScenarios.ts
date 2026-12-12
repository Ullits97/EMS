// Price-year scenarios: the savings with the day-ahead prices of real
// historical years (normalised to the reference year's mean price). The result
// page renders the regular calculation first; the scenarios come from a second
// request with scenario.price_scenarios = true (the server reuses the first
// calculation and only simulates the extra price years).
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

export interface ScenarioGroups {
  /** Years that span the low–high range, ascending. */
  inRange: PriceScenario[];
  /** Years shown for comparison only (the 2022 energy crisis). */
  outside: PriceScenario[];
}

/** The price years split into range and comparison years, or null when the
 * block is missing or malformed. */
export function scenarioGroups(block: PriceScenarios | null | undefined): ScenarioGroups | null {
  if (!block || !Array.isArray(block.scenarios)) return null;
  const valid = block.scenarios.filter(
    (s): s is PriceScenario => !!s && finite(s.year) && typeof s.strategies === "object" && s.strategies !== null,
  );
  const byYear = (a: PriceScenario, b: PriceScenario) => a.year - b.year;
  const inRange = valid.filter((s) => s.in_range === true).sort(byYear);
  const outside = valid.filter((s) => s.in_range !== true).sort(byYear);
  return inRange.length ? { inRange, outside } : null;
}

/** Lifetime-average annual savings of a strategy in a scenario (null if absent). */
export function scenarioAvg(s: PriceScenario, strategy = "price_optimized"): number | null {
  const v = s.strategies?.[strategy]?.annual_savings_dkk_avg;
  return finite(v) ? v : null;
}

/** "lav–høj: 2.693–2.985 kr./år" (min and max over the range years) for the
 * headline strategy, or null. */
export function scenarioRangeText(
  block: PriceScenarios | null | undefined,
  strategy = "price_optimized",
): string | null {
  const groups = scenarioGroups(block);
  if (!groups) return null;
  const values = groups.inRange.map((s) => scenarioAvg(s, strategy));
  if (values.length < 2 || values.some((v) => v === null)) return null;
  const nums = values as number[];
  const fmt = (v: number) => Math.round(v).toLocaleString("da-DK");
  return `lav–høj: ${fmt(Math.min(...nums))}–${fmt(Math.max(...nums))} kr./år`;
}

/** "døgnudsving 0,70 kr./kWh" (mean daily spread after normalisation), or "". */
export function spreadText(spread: unknown): string {
  return finite(spread)
    ? `døgnudsving ${spread.toLocaleString("da-DK", { minimumFractionDigits: 2, maximumFractionDigits: 2 })} kr./kWh`
    : "";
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
            scenarioGroups(result.price_scenarios)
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
