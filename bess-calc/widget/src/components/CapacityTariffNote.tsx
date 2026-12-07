import type { CapacityTariffResult } from "../capacityTariff";
import { dkk, dkkInterval } from "../format";
import { useT } from "../i18n";

interface Props {
  scenario: CapacityTariffResult | undefined;
}

// Result line for the optional, hypothetical capacity-tariff scenario.
export function CapacityTariffNote({ scenario }: Props) {
  const tc = useT().capacityTariff;
  if (!scenario) return null;
  const b = scenario.strategies.price_optimized;
  const low = Math.min(scenario.extra_savings_dkk_low, scenario.extra_savings_dkk_high);
  const high = Math.max(scenario.extra_savings_dkk_low, scenario.extra_savings_dkk_high);
  const range = dkkInterval(Math.max(low, 0), high);

  return (
    <div className="bc-callout bc-callout--warning" data-testid="bc-capacity-tariff">
      <span className="bc-callout-icon" aria-hidden="true">
        i
      </span>
      <span>
        <strong>{tc.title}</strong> {high > 0 ? tc.saves(range) : tc.noSavings}{" "}
        {tc.charges(dkk(b.charge_without_battery_dkk), dkk(b.charge_with_peak_shaving_dkk))}
        {b.lost_arbitrage_dkk > 1 ? tc.lostArbitrage(dkk(b.lost_arbitrage_dkk)) : ""}.{" "}
        {tc.footer}
      </span>
    </div>
  );
}
