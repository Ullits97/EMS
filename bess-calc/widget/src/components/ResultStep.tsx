import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type {
  BatterySpec,
  Branding,
  LeadContact,
  PVProduct,
  SimulationResult,
  StrategyEconomics,
} from "../types";
import { dkk, dkkInterval, num, paybackYearsText } from "../format";
import { orientationLabel, strategyLabel, useT, type Dict } from "../i18n";
import { assumptionSeverity, hasSyntheticWarning, unverifiedNotes } from "../assumptions";
import { WorkedExample } from "./WorkedExample";
import { BatteryComparisonTable } from "./BatteryComparisonTable";
import { PVComparisonTable } from "./PVComparisonTable";
import { PVEconomicsCard } from "./PVEconomicsCard";
import { SystemComparisonTable } from "./SystemComparisonTable";
import { PackageEconomicsCard } from "./PackageEconomicsCard";
import { ContactCta } from "./ContactCta";
import { LeadCaptureForm } from "./LeadCaptureForm";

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
  leadsEnabled: boolean;
  onSubmitLead: (contact: LeadContact) => Promise<void>;
  onBack: () => void;
}

// Validated categorical palette (dataviz reference slots 1-3); the widget
// draws its own light card surface, so light-mode values always apply.
const COLORS = {
  self_consumption: "#2a78d6",
  tariff: "#1baf7a",
  arbitrage: "#eda100",
};

const DSO_LABELS: Record<string, string> = {
  n1: "N1",
  radius: "Radius",
  cerius: "Cerius",
};

function savingsInterval(s: StrategyEconomics, t: Dict): string {
  const low = Math.round(s.annual_savings_dkk_low);
  const high = Math.round(s.annual_savings_dkk_high);
  if (Math.abs(high - low) < 50) return t.perYearApprox(num(low));
  return t.perYearRange(num(low), num(high));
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
  leadsEnabled,
  onSubmitLead,
  onBack,
}: Props) {
  const t = useT();
  const strategyB = result.strategies.price_optimized;
  const strategyA = result.strategies.self_consumption;
  const lifetime = battery.lifetime_years;

  const chartData = [strategyA, strategyB].map((s) => ({
    name: strategyLabel(t, s),
    selfConsumption: Math.max(Math.round(s.year1.savings_self_consumption_dkk), 0),
    tariff: Math.max(Math.round(s.year1.savings_tariff_avoidance_dkk), 0),
    arbitrage: Math.max(Math.round(s.year1.savings_arbitrage_dkk), 0),
  }));

  const syntheticWarning = hasSyntheticWarning(result.assumptions);
  const unverified = unverifiedNotes(result.assumptions);
  const echo = result.input_echo;

  return (
    <div className="bc-result">
      <div className="bc-result-actions">
        <button className="bc-back" onClick={onBack}>
          {t.editInput}
        </button>
        <button className="bc-print-button" onClick={() => window.print()}>
          {t.print}
        </button>
      </div>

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
          <span className="bc-stat-value">{savingsInterval(strategyB, t)}</span>
        </div>
        <div className="bc-stat">
          <span className="bc-stat-label">{t.payback}</span>
          <span className="bc-stat-value">{paybackInterval(strategyB, lifetime, t)}</span>
        </div>
        <div className="bc-stat">
          <span className="bc-stat-label">
            {t.npvAfter(lifetime, battery.name)}
          </span>
          <span className="bc-stat-value">
            {dkk(strategyB.npv_dkk)}
            {strategyB.npv_dkk_high - strategyB.npv_dkk > 500
              ? t.upTo(dkk(strategyB.npv_dkk_high))
              : ""}
          </span>
        </div>
      </div>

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
      <div className="bc-chart">
        <ResponsiveContainer width="100%" height={260}>
          <BarChart data={chartData} margin={{ top: 8, right: 8, bottom: 4, left: 8 }}>
            <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#e6e5e0" />
            <XAxis dataKey="name" tick={{ fontSize: 12, fill: "#52514e" }} />
            <YAxis
              tickFormatter={(v: number) => num(v)}
              tick={{ fontSize: 12, fill: "#52514e" }}
              width={56}
              label={{
                value: t.axisPerYear,
                angle: -90,
                position: "insideLeft",
                style: { fontSize: 12, fill: "#52514e" },
              }}
            />
            <Tooltip
              formatter={(value: number | string) => dkk(Number(value))}
              cursor={{ fill: "rgba(0,0,0,0.04)" }}
            />
            <Legend wrapperStyle={{ fontSize: 13 }} />
            <Bar
              dataKey="selfConsumption"
              name={t.chartSelf}
              stackId="savings"
              isAnimationActive={false}
              fill={COLORS.self_consumption}
              stroke="#ffffff"
              strokeWidth={2}
            />
            <Bar
              dataKey="tariff"
              name={t.chartTariff}
              stackId="savings"
              isAnimationActive={false}
              fill={COLORS.tariff}
              stroke="#ffffff"
              strokeWidth={2}
            />
            <Bar
              dataKey="arbitrage"
              name={t.chartArbitrage}
              stackId="savings"
              isAnimationActive={false}
              fill={COLORS.arbitrage}
              stroke="#ffffff"
              strokeWidth={2}
              radius={[4, 4, 0, 0]}
            />
          </BarChart>
        </ResponsiveContainer>
      </div>
      <p className="bc-chart-caption">
        {t.chartCaption(strategyLabel(t, strategyB))}
      </p>

      {alternatives && alternatives.length > 1 ? (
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

      <h3 className="bc-section-title">{t.secStrategies}</h3>
      <div className="bc-table-wrap">
        <table className="bc-table">
          <thead>
            <tr>
              <th></th>
              <th>{strategyLabel(t, strategyA)}</th>
              <th>
                {strategyLabel(t, strategyB)}
                <span className="bc-badge">{t.recommended}</span>
              </th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td>{t.savingsYear1}</td>
              <td>{year1Interval(strategyA)}</td>
              <td>{year1Interval(strategyB)}</td>
            </tr>
            <tr>
              <td>{t.avgSavings(lifetime)}</td>
              <td>{savingsInterval(strategyA, t)}</td>
              <td>{savingsInterval(strategyB, t)}</td>
            </tr>
            <tr>
              <td>{t.payback}</td>
              <td>{paybackInterval(strategyA, lifetime, t)}</td>
              <td>{paybackInterval(strategyB, lifetime, t)}</td>
            </tr>
            <tr>
              <td>{t.npv}</td>
              <td>{dkk(strategyA.npv_dkk)}</td>
              <td>{dkk(strategyB.npv_dkk)}</td>
            </tr>
          </tbody>
        </table>
      </div>

      <details className="bc-details">
        <summary>{t.yourInputs}</summary>
        <dl>
          <dt>{t.priceArea}</dt>
          <dd>
            {t.priceAreaText(echo.site.price_area, DSO_LABELS[echo.site.dso] ?? echo.site.dso)}
          </dd>
          <dt>{t.consumption}</dt>
          <dd>{t.consumptionText(num(echo.consumption.annual_kwh), echo.consumption.profile)}</dd>
          <dt>{t.pv}</dt>
          <dd>
            {echo.pv
              ? t.pvText(echo.pv.kwp, orientationLabel(t, echo.pv.orientation)) +
                (echo.pv.price_dkk_installed
                  ? ` · ${t.installed(dkk(echo.pv.price_dkk_installed))}`
                  : "")
              : t.noPv}
          </dd>
          <dt>{t.battery}</dt>
          <dd>
            {battery.name} — {battery.capacity_kwh} kWh ·{" "}
            {t.installed(dkk(battery.price_dkk_installed))}
          </dd>
          <dt>{t.taxScenario}</dt>
          <dd>{echo.scenario.tax_scenario}</dd>
        </dl>
      </details>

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
        <p className="bc-hint">
          {t.referenceFooter(result.reference_year, result.engine_version)}
        </p>
      </details>

      <p className="bc-disclaimer">{result.disclaimer}</p>

      {leadsEnabled ? (
        <LeadCaptureForm installerName={branding.name} onSubmit={onSubmitLead} />
      ) : null}

      <ContactCta branding={branding} />
    </div>
  );
}
