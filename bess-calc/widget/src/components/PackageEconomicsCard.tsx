import type { PackageEconomics } from "../types";
import { dkk, dkkInterval, paybackYearsText } from "../format";
import { useT } from "../i18n";

interface Props {
  packageEconomics: PackageEconomics;
  lifetimeYears: number;
}

// Interval throughout, like the battery's own StrategyEconomics: this
// includes the battery's dispatch strategy (price_optimized), so the same
// realism-factor uncertainty applies (SPEC §10.2).
export function PackageEconomicsCard({ packageEconomics, lifetimeYears }: Props) {
  const t = useT();
  const savingsText = dkkInterval(
    packageEconomics.annual_savings_dkk_low,
    packageEconomics.annual_savings_dkk_high,
  );
  const paybackText = paybackYearsText(
    packageEconomics.payback_years_low,
    packageEconomics.payback_years_high,
    t.paybackNever(lifetimeYears),
  );
  const npvText = dkkInterval(packageEconomics.npv_dkk, packageEconomics.npv_dkk_high);

  return (
    <div className="bc-headline bc-headline--four">
      <div className="bc-stat">
        <span className="bc-stat-label">{t.totalInvestment}</span>
        <span className="bc-stat-value">{dkk(packageEconomics.price_dkk_installed)}</span>
      </div>
      <div className="bc-stat">
        <span className="bc-stat-label">{t.avgSavings(lifetimeYears)}</span>
        <span className="bc-stat-value">{savingsText}{t.perYear}</span>
      </div>
      <div className="bc-stat">
        <span className="bc-stat-label">{t.paybackTotal}</span>
        <span className="bc-stat-value">{paybackText}</span>
      </div>
      <div className="bc-stat">
        <span className="bc-stat-label">{t.npvTotal}</span>
        <span className="bc-stat-value">{npvText}</span>
      </div>
    </div>
  );
}
