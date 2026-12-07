import "../gridServices.css";
import { dkk, dkkInterval, num } from "../format";
import { useT } from "../i18n";
import { signedRangePerYear, type GridServicesResult } from "../gridServices";

interface Props {
  gridServices: GridServicesResult;
  strategy: string; // which household strategy the net effect is shown for
  powerKw: number;
  lifetimeYears: number;
}

const pct = (x: number): string => `${Math.round(x * 100)}`;
const kw = (x: number): string => num(x, 1);

// Separate, clearly labelled scenario: never folded into the headline
// savings/payback/NPV. Everything is a range because reserve prices are
// volatile and falling as the markets saturate.
export function GridServicesCard({ gridServices: gs, strategy, powerKw, lifetimeYears }: Props) {
  const t = useT();
  const tg = t.gridServices;
  const effect = gs.strategies[strategy];
  if (!effect) return null;
  const net = signedRangePerYear(effect.net_avg_dkk_low, effect.net_avg_dkk_high, tg.signedRange);

  return (
    <div className="bc-gs">
      <div className="bc-callout bc-callout--warning">
        <span className="bc-callout-icon" aria-hidden="true">
          ⚠
        </span>
        <span>{tg.warning(gs.verified)}</span>
      </div>

      <div className="bc-headline">
        <div className="bc-stat">
          <span className="bc-stat-label">{tg.netAvg(lifetimeYears)}</span>
          <span className="bc-stat-value">{net}</span>
        </div>
      </div>

      <p className="bc-hint bc-gs-reservation">
        {tg.reservation(
          gs.product_label || gs.product_label_da,
          kw(gs.reserved_power_kw),
          kw(powerKw),
          pct(gs.soc_band_low),
          pct(gs.soc_band_high),
          kw(gs.household_power_kw),
          kw(gs.household_usable_kwh),
        )}
      </p>

      <div className="bc-worked-example">
        <div className="bc-worked-row">
          <span>{tg.payoutYear1(pct(gs.owner_share))}</span>
          <span>{dkkInterval(gs.revenue_year1_dkk_low, gs.revenue_year1_dkk_high)}</span>
        </div>
        <div className="bc-worked-row">
          <span>{tg.payoutAvg}</span>
          <span>{dkkInterval(gs.revenue_avg_dkk_low, gs.revenue_avg_dkk_high)}</span>
        </div>
        <div className="bc-worked-row">
          <span>{tg.lostSavings}</span>
          <span>
            {dkkInterval(effect.lost_savings_avg_dkk_low, effect.lost_savings_avg_dkk_high)}
          </span>
        </div>
        <div className="bc-worked-row">
          <span>{tg.wear}</span>
          <span>{dkk(gs.wear_cost_dkk_per_year)}</span>
        </div>
        <div className="bc-worked-row bc-worked-row--total">
          <span>{tg.netTotal}</span>
          <span>{net}</span>
        </div>
      </div>
    </div>
  );
}
