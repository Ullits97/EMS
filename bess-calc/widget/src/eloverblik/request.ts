// Maps an uploaded custom load to the request's consumption fields
// (engine/src/besscalc/custom_load.py) depending on the customer's PV answer.

import type { PvChoice } from "../components/PvOwnershipRadios";
import type { CustomLoad } from "./align";

export interface CustomLoadFields {
  series_kwh: number[];
  export_series_kwh?: number[];
  series_net_of_pv?: boolean;
}

export type PvHandling =
  | "gross" // no PV in the data: series used as it is
  | "net_with_export" // gross load reconstructed from import, export and modelled PV
  | "net_without_export" // import only: PV surplus not credited (lower bound)
  | "export_ignored"; // export point uploaded but no existing PV declared

export function pvHandling(load: CustomLoad, pvChoice: PvChoice, pvAllPeriod: boolean): PvHandling {
  if (pvChoice !== "existing") return load.exportSeriesKwh ? "export_ignored" : "gross";
  if (load.exportSeriesKwh) return "net_with_export";
  return pvAllPeriod ? "net_without_export" : "gross";
}

export function customLoadFields(load: CustomLoad, handling: PvHandling): CustomLoadFields {
  if (handling === "net_with_export") {
    return { series_kwh: load.seriesKwh, export_series_kwh: load.exportSeriesKwh! };
  }
  if (handling === "net_without_export") return { series_kwh: load.seriesKwh, series_net_of_pv: true };
  return { series_kwh: load.seriesKwh };
}
