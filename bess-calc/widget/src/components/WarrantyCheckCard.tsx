import type { StrategyWarranty, WarrantyCheck } from "../warranty";

interface Props {
  warranty: WarrantyCheck;
}

const num = (v: number, digits = 0): string =>
  v.toLocaleString("da-DK", { minimumFractionDigits: digits, maximumFractionDigits: digits });

function termsText(w: WarrantyCheck): string {
  const parts = [`${w.terms.years} år`];
  if (w.terms.cycles != null) {
    const mwh = (w.terms.cycles * w.usable_capacity_kwh) / 1000;
    parts.push(`${num(w.terms.cycles)} fulde cyklusser (≈ ${num(mwh, 1)} MWh)`);
  }
  if (w.terms.throughput_mwh != null) parts.push(`${num(w.terms.throughput_mwh, 1)} MWh gennemløb`);
  let text =
    parts.length > 1
      ? `${parts[0]} eller ${parts.slice(1).join(" / ")}, alt efter hvad der kommer først`
      : parts[0];
  if (w.terms.end_capacity_pct != null) {
    text += ` · mindst ${num(w.terms.end_capacity_pct)}% kapacitet ved udløb`;
  }
  return text;
}

function statusText(s: StrategyWarranty, years: number, hasLimit: boolean): string {
  if (!hasLimit) return "Kun tidsbegrænset garanti";
  if (s.expires_by_throughput && s.years_until_limit != null) {
    return `Udløber efter ca. ${num(s.years_until_limit, 1)} år`;
  }
  return `Holder alle ${years} år`;
}

// Order: standard first, price-optimized second (same as the strategy table).
const ORDER = ["self_consumption", "price_optimized"];

export function WarrantyCheckCard({ warranty }: Props) {
  const rows = ORDER.map((k) => warranty.strategies[k]).filter(Boolean);
  const hasLimit = warranty.throughput_limit_mwh != null;
  const years = warranty.terms.years;

  return (
    <div className="bc-warranty">
      <p className="bc-hint">
        Garanti for {warranty.product_name}: {termsText(warranty)}.
      </p>
      {warranty.warnings_da.map((w) => (
        <div key={w} className="bc-callout bc-callout--warning">
          <span className="bc-callout-icon" aria-hidden="true">
            ⚠
          </span>
          <span>{w}</span>
        </div>
      ))}
      <div className="bc-table-wrap">
        <table className="bc-table">
          <thead>
            <tr>
              <th></th>
              {rows.map((s) => (
                <th key={s.strategy}>{s.label_da}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            <tr>
              <td>Fulde cyklusser pr. år</td>
              {rows.map((s) => (
                <td key={s.strategy}>ca. {num(s.equivalent_full_cycles_per_year)}</td>
              ))}
            </tr>
            <tr>
              <td>Gennemløb over {years} år</td>
              {rows.map((s) => (
                <td key={s.strategy}>{num(s.throughput_mwh_warranty_period, 1)} MWh</td>
              ))}
            </tr>
            <tr>
              <td>Garantien</td>
              {rows.map((s) => (
                <td key={s.strategy}>
                  {s.expires_by_throughput ? (
                    <strong>⚠ {statusText(s, years, hasLimit)}</strong>
                  ) : (
                    statusText(s, years, hasLimit)
                  )}
                </td>
              ))}
            </tr>
          </tbody>
        </table>
      </div>
      <p className="bc-hint">{warranty.method_note_da}</p>
    </div>
  );
}
