import type { CapacityTariffResult } from "../capacityTariff";
import { dkk } from "../format";

interface Props {
  scenario: CapacityTariffResult | undefined;
}

// Result line for the optional, hypothetical capacity-tariff scenario.
export function CapacityTariffNote({ scenario }: Props) {
  if (!scenario) return null;
  const b = scenario.strategies.price_optimized;
  const low = Math.min(scenario.extra_savings_dkk_low, scenario.extra_savings_dkk_high);
  const high = Math.max(scenario.extra_savings_dkk_low, scenario.extra_savings_dkk_high);
  const positive = high > 0;
  const lowShown = Math.max(low, 0);
  const range =
    Math.round(high) - Math.round(lowShown) < 10
      ? `ca. ${dkk(high)}`
      : `${Math.round(lowShown).toLocaleString("da-DK")}–${dkk(high)}`;

  return (
    <div className="bc-callout bc-callout--warning" data-testid="bc-capacity-tariff">
      <span className="bc-callout-icon" aria-hidden="true">
        i
      </span>
      <span>
        <strong>Scenarie med effektbetaling (hypotetisk):</strong>{" "}
        {positive
          ? `Hvis netselskabet indfører betaling for spidsbelastning, kan batteriet spare yderligere ${range} om året (år 1).`
          : "Med denne form for effektbetaling giver batteriet ingen ekstra besparelse — den kan tværtimod koste lidt i tabt arbitrage."}{" "}
        Effektbetaling uden batteri: {dkk(b.charge_without_battery_dkk)}/år, med batteri:{" "}
        {dkk(b.charge_with_peak_shaving_dkk)}/år
        {b.lost_arbitrage_dkk > 1 ? `; tabt arbitrage på ${dkk(b.lost_arbitrage_dkk)} er fratrukket` : ""}.
        Ingen netselskaber opkræver i dag effektbetaling af husholdninger — se forudsætningerne.
      </span>
    </div>
  );
}
