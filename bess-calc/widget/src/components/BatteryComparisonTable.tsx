import type { BatterySpec, SimulationResult } from "../types";
import { dkk, num } from "../format";
import { avgSavingsText } from "../savings";

interface Alternative {
  product: BatterySpec;
  result: SimulationResult;
}

interface Props {
  alternatives: Alternative[];
  selectedName: string;
  avgLabel: string;
}

export function BatteryComparisonTable({ alternatives, selectedName, avgLabel }: Props) {
  const rows = [...alternatives].sort(
    (a, b) =>
      b.result.strategies.price_optimized.npv_dkk - a.result.strategies.price_optimized.npv_dkk,
  );
  const npvValues = rows.map((r) => r.result.strategies.price_optimized.npv_dkk);
  const minNpv = Math.min(...npvValues);
  const maxNpv = Math.max(...npvValues);
  const npvRange = maxNpv - minNpv;

  return (
    <div
      className="bc-table-wrap"
      tabIndex={0}
      role="region"
      aria-label="Sammenligning af batteristørrelser"
    >
      <table className="bc-table bc-table--stack">
        <thead>
          <tr>
            <th>Batteri</th>
            <th>Kapacitet</th>
            <th>Pris installeret</th>
            <th>{avgLabel}</th>
            <th>Nutidsværdi (NPV)</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(({ product, result }) => {
            const npv = result.strategies.price_optimized.npv_dkk;
            const isSelected = product.name === selectedName;
            return (
              <tr key={product.name} className={isSelected ? "bc-row-recommended" : undefined}>
                <td className="bc-cell-title">
                  {product.name}
                  {isSelected ? <span className="bc-badge">Valgt</span> : null}
                </td>
                <td data-label="Kapacitet">{num(product.capacity_kwh)} kWh</td>
                <td data-label="Pris installeret">{dkk(product.price_dkk_installed)}</td>
                <td data-label={avgLabel}>
                  {avgSavingsText(result.strategies.price_optimized)}
                </td>
                <td data-label="Nutidsværdi (NPV)">
                  {dkk(npv)}
                  <span className="bc-npv-bar-track">
                    <span
                      className="bc-npv-bar-fill"
                      style={{ width: `${npvRange > 0 ? ((npv - minNpv) / npvRange) * 100 : 100}%` }}
                    />
                  </span>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
