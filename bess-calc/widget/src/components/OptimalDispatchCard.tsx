// Opt-in strategy C ("Optimeret styring (avanceret)"), shown only when the
// tenant enables optimal_dispatch and the API returned strategy "optimal".
import type { SimulationResult, StrategyEconomics } from "../types";
import { dkk, dkkInterval, num, paybackYearsText } from "../format";
import { strategyLabel, useT } from "../i18n";
import "../optimal.css";

interface Props {
  result: SimulationResult;
  lifetime: number;
}

const KEYS = ["self_consumption", "price_optimized", "optimal"] as const;

function year1(s: StrategyEconomics): string {
  const a = s.year1.savings_total_dkk;
  const b = s.year1_upper.savings_total_dkk;
  return dkkInterval(Math.min(a, b), Math.max(a, b));
}

export function OptimalDispatchCard({ result, lifetime }: Props) {
  const tAll = useT();
  const t = tAll.optimal;
  const report = result.optimal_dispatch;
  const c = result.strategies.optimal;
  if (!report || !c) return null;
  const columns = KEYS.map((k) => result.strategies[k]);
  const capture =
    report.foresight_capture != null ? Math.round(report.foresight_capture * 100) : null;

  return (
    <section className="bc-optimal" aria-labelledby="bc-optimal-title">
      <h3 className="bc-section-title" id="bc-optimal-title">
        {strategyLabel(tAll, c)}
      </h3>
      <p className="bc-optimal-intro">{t.intro}</p>
      <div className="bc-table-wrap">
        <table className="bc-table">
          <thead>
            <tr>
              <th></th>
              {columns.map((s) => (
                <th key={s.strategy}>{strategyLabel(tAll, s)}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            <tr>
              <td>{t.year1}</td>
              {columns.map((s) => (
                <td key={s.strategy}>{year1(s)}</td>
              ))}
            </tr>
            <tr>
              <td>{t.avg(lifetime)}</td>
              {columns.map((s) => (
                <td key={s.strategy}>
                  {t.perYear(dkkInterval(s.annual_savings_dkk_low, s.annual_savings_dkk_high))}
                </td>
              ))}
            </tr>
            <tr>
              <td>{t.payback}</td>
              {columns.map((s) => (
                <td key={s.strategy}>
                  {paybackYearsText(s.payback_years_low, s.payback_years_high, tAll.paybackNever(lifetime))}
                </td>
              ))}
            </tr>
            <tr>
              <td>{t.npv}</td>
              {columns.map((s) => (
                <td key={s.strategy}>{dkk(s.npv_dkk)}</td>
              ))}
            </tr>
            <tr>
              <td>{t.cycles}</td>
              {KEYS.map((k) => (
                <td key={k}>{num(report.cycles_year1[k] ?? 0)}</td>
              ))}
            </tr>
          </tbody>
        </table>
      </div>
      <p className="bc-hint">
        {t.perfect(dkk(report.year1_savings_perfect_dkk))}
        {capture != null ? " " + t.capture(String(capture)) : ""}
      </p>
    </section>
  );
}
