import { co2Verdict, gPerKwh, kgPerYear, type Co2Estimate } from "../co2";
import "../co2.css";

interface Props {
  co2: Co2Estimate;
}

const ORDER = ["self_consumption", "price_optimized"];

function tone(kg: number): "up" | "down" | "zero" {
  const r = Math.round(kg);
  return r > 0 ? "up" : r < 0 ? "down" : "zero";
}

// Optional section, rendered only when the API returned a `co2` block
// (tenant flag `co2: true`). Negative = less CO2, positive = more CO2.
export function Co2Section({ co2 }: Props) {
  const strategies = ORDER.map((k) => co2.strategies[k]).filter(Boolean);
  if (strategies.length === 0) return null;

  return (
    <div className="bc-co2">
      {co2.synthetic ? (
        <div className="bc-callout bc-callout--warning">
          <span className="bc-callout-icon" aria-hidden="true">
            ⚠
          </span>
          <span>
            CO2-tallene bygger på syntetiske pladsholderdata og er kun til illustration.
          </span>
        </div>
      ) : null}

      <div className="bc-table-wrap">
        <table className="bc-table bc-co2-table">
          <thead>
            <tr>
              <th>Pr. år (år 1)</th>
              {strategies.map((s) => (
                <th key={s.strategy}>{s.label_da}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            <tr>
              <td>Drift af batteriet</td>
              {strategies.map((s) => (
                <td key={s.strategy}>
                  <span className={`bc-co2-value bc-co2-value--${tone(s.operational_kg_per_year)}`}>
                    {kgPerYear(s.operational_kg_per_year)}
                  </span>
                  <span className="bc-co2-verdict">{co2Verdict(s.operational_kg_per_year)}</span>
                </td>
              ))}
            </tr>
            <tr>
              <td>Lader ved gns.</td>
              {strategies.map((s) => (
                <td key={s.strategy}>{gPerKwh(s.avg_intensity_charge_g_per_kwh)}</td>
              ))}
            </tr>
            <tr>
              <td>Aflader ved gns.</td>
              {strategies.map((s) => (
                <td key={s.strategy}>{gPerKwh(s.avg_intensity_discharge_g_per_kwh)}</td>
              ))}
            </tr>
            <tr>
              <td>Produktion af batteriet</td>
              {strategies.map((s) => (
                <td key={s.strategy}>{kgPerYear(co2.embodied_kg_per_year)}</td>
              ))}
            </tr>
            <tr className="bc-co2-total">
              <td>I alt inkl. produktion</td>
              {strategies.map((s) => (
                <td key={s.strategy}>{kgPerYear(s.net_kg_per_year_incl_embodied)}</td>
              ))}
            </tr>
          </tbody>
        </table>
      </div>

      <p className="bc-hint">
        Minus betyder mindre CO2, plus betyder mere. Til sammenligning udleder husstandens køb af
        strøm fra nettet uden batteri ca.{" "}
        {Math.round(co2.baseline_import_kg_per_year).toLocaleString("da-DK")} kg CO2 om året.
        Produktionen af batteriet er sat til ca.{" "}
        {Math.round(co2.embodied_kg_total).toLocaleString("da-DK")} kg CO2, fordelt over{" "}
        {co2.lifetime_years} år.
      </p>

      <details className="bc-details">
        <summary>Sådan er CO2-tallet beregnet</summary>
        <ul>
          {co2.notes_da.map((n) => (
            <li key={n}>{n}</li>
          ))}
        </ul>
      </details>
    </div>
  );
}
