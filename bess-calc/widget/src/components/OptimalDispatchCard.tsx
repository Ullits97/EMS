// Opt-in strategy C ("Optimeret styring (avanceret)"), shown only when the
// tenant enables optimal_dispatch and the API returned strategy "optimal".
import type { SimulationResult, StrategyEconomics } from "../types";
import { dkk, dkkInterval, paybackYearsText } from "../format";
import "../optimal.css";
import "../optimal"; // type augmentation (optimal_dispatch fields)

interface Props {
  result: SimulationResult;
  lifetime: number;
}

function year1(s: StrategyEconomics): string {
  const a = s.year1.savings_total_dkk;
  const b = s.year1_upper.savings_total_dkk;
  return dkkInterval(Math.min(a, b), Math.max(a, b));
}

function avg(s: StrategyEconomics): string {
  return dkkInterval(s.annual_savings_dkk_low, s.annual_savings_dkk_high) + "/år";
}

function payback(s: StrategyEconomics, lifetime: number): string {
  return paybackYearsText(s.payback_years_low, s.payback_years_high, `over ${lifetime} år`);
}

export function OptimalDispatchCard({ result, lifetime }: Props) {
  const report = result.optimal_dispatch;
  const a = result.strategies.self_consumption;
  const b = result.strategies.price_optimized;
  const c = result.strategies.optimal;
  if (!report || !c) return null;
  const columns = [a, b, c];
  const keys = ["self_consumption", "price_optimized", "optimal"];
  const capture =
    report.foresight_capture != null ? Math.round(report.foresight_capture * 100) : null;

  return (
    <section className="bc-optimal" aria-labelledby="bc-optimal-title">
      <h3 className="bc-section-title" id="bc-optimal-title">
        {c.label_da}
      </h3>
      <p className="bc-optimal-intro">
        Med optimeret styring planlægger batteriet sig selv hver dag kl. 13, når næste døgns
        elpriser offentliggøres. En matematisk optimering finder den billigste plan for de næste
        11–35 timer ud fra kendte priser, tariffer og afgifter samt prognoser for solceller og
        forbrug. Det kræver en styring, der understøtter prisplanlægning (fx via forhandlerens
        energistyring), og resultatet afhænger af hvor gode prognoserne er.
      </p>
      <div className="bc-table-wrap">
        <table className="bc-table">
          <thead>
            <tr>
              <th></th>
              {columns.map((s) => (
                <th key={s.strategy}>{s.label_da}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            <tr>
              <td>Besparelse år 1</td>
              {columns.map((s) => (
                <td key={s.strategy}>{year1(s)}</td>
              ))}
            </tr>
            <tr>
              <td>Gns. årlig besparelse ({lifetime} år)</td>
              {columns.map((s) => (
                <td key={s.strategy}>{avg(s)}</td>
              ))}
            </tr>
            <tr>
              <td>Tilbagebetalingstid</td>
              {columns.map((s) => (
                <td key={s.strategy}>{payback(s, lifetime)}</td>
              ))}
            </tr>
            <tr>
              <td>Nutidsværdi (NPV)</td>
              {columns.map((s) => (
                <td key={s.strategy}>{dkk(s.npv_dkk)}</td>
              ))}
            </tr>
            <tr>
              <td>Fulde cyklusser år 1</td>
              {keys.map((k) => (
                <td key={k}>{Math.round(report.cycles_year1[k] ?? 0).toLocaleString("da-DK")}</td>
              ))}
            </tr>
          </tbody>
        </table>
      </div>
      <p className="bc-hint">
        Teoretisk maksimum med perfekt kendskab til sol og forbrug:{" "}
        {dkk(report.year1_savings_perfect_dkk)} i år 1.
        {capture != null
          ? ` Optimeret styring med realistiske prognoser opnår ca. ${capture} % af den mulige merbesparelse i forhold til standardstyring.`
          : ""}
      </p>
    </section>
  );
}
