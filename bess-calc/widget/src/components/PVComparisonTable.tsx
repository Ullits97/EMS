import type { PVProduct, SimulationResult } from "../types";
import { dkk, dkkInterval, num } from "../format";

interface Alternative {
  product: PVProduct;
  result: SimulationResult;
}

interface Props {
  alternatives: Alternative[];
  selectedKwp: number;
  avgLabel: string;
}

// Ranked by the combined PV+battery package NPV (the battery is held fixed
// at the overall recommendation, so this shows "given that battery, which
// PV size is best") — the standalone PV-alone NPV is shown alongside as a
// second perspective, per the user's explicit ask to show both figures
// rather than picking just one. Savings are the lifetime average per year,
// matching the headline cards.
export function PVComparisonTable({ alternatives, selectedKwp, avgLabel }: Props) {
  const packageNpv = (r: SimulationResult) => r.package_economics?.npv_dkk ?? 0;

  const rows = [...alternatives].sort((a, b) => packageNpv(b.result) - packageNpv(a.result));
  const npvValues = rows.map((r) => packageNpv(r.result));
  const minNpv = Math.min(...npvValues);
  const maxNpv = Math.max(...npvValues);
  const npvRange = maxNpv - minNpv;
  const savingsHead = `${avgLabel} (samlet pakke)`;

  return (
    <div
      className="bc-table-wrap"
      tabIndex={0}
      role="region"
      aria-label="Sammenligning af solcellestørrelser"
    >
      <table className="bc-table bc-table--stack">
        <thead>
          <tr>
            <th>Solcelleanlæg</th>
            <th>Kapacitet</th>
            <th>Pris installeret</th>
            <th>{savingsHead}</th>
            <th>Nutidsværdi (samlet pakke)</th>
            <th>Nutidsværdi (solceller alene)</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(({ product, result }) => {
            const npv = packageNpv(result);
            const isSelected = product.kwp === selectedKwp;
            const pkg = result.package_economics;
            return (
              <tr key={product.name} className={isSelected ? "bc-row-recommended" : undefined}>
                <td className="bc-cell-title">
                  {product.name}
                  {isSelected ? <span className="bc-badge">Valgt</span> : null}
                </td>
                <td data-label="Kapacitet">{num(product.kwp)} kWp</td>
                <td data-label="Pris installeret">{dkk(product.price_dkk_installed)}</td>
                <td data-label={savingsHead}>
                  {pkg
                    ? `${dkkInterval(pkg.annual_savings_dkk_low, pkg.annual_savings_dkk_high)}/år`
                    : "–"}
                </td>
                <td data-label="Nutidsværdi (samlet pakke)">
                  {dkk(npv)}
                  <span className="bc-npv-bar-track">
                    <span
                      className="bc-npv-bar-fill"
                      style={{ width: `${npvRange > 0 ? ((npv - minNpv) / npvRange) * 100 : 100}%` }}
                    />
                  </span>
                </td>
                <td data-label="Nutidsværdi (solceller alene)">
                  {result.pv_economics ? dkk(result.pv_economics.npv_dkk) : "–"}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
