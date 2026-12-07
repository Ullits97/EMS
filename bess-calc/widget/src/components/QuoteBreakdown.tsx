import type { QuoteResult } from "../advanced/quote";
import { dkk, num } from "../format";
import { useT } from "../i18n";

interface Props {
  quote: QuoteResult;
  vatIncluded: boolean;
  customerView: boolean;
}

/** Cost breakdown; cost prices and margin only outside customer view. */
export function QuoteBreakdown({ quote, vatIncluded, customerView }: Props) {
  const t = useT().adv;
  return (
    <div className="bc-table-wrap">
      <table className="bc-table bc-adv-table">
        <caption className="bc-adv-sr">{t.quoteCaption}</caption>
        <tbody>
          {customerView
            ? null
            : quote.lines
                .filter((l) => l.costDkk > 0)
                .map((l) => (
                  <tr key={l.key}>
                    <td>{t.quoteLines[l.key] ?? l.label}</td>
                    <td className="bc-num">{dkk(l.costDkk)}</td>
                  </tr>
                ))}
          {customerView ? null : (
            <tr>
              <td>{t.costTotal}</td>
              <td className="bc-num">{dkk(quote.costTotalDkk)}</td>
            </tr>
          )}
          <tr>
            <td>{t.priceExVat}</td>
            <td className="bc-num">{dkk(quote.saleExVatDkk)}</td>
          </tr>
          {quote.discountDkk > 0 ? (
            <tr>
              <td>{t.discount}</td>
              <td className="bc-num">−{dkk(quote.discountDkk)}</td>
            </tr>
          ) : null}
          {vatIncluded ? (
            <tr>
              <td>{t.vat}</td>
              <td className="bc-num">{dkk(quote.vatDkk)}</td>
            </tr>
          ) : null}
          <tr className="bc-adv-total-row">
            <td>{t.total(vatIncluded ? t.inclVat : t.exclVat)}</td>
            <td className="bc-num">{dkk(quote.customerTotalDkk)}</td>
          </tr>
          {customerView ? null : (
            <tr className="bc-adv-margin-row">
              <td>{t.marginRow}</td>
              <td className="bc-num">
                {dkk(quote.marginDkk)} · {num(quote.marginPctEffective, 1)} %
              </td>
            </tr>
          )}
        </tbody>
      </table>
    </div>
  );
}
