import type {
  BatterySpec,
  Branding,
  LeadContact,
  PVProduct,
  SimulationResult,
  StrategyEconomics,
} from "../types";
import {
  dkk,
  dkkInterval,
  dkkPerYearInterval,
  kwh,
  kwp,
  num,
  orientationText,
  paybackYearsText,
  profileText,
  taxScenarioText,
} from "../format";
import { strategyLabel, useT, type Dict } from "../i18n";
import { assumptionSeverity, hasSyntheticWarning, unverifiedNotes } from "../assumptions";
import { WorkedExample } from "./WorkedExample";
import { OptimalDispatchCard } from "./OptimalDispatchCard"; // opt-in strategy C
import { BatteryComparisonTable } from "./BatteryComparisonTable";
import { PVComparisonTable } from "./PVComparisonTable";
import { PVEconomicsCard } from "./PVEconomicsCard";
import { SystemComparisonTable } from "./SystemComparisonTable";
import { PackageEconomicsCard } from "./PackageEconomicsCard";
import { ContactCta } from "./ContactCta";
import { LeadCaptureForm } from "./LeadCaptureForm";
import { PriceUncertaintyNote } from "./PriceUncertaintyNote";
import { SensitivityAssumptions, SensitivitySection } from "./SensitivitySection";
import { BatteryLifeSection } from "./BatteryLifeSection";
import { SavingsChart } from "./SavingsChart";
import { ResultShareActions } from "./ResultShareActions";
import type { InputValues } from "./InputStep";
import type { GdprPublic, LeadConsent } from "../gdprTypes"; // GDPR
import { FinancingSection } from "./FinancingSection"; // financing hook
import type { FinancingOffer } from "../financingTypes"; // financing hook
import { GridServicesCard } from "./GridServicesCard"; // grid-services hook
import { CapacityTariffNote } from "./CapacityTariffNote"; // capacity-tariff hook
import { DayViewSection } from "./DayViewSection"; // day-view hook
import { FlexAlternativesSection } from "./FlexAlternativesSection"; // flex-alternatives hook
import { daySamplesOf } from "../dayView/types"; // day-view hook
import type { ReactNode } from "react"; // size-comparison hook
import { InfoTooltip } from "./InfoTooltip"; // copy-review: headline explanations

interface Alternative {
  product: BatterySpec;
  result: SimulationResult;
}

interface PvAlternative {
  product: PVProduct;
  result: SimulationResult;
}

interface Props {
  result: SimulationResult;
  battery: BatterySpec;
  alternatives: Alternative[] | null;
  pvAlternatives: PvAlternative[] | null;
  branding: Branding;
  inputValues: InputValues | null;
  leadsEnabled: boolean;
  onSubmitLead: (contact: LeadContact, consent?: LeadConsent) => Promise<void>;
  onBack: () => void;
  gdpr?: GdprPublic; // GDPR
  financingOffer?: FinancingOffer; // financing hook
  onSimulate?: (request: SimulationResult["input_echo"]) => Promise<SimulationResult>; // financing hook
  sizeComparison?: ReactNode; // size-comparison hook: replaces the battery NPV table when set
}

const DSO_LABELS: Record<string, string> = {
  n1: "N1",
  radius: "Radius",
  cerius: "Cerius",
};

function savingsInterval(s: StrategyEconomics): string {
  return dkkPerYearInterval(s.annual_savings_dkk_low, s.annual_savings_dkk_high);
}

function year1Interval(s: StrategyEconomics): string {
  return dkkInterval(
    Math.min(s.year1.savings_total_dkk, s.year1_upper.savings_total_dkk),
    Math.max(s.year1.savings_total_dkk, s.year1_upper.savings_total_dkk),
  );
}

function paybackInterval(s: StrategyEconomics, lifetime: number, t: Dict): string {
  return paybackYearsText(s.payback_years_low, s.payback_years_high, t.paybackNever(lifetime));
}

export function ResultStep({
  result,
  battery,
  alternatives,
  pvAlternatives,
  branding,
  inputValues,
  leadsEnabled,
  onSubmitLead,
  onBack,
  gdpr,
  financingOffer, // financing hook
  onSimulate, // financing hook
  sizeComparison, // size-comparison hook
}: Props) {
  const t = useT();
  const strategyB = result.strategies.price_optimized;
  const strategyA = result.strategies.self_consumption;
  const lifetime = battery.lifetime_years;

  const syntheticWarning = hasSyntheticWarning(result.assumptions);
  const unverified = unverifiedNotes(result.assumptions);
  const echo = result.input_echo;

  return (
    <section className="bc-result" aria-labelledby="bc-result-heading">
      <div className="bc-result-actions">
        <button type="button" className="bc-back" onClick={onBack}>
          <span aria-hidden="true">←</span> {t.editInput}
        </button>
        <ResultShareActions
          result={result}
          battery={battery}
          branding={branding}
          inputValues={inputValues}
        />
      </div>

      <h3 className="bc-result-heading" id="bc-result-heading" tabIndex={-1}>
        {t.resultHeading(battery.name)}
      </h3>

      {syntheticWarning ? (
        <div className="bc-callout bc-callout--critical">
          <span className="bc-callout-icon" aria-hidden="true">
            ⚠
          </span>
          <span>
            {syntheticWarning}{" "}
            <a className="bc-callout-link" href="#bc-forudsaetninger">
              {t.seeAllAssumptions}
            </a>
          </span>
        </div>
      ) : unverified.length > 0 ? (
        <div className="bc-callout bc-callout--warning">
          <span className="bc-callout-icon" aria-hidden="true">
            ⚠
          </span>
          <span>
            {t.someUnverified}{" "}
            <a className="bc-callout-link" href="#bc-forudsaetninger">
              {t.seeAllAssumptions}
            </a>
          </span>
        </div>
      ) : null}

      <div className="bc-headline">
        <div className="bc-stat">
          <span className="bc-stat-label">{t.savingsWithB}</span>
          <span className="bc-stat-value">{savingsInterval(strategyB)}</span>
        </div>
        <div className="bc-stat">
          <span className="bc-stat-label">
            {t.payback}{" "}
            <InfoTooltip id="bc-tip-payback" label={t.paybackTipLabel}>{t.paybackTip}</InfoTooltip>
          </span>
          <span className="bc-stat-value">{paybackInterval(strategyB, lifetime, t)}</span>
          <PriceUncertaintyNote
            interval={result.sensitivity?.price_uncertainty}
            kind="payback"
            lifetime={lifetime}
          />
        </div>
        <div className="bc-stat">
          <span className="bc-stat-label">
            {t.npvAfter(lifetime, battery.name)}{" "}
            <InfoTooltip id="bc-tip-npv" label={t.npvTipLabel}>{t.npvTip}</InfoTooltip>
          </span>
          <span
            className={
              strategyB.npv_dkk < 0 ? "bc-stat-value bc-stat-value--negative" : "bc-stat-value"
            }
          >
            {strategyB.npv_dkk_high - strategyB.npv_dkk > 500
              ? dkkInterval(strategyB.npv_dkk, strategyB.npv_dkk_high)
              : dkk(strategyB.npv_dkk)}
          </span>
          <PriceUncertaintyNote
            interval={result.sensitivity?.price_uncertainty}
            kind="npv"
            lifetime={lifetime}
          />
        </div>
      </div>

      {result.sizing_hints?.map((hint) => (
        <div key={hint} className="bc-callout bc-callout--warning" role="note">
          <span className="bc-callout-icon" aria-hidden="true">
            ⚡
          </span>
          <span>{hint}</span>
        </div>
      ))}

      <CapacityTariffNote scenario={result.capacity_tariff} /> {/* capacity-tariff hook */}

      {result.grid_services ? ( // grid-services hook
        <>
          <h3 className="bc-section-title">{t.gridServices.title}</h3>
          <GridServicesCard
            gridServices={result.grid_services}
            strategy="price_optimized"
            powerKw={battery.power_kw}
            lifetimeYears={lifetime}
          />
        </>
      ) : null}

      <h3 className="bc-section-title">{t.secWorked}</h3>
      <WorkedExample strategy={strategyB} />

      {echo.pv ? (
        <>
          <h3 className="bc-section-title">{t.secPvAlone}</h3>
          <PVEconomicsCard pvEconomics={result.pv_economics} lifetimeYears={lifetime} />

          <h3 className="bc-section-title">{t.secSystems}</h3>
          <SystemComparisonTable
            costWithoutPv={result.cost_without_pv_dkk_year1}
            strategyB={strategyB}
          />
        </>
      ) : null}

      <h3 className="bc-section-title">{t.secSources}</h3>
      <SavingsChart strategies={[strategyA, strategyB]} />
      <p className="bc-chart-caption">
        {t.chartCaption(strategyLabel(t, strategyB))}
      </p>

      {result.flex_alternatives ? ( // flex-alternatives hook
        <FlexAlternativesSection flex={result.flex_alternatives} lifetimeYears={lifetime} />
      ) : null}

      {/* day-view hook: only present when the tenant enabled day_view */}
      {daySamplesOf(result) ? (
        <DayViewSection
          samples={daySamplesOf(result)!}
          strategyLabels={[strategyA, strategyB].map((s) => [s.strategy, strategyLabel(t, s)])}
        />
      ) : null}

      {sizeComparison /* size-comparison hook */}
      {!sizeComparison && alternatives && alternatives.length > 1 ? (
        <>
          <h3 className="bc-section-title">{t.secBatteries}</h3>
          <BatteryComparisonTable alternatives={alternatives} selectedName={battery.name} />
        </>
      ) : null}

      {pvAlternatives && pvAlternatives.length > 1 && echo.pv ? (
        <>
          <h3 className="bc-section-title">{t.secPvSizes}</h3>
          <PVComparisonTable alternatives={pvAlternatives} selectedKwp={echo.pv.kwp} />
        </>
      ) : null}

      {result.package_economics ? (
        <>
          <h3 className="bc-section-title">{t.secPackage}</h3>
          <PackageEconomicsCard
            packageEconomics={result.package_economics}
            lifetimeYears={lifetime}
          />
        </>
      ) : null}

      {financingOffer && onSimulate ? ( // financing hook
        <FinancingSection offer={financingOffer} result={result} simulate={onSimulate} />
      ) : null}

      <h3 className="bc-section-title">{t.secStrategies}</h3>
      <div className="bc-table-wrap">
        <table className="bc-table bc-table--stack">
          <caption className="bc-sr-only">{t.secStrategies}</caption>
          <thead>
            <tr>
              <td></td>
              <th scope="col">{strategyLabel(t, strategyA)}</th>
              <th scope="col">
                {strategyLabel(t, strategyB)}
                <span className="bc-badge">{t.recommended}</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {[
              [t.savingsYear1, year1Interval(strategyA), year1Interval(strategyB)],
              [t.avgSavings(lifetime), savingsInterval(strategyA), savingsInterval(strategyB)],
              [
                t.payback,
                paybackInterval(strategyA, lifetime, t),
                paybackInterval(strategyB, lifetime, t),
              ],
              [t.npv, dkk(strategyA.npv_dkk), dkk(strategyB.npv_dkk)],
            ].map(([label, a, b]) => (
              <tr key={label}>
                <th scope="row">{label}</th>
                <td data-label={strategyLabel(t, strategyA)}>{a}</td>
                <td data-label={t.recommendedSuffix(strategyLabel(t, strategyB))}>{b}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {result.sensitivity ? (
        <SensitivitySection sensitivity={result.sensitivity} lifetime={lifetime} />
      ) : null}
      <BatteryLifeSection strategies={[strategyB, strategyA]} battery={battery} />

      <details className="bc-details">
        <summary>{t.yourInputs}</summary>
        <dl>
          <dt>{t.priceArea}</dt>
          <dd>
            {t.priceAreaText(
              echo.site.price_area,
              echo.site.dso_display_name
                ? t.dsoApproximatedWith(
                    echo.site.dso_display_name,
                    DSO_LABELS[echo.site.dso] ?? echo.site.dso,
                  )
                : (DSO_LABELS[echo.site.dso] ?? echo.site.dso),
            )}
          </dd>
          <dt>{t.consumption}</dt>
          <dd>
            {t.consumptionText(num(echo.consumption.annual_kwh), profileText(echo.consumption.profile))}
            {echo.consumption.profile.includes("ev")
              ? ` · ${t.evChargingEcho[echo.consumption.ev_charging === "night" ? "night" : "evening"]}`
              : ""}
          </dd>
          <dt>{t.pv}</dt>
          <dd>
            {echo.pv
              ? t.pvText(kwp(echo.pv.kwp), orientationText(echo.pv.orientation)) +
                (echo.pv.price_dkk_installed
                  ? ` · ${t.installed(dkk(echo.pv.price_dkk_installed))}`
                  : "")
              : t.noPv}
          </dd>
          <dt>{t.battery}</dt>
          <dd>
            {battery.name} — {kwh(battery.capacity_kwh)} ·{" "}
            {t.installed(dkk(battery.price_dkk_installed))}
          </dd>
          <dt>{t.taxScenario}</dt>
          <dd>{taxScenarioText(echo.scenario.tax_scenario)}</dd>
        </dl>
      </details>

      {result.optimal_dispatch && result.strategies.optimal ? (
        <OptimalDispatchCard result={result} lifetime={lifetime} />
      ) : null}

      <details className="bc-details" id="bc-forudsaetninger" open>
        <summary>{t.assumptions}</summary>
        <ul>
          {result.assumptions.map((a) => {
            const severity = assumptionSeverity(a);
            const className =
              severity === "critical"
                ? "bc-assumption--critical"
                : severity === "warning"
                  ? "bc-assumption--warning"
                  : undefined;
            return (
              <li key={a} className={className}>
                {a}
              </li>
            );
          })}
        </ul>
        <SensitivityAssumptions sensitivity={result.sensitivity} />
        <p className="bc-hint">
          {t.referenceFooter(result.reference_year, result.engine_version)}
        </p>
      </details>

      <p className="bc-disclaimer" role="note">
        <strong>{t.important} </strong>
        {result.disclaimer}
      </p>

      {leadsEnabled ? (
        <LeadCaptureForm installerName={branding.name} onSubmit={onSubmitLead} gdpr={gdpr} />
      ) : null}

      <ContactCta branding={branding} />
    </section>
  );
}
