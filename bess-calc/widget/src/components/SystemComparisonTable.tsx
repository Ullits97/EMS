import type { StrategyEconomics } from "../types";
import { dkk, dkkInterval } from "../format";

interface Props {
  costWithoutPv: number; // year 1
  costWithoutPvAvg?: number; // average per year over the horizon (absent in older results)
  strategyB: StrategyEconomics;
  lifetimeYears: number;
  avgLabel: string;
  year1Label: string;
}

// Three-tier waterfall: shows the marginal value of adding a battery on top
// of solar, vs. having no system at all. Needs no PV price — pure cost
// comparison, so it's shown whenever PV is present regardless of whether an
// installed price was entered. The headline column is the lifetime average
// (same basis as the headline cards); year 1 is the secondary figure.
export function SystemComparisonTable({
  costWithoutPv,
  costWithoutPvAvg,
  strategyB,
  lifetimeYears,
  avgLabel,
  year1Label,
}: Props) {
  const n = lifetimeYears;
  const avgOnly = strategyB.lifetime.baseline_cost_dkk / n;
  const avgWith = strategyB.lifetime.cost_with_battery_dkk / n;
  const avgWithUpper = strategyB.lifetime_upper.cost_with_battery_dkk / n;
  // Older results lack the no-system average: show a dash instead of "NaN kr.".
  const hasAvg = typeof costWithoutPvAvg === "number" && Number.isFinite(costWithoutPvAvg);
  const avg0 = hasAvg ? costWithoutPvAvg : 0;
  const rows = [
    {
      label: "Ingen anlæg",
      year1Cost: costWithoutPv,
      avgSavings: dkk(0),
      year1Savings: dkk(0),
    },
    {
      label: "Kun solceller",
      year1Cost: strategyB.year1.baseline_cost_dkk,
      avgSavings: hasAvg ? dkk(avg0 - avgOnly) : "–",
      year1Savings: dkk(costWithoutPv - strategyB.year1.baseline_cost_dkk),
    },
    {
      label: "Solceller + batteri",
      year1Cost: strategyB.year1.cost_with_battery_dkk,
      // Interval like the battery's own headline: realism-scaled to upper bound.
      avgSavings: hasAvg ? dkkInterval(avg0 - avgWith, avg0 - avgWithUpper) : "–",
      year1Savings: dkk(costWithoutPv - strategyB.year1.cost_with_battery_dkk),
    },
  ];
  const avgHead = `${avgLabel} vs. ingen anlæg`;
  const y1Head = `Besparelse ${year1Label}`;
  const costHead = `Elregning ${year1Label}`;

  return (
    <div
      className="bc-table-wrap"
      tabIndex={0}
      role="region"
      aria-label="Ingen anlæg vs. kun solceller vs. solceller + batteri"
    >
      <table className="bc-table bc-table--stack">
        <thead>
          <tr>
            <th></th>
            <th>{avgHead}</th>
            <th>{y1Head}</th>
            <th>{costHead}</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.label}>
              <td className="bc-cell-title">{r.label}</td>
              <td data-label={avgHead}>{r.avgSavings}</td>
              <td data-label={y1Head}>{r.year1Savings}</td>
              <td data-label={costHead}>{dkk(r.year1Cost)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
