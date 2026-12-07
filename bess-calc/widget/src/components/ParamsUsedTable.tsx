import type { AdvancedParam, AdvancedSimulationRequest } from "../advanced/types";
import { DSO_LABEL, fmtNum } from "./paramsFormat";

interface Props {
  effective: AdvancedSimulationRequest;
  used: AdvancedParam[];
}

const VALUE_LABEL: Record<string, string> = {
  self_consumption: "Standardstyring",
  price_optimized: "Prisoptimeret",
  low_2026_27: "Lav elafgift 2026-27",
  normalized_post_2027: "Normal elafgift",
  ...DSO_LABEL,
};

function usedValue(p: AdvancedParam): string {
  if (typeof p.value === "boolean") return p.value ? "Ja" : "Nej";
  if (typeof p.value === "number") {
    return p.unit === "kl." ? `kl. ${String(p.value).padStart(2, "0")}` : `${fmtNum(p.value)} ${p.unit}`.trim();
  }
  return VALUE_LABEL[p.value] ?? p.value;
}

/** Compact table of the parameters the engine actually used (effective input). */
export function ParamsUsedTable({ effective, used }: Props) {
  const b = effective.battery;
  const pv = effective.pv;
  const rows: [string, string][] = [
    ["Batteri", `${b.name} · ${fmtNum(b.capacity_kwh * b.depth_of_discharge)} kWh brugbar`],
    ["Maks. effekt", `${fmtNum(b.power_kw)} kW`],
    ["Virkningsgrad", `${fmtNum(b.roundtrip_efficiency * 100)} %`],
    ["Degradering", `${fmtNum(b.calendar_degradation_pct_yr)} %/år`],
    ["Investering batteri", `${fmtNum(b.price_dkk_installed)} kr.`],
    [
      "Solceller",
      pv
        ? `${fmtNum(pv.kwp)} kWp · ${pv.orientation} · ${pv.tilt_deg ?? 35}°` +
          (pv.price_dkk_installed ? ` · ${fmtNum(pv.price_dkk_installed)} kr.` : "")
        : "Ingen",
    ],
    ["Forbrug i alt", `${fmtNum(effective.consumption.annual_kwh)} kWh/år (${effective.consumption.profile})`],
    ["Net", `${effective.site.price_area} · ${DSO_LABEL[effective.site.dso] ?? effective.site.dso}`],
    ["Afgiftsscenarie", effective.scenario.tax_scenario],
    ["Levetid", `${b.lifetime_years} år`],
  ];
  return (
    <div className="bc-table-wrap">
      <table className="bc-table bc-adv-table">
        <caption className="bc-adv-sr">Parametre brugt</caption>
        <tbody>
          {rows.map(([k, v]) => (
            <tr key={k}>
              <th scope="row">{k}</th>
              <td>{v}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {used.length ? (
        <table className="bc-table bc-adv-table">
          <caption className="bc-adv-caption">Ændret i forhold til standard</caption>
          <tbody>
            {used.map((p) => (
              <tr key={p.key}>
                <th scope="row">{p.label_da}</th>
                <td>{usedValue(p)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <p className="bc-hint">Ingen parametre ændret i forhold til standard.</p>
      )}
    </div>
  );
}
