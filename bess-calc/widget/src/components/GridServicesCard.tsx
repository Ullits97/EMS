import "../gridServices.css";
import { dkk, dkkInterval } from "../format";
import { signedRangePerYear, type GridServicesResult } from "../gridServices";

interface Props {
  gridServices: GridServicesResult;
  strategy: string; // which household strategy the net effect is shown for
  powerKw: number;
  lifetimeYears: number;
}

const pct = (x: number): string => `${Math.round(x * 100)}`;
const kw = (x: number): string => x.toLocaleString("da-DK", { maximumFractionDigits: 1 });

// Separate, clearly labelled scenario: never folded into the headline
// savings/payback/NPV. Everything is a range because reserve prices are
// volatile and falling as the markets saturate.
export function GridServicesCard({ gridServices: gs, strategy, powerKw, lifetimeYears }: Props) {
  const effect = gs.strategies[strategy];
  if (!effect) return null;

  return (
    <div className="bc-gs">
      <div className="bc-callout bc-callout--warning">
        <span className="bc-callout-icon" aria-hidden="true">
          ⚠
        </span>
        <span>
          Scenarie med stor usikkerhed. Priserne på netydelser svinger kraftigt og er faldet,
          efterhånden som flere batterier byder ind
          {gs.verified ? "" : "; beregningen bygger på syntetiske antagelser (ikke verificeret)"}.
          Beløbet er ikke garanteret og indgår ikke i besparelsen ovenfor.
        </span>
      </div>

      <div className="bc-headline">
        <div className="bc-stat">
          <span className="bc-stat-label">
            Netto ekstra pr. år med netydelser (gns. over {lifetimeYears} år)
          </span>
          <span className="bc-stat-value">
            {signedRangePerYear(effect.net_avg_dkk_low, effect.net_avg_dkk_high)}
          </span>
        </div>
      </div>

      <p className="bc-hint bc-gs-reservation">
        {gs.product_label_da}: {kw(gs.reserved_power_kw)} af {kw(powerKw)} kW og
        opladningsniveauet {pct(gs.soc_band_low)}–{pct(gs.soc_band_high)} % reserveres til
        aggregatoren; din styring bruger resten ({kw(gs.household_power_kw)} kW,{" "}
        {kw(gs.household_usable_kwh)} kWh).
      </p>

      <div className="bc-worked-example">
        <div className="bc-worked-row">
          <span>Udbetaling fra aggregator, år 1 ({pct(gs.owner_share)} % til dig)</span>
          <span>{dkkInterval(gs.revenue_year1_dkk_low, gs.revenue_year1_dkk_high)}</span>
        </div>
        <div className="bc-worked-row">
          <span>Udbetaling, gns. pr. år med faldende priser</span>
          <span>{dkkInterval(gs.revenue_avg_dkk_low, gs.revenue_avg_dkk_high)}</span>
        </div>
        <div className="bc-worked-row">
          <span>− Mistet besparelse på elregningen (gns. pr. år)</span>
          <span>
            {dkkInterval(effect.lost_savings_avg_dkk_low, effect.lost_savings_avg_dkk_high)}
          </span>
        </div>
        <div className="bc-worked-row">
          <span>− Ekstra slid på batteriet (pr. år)</span>
          <span>{dkk(gs.wear_cost_dkk_per_year)}</span>
        </div>
        <div className="bc-worked-row bc-worked-row--total">
          <span>= Netto ekstra pr. år</span>
          <span>{signedRangePerYear(effect.net_avg_dkk_low, effect.net_avg_dkk_high)}</span>
        </div>
      </div>
    </div>
  );
}
