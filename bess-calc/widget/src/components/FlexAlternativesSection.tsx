import type { FlexAlternativesResult, FlexOption } from "../flexAlternativesTypes";
import { dkk, dkkInterval, paybackYearsText } from "../format";
import "../flexAlternatives.css";

interface Props {
  flex: FlexAlternativesResult;
  lifetimeYears: number;
}

function paybackText(o: FlexOption, lifetimeYears: number): string {
  if (o.cost_dkk <= 0) return "Straks (ingen udgift)";
  return paybackYearsText(o.payback_years_low, o.payback_years_high, `over ${lifetimeYears} år`);
}

function costText(o: FlexOption): string {
  return o.cost_dkk <= 0 ? "0 kr." : dkk(o.cost_dkk);
}

// Optional section, shown only when the tenant enables `flex_alternatives`
// (the widget then asks the API for the analysis). Collapsed by default so
// it never pushes the battery result off screen.
export function FlexAlternativesSection({ flex, lifetimeYears }: Props) {
  const flexRows = [flex.ev_smart_charging, flex.heat_pump_smart_control];
  const rows: FlexOption[] = [
    ...flexRows.filter((o) => o.applicable),
    ...(flex.flex_total ? [flex.flex_total] : []),
    flex.battery_alone,
    ...(flex.battery_after_flex ? [flex.battery_after_flex] : []),
  ];
  const notApplicable = flexRows.filter((o) => !o.applicable);

  return (
    <details className="bc-details bc-flex">
      <summary>Billigere alternativer</summary>
      <p
        className={
          flex.flex_captures_most_value
            ? "bc-flex-summary bc-flex-summary--honest"
            : "bc-flex-summary"
        }
      >
        {flex.summary_da}
      </p>

      {flex.applicable ? (
        <div className="bc-table-wrap">
          <table className="bc-table bc-flex-table">
            <thead>
              <tr>
                <th>Alternativ</th>
                <th>Besparelse pr. år</th>
                <th>Udgift</th>
                <th>Tilbagebetaling</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((o) => (
                <tr
                  key={o.key}
                  className={o.key.startsWith("battery") ? "bc-flex-row--battery" : undefined}
                >
                  <td>
                    <span className="bc-flex-label">{o.label_da}</span>
                    <span className="bc-flex-note">{o.note_da}</span>
                  </td>
                  <td data-label="Besparelse pr. år">
                    {dkkInterval(o.annual_savings_dkk_low, o.annual_savings_dkk_high)}
                  </td>
                  <td data-label="Udgift">{costText(o)}</td>
                  <td data-label="Tilbagebetaling">{paybackText(o, lifetimeYears)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}

      {flex.applicable && notApplicable.length > 0 ? (
        <p className="bc-hint">
          Ikke relevant for dig: {notApplicable.map((o) => o.note_da).join(" ")}
        </p>
      ) : null}

      <ul>
        {flex.assumptions.map((a) => (
          <li key={a}>{a}</li>
        ))}
      </ul>
    </details>
  );
}
