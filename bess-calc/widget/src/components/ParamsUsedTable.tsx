import type { AdvancedParam, AdvancedSimulationRequest } from "../advanced/types";
import { dkk } from "../format";
import { useT, type Dict } from "../i18n";
import { DSO_LABEL, fmtNum } from "./paramsFormat";

interface Props {
  effective: AdvancedSimulationRequest;
  used: AdvancedParam[];
}

function valueLabel(t: Dict, value: string): string {
  if (value === "self_consumption" || value === "price_optimized") return t.strategies[value];
  if (value === "low_2026_27" || value === "normalized_post_2027") return t.taxScenarios[value];
  return DSO_LABEL[value] ?? value;
}

function usedValue(t: Dict, p: AdvancedParam): string {
  if (typeof p.value === "boolean") return p.value ? t.adv.yes : t.adv.no;
  if (typeof p.value === "number") {
    // The engine sends no unit for clock hours (charging window).
    return p.key.endsWith("_hour") ? t.adv.hour(String(p.value).padStart(2, "0")) : `${fmtNum(p.value)} ${p.unit}`.trim();
  }
  return valueLabel(t, p.value);
}

/** Compact table of the parameters the engine actually used (effective input). */
export function ParamsUsedTable({ effective, used }: Props) {
  const t = useT();
  const a = t.adv;
  const b = effective.battery;
  const pv = effective.pv;
  const u = a.units;
  const tax = effective.scenario.tax_scenario ?? "low_2026_27";
  const rows: [string, string][] = [
    [a.paramsBattery, `${b.name} · ${a.paramsUsable(fmtNum(b.capacity_kwh * b.depth_of_discharge))}`],
    [a.paramsPower, `${fmtNum(b.power_kw)} kW`],
    [a.paramsEfficiency, `${fmtNum(b.roundtrip_efficiency * 100)} %`],
    [a.paramsDegradation, `${fmtNum(b.calendar_degradation_pct_yr ?? 1.5)} ${u.pct_yr}`],
    [a.paramsInvestment, dkk(b.price_dkk_installed)],
    [
      a.paramsPv,
      pv
        ? `${fmtNum(pv.kwp)} kWp · ${pv.orientation} · ${pv.tilt_deg ?? 35}°` +
          (pv.price_dkk_installed ? ` · ${dkk(pv.price_dkk_installed)}` : "")
        : a.paramsNone,
    ],
    [a.paramsConsumption, `${fmtNum(effective.consumption.annual_kwh)} ${u.kwh_yr} (${effective.consumption.profile})`],
    [a.paramsGrid, `${effective.site.price_area} · ${DSO_LABEL[effective.site.dso] ?? effective.site.dso}`],
    [a.paramsTax, valueLabel(t, tax)],
    [a.paramsLifetime, `${b.lifetime_years ?? 15} ${u.years}`],
  ];
  return (
    <div className="bc-table-wrap">
      <table className="bc-table bc-adv-table">
        <caption className="bc-adv-sr">{a.paramsCaption}</caption>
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
          <caption className="bc-adv-caption">{a.paramsChanged}</caption>
          <tbody>
            {used.map((p) => (
              <tr key={p.key}>
                <th scope="row">{p.label || p.label_da}</th>
                <td>{usedValue(t, p)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <p className="bc-hint">{a.paramsNoneChanged}</p>
      )}
    </div>
  );
}
