import type { QuoteResult } from "../advanced/quote";
import { dkk } from "../format";

interface Props {
  quote: QuoteResult;
  vatIncluded: boolean;
  customerView: boolean;
}

/** Cost breakdown; cost prices and margin only outside customer view. */
export function QuoteBreakdown({ quote, vatIncluded, customerView }: Props) {
  return (
    <div className="bc-table-wrap">
      <table className="bc-table bc-adv-table">
        <caption className="bc-adv-sr">Tilbud</caption>
        <tbody>
          {customerView
            ? null
            : quote.lines
                .filter((l) => l.costDkk > 0)
                .map((l) => (
                  <tr key={l.key}>
                    <td>{l.label}</td>
                    <td className="bc-num">{dkk(l.costDkk)}</td>
                  </tr>
                ))}
          {customerView ? null : (
            <tr>
              <td>Kostpris i alt (ekskl. moms)</td>
              <td className="bc-num">{dkk(quote.costTotalDkk)}</td>
            </tr>
          )}
          <tr>
            <td>Pris ekskl. moms</td>
            <td className="bc-num">{dkk(quote.saleExVatDkk)}</td>
          </tr>
          {quote.discountDkk > 0 ? (
            <tr>
              <td>Rabat</td>
              <td className="bc-num">−{dkk(quote.discountDkk)}</td>
            </tr>
          ) : null}
          {vatIncluded ? (
            <tr>
              <td>Moms (25 %)</td>
              <td className="bc-num">{dkk(quote.vatDkk)}</td>
            </tr>
          ) : null}
          <tr className="bc-adv-total-row">
            <td>Samlet pris {vatIncluded ? "inkl. moms" : "ekskl. moms"}</td>
            <td className="bc-num">{dkk(quote.customerTotalDkk)}</td>
          </tr>
          {customerView ? null : (
            <tr className="bc-adv-margin-row">
              <td>Avance (kun installatør)</td>
              <td className="bc-num">
                {dkk(quote.marginDkk)} ·{" "}
                {quote.marginPctEffective.toLocaleString("da-DK", { maximumFractionDigits: 1 })} %
              </td>
            </tr>
          )}
        </tbody>
      </table>
    </div>
  );
}
