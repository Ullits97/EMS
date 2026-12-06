import { useState } from "react";
import type { BatterySpec, SimulationResult } from "../types";
import { dkk, paybackYearsText } from "../format";
import {
  VERDICT_TEXT,
  marginalSentence,
  marginalSteps,
  selectNeighbourSizes,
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
  /** Badge text for the selected package, e.g. "Anbefalet" or "Dit valg". */
  selectedLabel: string;
  /** Simulates one more catalog battery with the same household inputs. */
  simulate: (battery: BatterySpec) => Promise<SimulationResult>;
}

function capacityText(p: BatterySpec): string {
  const n = (v: number) => v.toLocaleString("da-DK", { maximumFractionDigits: 1 });
  return `${n(p.capacity_kwh)} kWh / ${n(p.power_kw)} kW`;
}

function savingsText(r: SimulationResult): string {
  const s = r.strategies.price_optimized;
  const low = Math.round(s.annual_savings_dkk_low);
  const high = Math.round(s.annual_savings_dkk_high);
  if (Math.abs(high - low) < 50) return `ca. ${dkk(low)}`;
  return `${low.toLocaleString("da-DK")}–${dkk(high)}`;
}

function paybackText(p: BatterySpec, r: SimulationResult): string {
  const s = r.strategies.price_optimized;
  return paybackYearsText(
    s.payback_years_low,
    s.payback_years_high,
    `Ikke inden for ${p.lifetime_years} år`,
  );
}

const METRICS: { label: string; value: (row: SizedResult) => string }[] = [
  { label: "Kapacitet / effekt", value: ({ product }) => capacityText(product) },
  { label: "Pris installeret", value: ({ product }) => dkk(product.price_dkk_installed) },
  { label: "Besparelse pr. år", value: ({ result }) => savingsText(result) },
  { label: "Tilbage\u00ADbetalingstid", value: ({ product, result }) => paybackText(product, result) },
  {
    label: "Nutidsværdi (NPV)",
    value: ({ result }) => dkk(result.strategies.price_optimized.npv_dkk),
  },
];

export function SizeComparison({
  products,
  selected,
  selectedResult,
  known,
  selectedLabel,
  simulate,
}: Props) {
  const [fetched, setFetched] = useState<Record<string, SimulationResult>>({});
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const sizes = selectNeighbourSizes(products, selected);
  if (sizes.length < 2) return null;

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
      setError((err as Error).message);
    } finally {
      setLoading(false);
    }
  }

  const heading = <h3 className="bc-section-title">Hvad hvis du vælger mindre eller større?</h3>;

  if (missing.length > 0) {
    return (
      <section className="bc-sc" aria-label="Sammenligning af batteristørrelser">
        {heading}
        <p className="bc-hint">
          Se {selected.name} side om side med{" "}
          {missing.map((p) => p.name).join(" og ")} beregnet for din husstand.
        </p>
        <button
          type="button"
          className="bc-button bc-sc-load"
          onClick={loadMissing}
          disabled={loading}
          aria-busy={loading}
        >
          {loading ? "Beregner…" : "Sammenlign batteristørrelser"}
        </button>
        {error ? (
          <p className="bc-error" role="alert">
            {error}
          </p>
        ) : null}
      </section>
    );
  }

  const rows: SizedResult[] = sizes.map((product) => ({ product, result: lookup(product)! }));
  const steps = marginalSteps(rows);
  const isSelected = (p: BatterySpec) => p.name === selected.name;

  const badge = (
    <span className="bc-sc-badge">
      <span aria-hidden="true">★ </span>
      {selectedLabel}
    </span>
  );

  return (
    <section className="bc-sc" aria-label="Sammenligning af batteristørrelser">
      {heading}

      {/* Desktop: one column per package. */}
      <div className="bc-sc-table-wrap">
        <table className="bc-sc-table">
          <caption className="bc-sc-sr-only">
            Sammenligning af {rows.length} batteristørrelser med prisoptimeret styring.{" "}
            {selected.name} er markeret som {selectedLabel.toLowerCase()}.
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
            {METRICS.map((metric) => (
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
              {METRICS.map((metric) => (
                <div key={metric.label} className="bc-sc-card-row">
                  <dt>{metric.label}</dt>
                  <dd>{metric.value(row)}</dd>
                </div>
              ))}
            </dl>
          </li>
        ))}
      </ul>

      <h4 className="bc-sc-subtitle">Merværdi ved at opgradere</h4>
      <ul className="bc-sc-marginal">
        {steps.map((m) => (
          <li key={`${m.fromName}-${m.toName}`}>
            <span className="bc-sc-step">
              {m.fromName} → {m.toName}:
            </span>{" "}
            {marginalSentence(m)} {VERDICT_TEXT[m.verdict]}
          </li>
        ))}
      </ul>
      <p className="bc-hint">
        Besparelser over levetiden er summen af de årlige besparelser (ikke tilbagediskonteret).
        Nutidsværdien tager højde for renten.
      </p>
    </section>
  );
}
