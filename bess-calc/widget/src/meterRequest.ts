// Request helpers for the optional meter data upload (keeps App.tsx hooks small).
import type { SimulationRequest, SimulationResult } from "./types";

type Consumption = SimulationRequest["consumption"];

/** Attach the own-meter series; the engine derives annual_kwh from its sum.
 * Values are sent at Wh precision (meters report whole Wh), which keeps a
 * 35040-value 15-min series below the API's default 256 KB body limit. */
export function withMeterSeries(consumption: Consumption, series?: number[]): Consumption {
  if (!series) return consumption;
  const wire = series.map((v) => Math.round(v * 1000) / 1000);
  const total = wire.reduce((a, b) => a + b, 0);
  return { ...consumption, annual_kwh: total, consumption_series: wire };
}

/** Drop the per-hour series before a lead is stored: the installer gets the
 * annual figure (input_echo.consumption.annual_kwh), not the household's
 * hourly profile. */
export function withoutMeterSeries(result: SimulationResult): {
  request: SimulationRequest;
  result: SimulationResult;
} {
  const strip = (r: SimulationRequest): SimulationRequest => {
    if (!r.consumption.consumption_series) return r;
    const { consumption_series: _dropped, ...consumption } = r.consumption;
    return { ...r, consumption };
  };
  const request = strip(result.input_echo);
  return { request, result: { ...result, input_echo: request } };
}
