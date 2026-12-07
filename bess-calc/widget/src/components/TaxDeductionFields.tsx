import type { TaxDeductionChoice, TaxDeductionOffer } from "../taxDeductionTypes";
import { InfoTooltip } from "./InfoTooltip";
import "../taxDeduction.css";

interface Props {
  offer: TaxDeductionOffer;
  value: TaxDeductionChoice;
  onChange: (value: TaxDeductionChoice) => void;
}

const kr = (v: number): string => `${Math.round(v).toLocaleString("da-DK")} kr.`;

// Opt-in input block, only rendered when the tenant has `tax_deduction: true`.
export function TaxDeductionFields({ offer, value, onChange }: Props) {
  const adultOptions = Array.from({ length: offer.max_adults }, (_, i) => i + 1);
  return (
    <fieldset className="bc-fieldset bc-td-fieldset">
      <legend className="bc-legend">Fradrag og tilskud</legend>

      <div className="bc-field">
        <label className="bc-check">
          <input
            type="checkbox"
            checked={value.haandvaerkerfradrag}
            onChange={(e) => onChange({ ...value, haandvaerkerfradrag: e.target.checked })}
          />{" "}
          Medregn håndværkerfradrag
          <InfoTooltip id="bc-tip-td" label="Forklaring: håndværkerfradrag">
            Arbejdslønnen (ikke materialer) kan give fradrag på op til ca.{" "}
            {kr(offer.cap_per_person_dkk)} pr. voksen pr. år. Fradraget er værd ca.{" "}
            {Math.round(offer.tax_value_rate * 100)}% af beløbet. Vi skønner, at arbejdslønnen
            udgør {Math.round(offer.labour_share_battery * 100)}% af batteriprisen og{" "}
            {Math.round(offer.labour_share_pv * 100)}% af solcelleprisen.
          </InfoTooltip>
        </label>
      </div>

      {value.haandvaerkerfradrag ? (
        <div className="bc-field">
          <label className="bc-label" htmlFor="bc-td-adults">
            Antal voksne i husstanden
          </label>
          <select
            id="bc-td-adults"
            className="bc-input"
            value={value.adults}
            onChange={(e) => onChange({ ...value, adults: parseInt(e.target.value, 10) })}
          >
            {adultOptions.map((n) => (
              <option key={n} value={n}>
                {n} {n === 1 ? "voksen" : "voksne"}
              </option>
            ))}
          </select>
          <p className="bc-hint">
            Fradraget gælder pr. person over 18 år i husstanden, der selv betaler en del af
            arbejdet.
          </p>
        </div>
      ) : null}

      {offer.subsidies.length > 0 ? (
        <ul className="bc-td-subsidies">
          {offer.subsidies.map((s) => (
            <li key={s.label_da}>
              {s.label_da}:{" "}
              {[
                s.amount_dkk > 0 ? kr(s.amount_dkk) : null,
                s.pct_of_battery_price > 0 ? `${s.pct_of_battery_price}% af batteriprisen` : null,
              ]
                .filter(Boolean)
                .join(" + ")}{" "}
              trækkes fra batteriprisen
            </li>
          ))}
        </ul>
      ) : null}

      <p className="bc-td-disclaimer">
        Vejledende skøn — ikke skatterådgivning. Det er ikke afklaret, om et batteri giver ret
        til håndværkerfradrag; offentlige kilder tyder på, at det kun gælder sammen med
        solceller. Satserne er ikke verificeret. Tjek reglerne på skat.dk.
      </p>
    </fieldset>
  );
}
