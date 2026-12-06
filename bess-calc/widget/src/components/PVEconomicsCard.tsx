import type { PVEconomics } from "../types";
import { dkk, years } from "../format";
import { useT } from "../i18n";

interface Props {
  pvEconomics: PVEconomics | null;
  lifetimeYears: number;
}

// Single-point figures throughout: unlike battery/package economics, there is
// no dispatch strategy to blend here (no battery involved), so there is no
// realism-factor uncertainty band to express as an interval — see
// WorkedExample for the same reasoning applied to baseline_cost_dkk.
export function PVEconomicsCard({ pvEconomics, lifetimeYears }: Props) {
  const t = useT();
  if (!pvEconomics) {
    return (
      <div className="bc-callout bc-callout--warning">
        <span className="bc-callout-icon" aria-hidden="true">
          i
        </span>
        <span>
          {t.pvPriceMissing}
        </span>
      </div>
    );
  }

  const paybackText =
    pvEconomics.payback_years != null
      ? `${years(pvEconomics.payback_years)} ${t.yearsUnit}`
      : t.paybackOrNever(lifetimeYears);

  return (
    <div className="bc-worked-example">
      <div className="bc-worked-row">
        <span>{t.billNoSystem}</span>
        <span>{dkk(pvEconomics.cost_without_pv_dkk_year1)}</span>
      </div>
      <div className="bc-worked-row">
        <span>{t.billPvOnly}</span>
        <span>{dkk(pvEconomics.cost_with_pv_only_dkk_year1)}</span>
      </div>
      <div className="bc-worked-row bc-worked-row--total">
        <span>{t.savingsYear1Total}</span>
        <span>{dkk(pvEconomics.savings_dkk_year1)}</span>
      </div>
      <div className="bc-worked-row">
        <span>{t.avgSavings(lifetimeYears)}</span>
        <span>{dkk(pvEconomics.savings_dkk_avg)}</span>
      </div>
      <div className="bc-worked-row">
        <span>{t.payback}</span>
        <span>{paybackText}</span>
      </div>
      <div className="bc-worked-row">
        <span>{t.npv}</span>
        <span>{dkk(pvEconomics.npv_dkk)}</span>
      </div>
    </div>
  );
}
