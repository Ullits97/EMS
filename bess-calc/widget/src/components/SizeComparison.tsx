import { useState } from "react";
import type { BatterySpec, SimulationResult } from "../types";
import { errorMessage } from "../api";
import { dkk, dkkInterval, num, paybackYearsText } from "../format";
import { type Dict, useT } from "../i18n";
import {
  marginalSentence,
  marginalSteps,
  selectNeighbourSizes,
  verdictText,
  type SizedResult,
} from "../sizeComparison";
import "./SizeComparison.css";

interface Props {
  /** Full tenant battery catalog. */
  products: BatterySpec[];
  /** The package shown in the result (recommended or chosen by the user). */
  selected: BatterySpec;
  selectedResult: SimulationResult;
  /** Results already simulated ("anbefal" mode), reused when present. */
  known: SizedResult[] | null;
  /** True when the selected package was recommended by the calculator. */
  recommended: boolean;
  /** Simulates one more catalog battery with the same household inputs. */
  simulate: (battery: BatterySpec) => Promise<SimulationResult>;
}

function capacityText(p: BatterySpec): string {
  return `${num(p.capacity_kwh, 1)} kWh / ${num(p.power_kw, 1)} kW`;
}

function savingsText(r: SimulationResult): string {
  const s = r.strategies.price_optimized;
  return dkkInterval(s.annual_savings_dkk_low, s.annual_savings_dkk_high);
}

function paybackText(t: Dict, p: BatterySpec, r: SimulationResult): string {
  const s = r.strategies.price_optimized;
  return paybackYearsText(s.payback_years_low, s.payback_years_high, t.paybackNever(p.lifetime_years));
}

function metrics(t: Dict): { label: string; value: (row: SizedResult) => string }[] {
  const tc = t.sizeCompare;
  return [
    { label: tc.metricCapacity, value: ({ product }) => capacityText(product) },
    { label: tc.metricPrice, value: ({ product }) => dkk(product.price_dkk_installed) },
    { label: tc.metricSavings, value: ({ result }) => savingsText(result) },
    { label: tc.metricPayback, value: ({ product, result }) => paybackText(t, product, result) },
    { label: tc.metricNpv, value: ({ result }) => dkk(result.strategies.price_optimized.npv_dkk) },
  ];
}

export function SizeComparison({
  products,
  selected,
  selectedResult,
  known,
  recommended,
  simulate,
}: Props) {
  const t = useT();
  const tc = t.sizeCompare;
  const [fetched, setFetched] = useState<Record<string, SimulationResult>>({});
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<unknown>(null);

  const sizes = selectNeighbourSizes(products, selected);
  if (sizes.length < 2) return null;

  const selectedLabel = recommended ? tc.recommended : tc.yourChoice;
  const lookup = (p: BatterySpec): SimulationResult | undefined =>
    p.name === selected.name
      ? selectedResult
      : (fetched[p.name] ?? known?.find((k) => k.product.name === p.name)?.result);
  const missing = sizes.filter((p) => !lookup(p));

  async function loadMissing(): Promise<void> {
    setLoading(true);
    setError(null);
    try {
      const runs = await Promise.all(missing.map(async (p) => [p.name, await simulate(p)] as const));
      setFetched((prev) => ({ ...prev, ...Object.fromEntries(runs) }));
    } catch (err) {
      setError(err);
    } finally {
      setLoading(false);
    }
  }

  const heading = <h3 className="bc-section-title">{tc.heading}</h3>;

  if (missing.length > 0) {
    return (
      <section className="bc-sc" aria-label={tc.ariaLabel}>
        {heading}
        <p className="bc-hint">
          {tc.intro(
            selected.name,
            missing.map((p) => p.name).join(tc.joinAnd),
          )}
        </p>
        <button
          type="button"
          className="bc-button bc-sc-load"
          onClick={loadMissing}
          disabled={loading}
          aria-busy={loading}
        >
          {loading ? tc.loading : tc.load}
        </button>
        {error ? (
          <p className="bc-error" role="alert">
            {errorMessage(error, t)}
          </p>
        ) : null}
      </section>
    );
  }

  const rows: SizedResult[] = sizes.map((product) => ({ product, result: lookup(product)! }));
  const steps = marginalSteps(rows);
  const isSelected = (p: BatterySpec) => p.name === selected.name;
  const metricList = metrics(t);

  const badge = (
    <span className="bc-sc-badge">
      <span aria-hidden="true">★ </span>
      {selectedLabel}
    </span>
  );

  return (
    <section className="bc-sc" aria-label={tc.ariaLabel}>
      {heading}

      {/* Desktop: one column per package. */}
      <div className="bc-sc-table-wrap">
        <table className="bc-sc-table">
          <caption className="bc-sc-sr-only">
            {tc.caption(rows.length, selected.name, selectedLabel)}
          </caption>
          <thead>
            <tr>
              <td />
              {rows.map(({ product }) => (
                <th
                  key={product.name}
                  scope="col"
                  className={isSelected(product) ? "bc-sc-selected" : undefined}
                >
                  <span className="bc-sc-name">{product.name}</span>
                  {isSelected(product) ? badge : null}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {metricList.map((metric) => (
              <tr key={metric.label}>
                <th scope="row">{metric.label}</th>
                {rows.map((row) => (
                  <td
                    key={row.product.name}
                    className={isSelected(row.product) ? "bc-sc-selected" : undefined}
                  >
                    {metric.value(row)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {/* Mobile (< 520 px): stacked cards. */}
      <ul className="bc-sc-cards">
        {rows.map((row) => (
          <li
            key={row.product.name}
            className={`bc-sc-card${isSelected(row.product) ? " bc-sc-card--selected" : ""}`}
          >
            <h4 className="bc-sc-card-title">
              <span className="bc-sc-name">{row.product.name}</span>
              {isSelected(row.product) ? badge : null}
            </h4>
            <dl>
              {metricList.map((metric) => (
                <div key={metric.label} className="bc-sc-card-row">
                  <dt>{metric.label}</dt>
                  <dd>{metric.value(row)}</dd>
                </div>
              ))}
            </dl>
          </li>
        ))}
      </ul>

      <h4 className="bc-sc-subtitle">{tc.upgradeTitle}</h4>
      <ul className="bc-sc-marginal">
        {steps.map((m) => (
          <li key={`${m.fromName}-${m.toName}`}>
            <span className="bc-sc-step">
              {m.fromName} → {m.toName}:
            </span>{" "}
            {marginalSentence(m, t)} {verdictText(m.verdict, t)}
          </li>
        ))}
      </ul>
      <p className="bc-hint">{tc.footnote}</p>
    </section>
  );
}
