// Overblik: opt-in "Systemydelser via aggregator" (ancillary hook).
import { ANCILLARY_MARKETS, DEFAULT_MARKET, type PriceArea } from "../ancillary";
import { InfoTooltip } from "./InfoTooltip";

interface Props {
  checked: boolean;
  onChange: (checked: boolean) => void;
  priceArea: PriceArea | null; // from the postcode; null until it is known
}

export function AncillaryToggle({ checked, onChange, priceArea }: Props) {
  const market = priceArea ? ANCILLARY_MARKETS.find((m) => m.id === DEFAULT_MARKET[priceArea]) : null;
  return (
    <div className="bc-field bc-anc-toggle">
      <label className="bc-check" htmlFor="bc-ancillary">
        <input
          id="bc-ancillary"
          type="checkbox"
          checked={checked}
          onChange={(e) => onChange(e.target.checked)}
        />{" "}
        Systemydelser via aggregator
        <InfoTooltip id="bc-tip-ancillary" label="Forklaring: systemydelser">
          En privat husstand kan ikke selv sælge systemydelser til Energinet (mindste bud er
          0,1–1 MW). Det kan kun ske gennem en aggregator, der samler mange batterier. Du får en
          del af betalingen, men en del af batteriets effekt og kapacitet er reserveret og kan
          ikke bruges til din egen besparelse.
        </InfoTooltip>
      </label>
      {checked ? (
        <p className="bc-hint">
          {market
            ? `Beregnes som ${market.label} i ${priceArea} med standardvilkår (aggregatoren beholder 25 %). `
            : "Markedet afhænger af dit elområde (DK1: FCR, DK2: FCR-D). "}
          Kræver en aftale med en aggregator og et batteri, som den understøtter. Priserne er
          faldet kraftigt de seneste år, så indtægten er usikker.
        </p>
      ) : null}
    </div>
  );
}
