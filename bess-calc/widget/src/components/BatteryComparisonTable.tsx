import type { BatterySpec, SimulationResult } from "../types";
import { dkk, kwh } from "../format";
import { useT } from "../i18n";

interface Alternative {
  product: BatterySpec;
  result: SimulationResult;
}

interface Props {
  alternatives: Alternative[];
  selectedName: string;
}

export function BatteryComparisonTable({ alternatives, selectedName }: Props) {
  const t = useT();
  const rows = [...alternatives].sort(
    (a, b) =>
      b.result.strategies.price_optimized.npv_dkk - a.result.strategies.price_optimized.npv_dkk,
  );
  const npvValues = rows.map((r) => r.result.strategies.price_optimized.npv_dkk);
  const minNpv = Math.min(...npvValues);
  const maxNpv = Math.max(...npvValues);
  const npvRange = maxNpv - minNpv;

  return (
    <div className="bc-table-wrap">
      <table className="bc-table bc-table--stack">
        <thead>
          <tr>
            <th scope="col">{t.battery}</th>
            <th scope="col">{t.capacity}</th>
            <th scope="col">{t.priceInstalled}</th>
            <th scope="col">{t.npv}</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(({ product, result }) => {
            const npv = result.strategies.price_optimized.npv_dkk;
            const isSelected = product.name === selectedName;
            return (
              <tr key={product.name} className={isSelected ? "bc-row-recommended" : undefined}>
                <th scope="row">
                  {product.name}
                  {isSelected ? <span className="bc-badge">{t.recommended}</span> : null}
                </th>
                <td data-label={t.capacity}>{kwh(product.capacity_kwh)}</td>
                <td data-label={t.priceInstalled}>{dkk(product.price_dkk_installed)}</td>
                <td data-label={t.npv}>
                  <span className="bc-npv-cell">
                    {dkk(npv)}
                    <span className="bc-npv-bar-track" aria-hidden="true">
                      <span
                        className="bc-npv-bar-fill"
                        style={{
                          width: `${npvRange > 0 ? ((npv - minNpv) / npvRange) * 100 : 100}%`,
                        }}
                      />
                    </span>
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
