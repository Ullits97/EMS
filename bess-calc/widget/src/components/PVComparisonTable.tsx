import type { PVProduct, SimulationResult } from "../types";
import { dkk, kwp } from "../format";
import { useT } from "../i18n";

interface Alternative {
  product: PVProduct;
  result: SimulationResult;
}

interface Props {
  alternatives: Alternative[];
  selectedKwp: number;
}

// Ranked by the combined PV+battery package NPV (the battery is held fixed
// at the overall recommendation, so this shows "given that battery, which
// PV size is best") — the standalone PV-alone NPV is shown alongside as a
// second perspective, per the user's explicit ask to show both figures
// rather than picking just one.
export function PVComparisonTable({ alternatives, selectedKwp }: Props) {
  const t = useT();
  const packageNpv = (r: SimulationResult) => r.package_economics?.npv_dkk ?? 0;

  const rows = [...alternatives].sort((a, b) => packageNpv(b.result) - packageNpv(a.result));
  const npvValues = rows.map((r) => packageNpv(r.result));
  const minNpv = Math.min(...npvValues);
  const maxNpv = Math.max(...npvValues);
  const npvRange = maxNpv - minNpv;

  return (
    <div className="bc-table-wrap">
      <table className="bc-table bc-table--stack">
        <thead>
          <tr>
            <th scope="col">{t.pvSystem}</th>
            <th scope="col">{t.capacity}</th>
            <th scope="col">{t.priceInstalled}</th>
            <th scope="col">{t.npvPackage}</th>
            <th scope="col">{t.npvPvAlone}</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(({ product, result }) => {
            const npv = packageNpv(result);
            const isSelected = product.kwp === selectedKwp;
            return (
              <tr key={product.name} className={isSelected ? "bc-row-recommended" : undefined}>
                <th scope="row">
                  {product.name}
                  {isSelected ? <span className="bc-badge">{t.recommended}</span> : null}
                </th>
                <td data-label={t.capacity}>{kwp(product.kwp)}</td>
                <td data-label={t.priceInstalled}>{dkk(product.price_dkk_installed)}</td>
                <td data-label={t.npvPackage}>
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
                <td data-label={t.npvPvAlone}>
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
