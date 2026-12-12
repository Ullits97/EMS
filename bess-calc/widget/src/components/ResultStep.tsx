import { useEffect, useState } from "react";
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
import { labelOf, ORIENTATION_LABELS, PROFILE_LABELS, TAX_SCENARIO_LABELS } from "../labels";
import { avgSavingsText, elafgiftNote, savingsPeriod } from "../savings";
import { assumptionSeverity, hasSyntheticWarning, unverifiedNotes } from "../assumptions";
import { WorkedExample } from "./WorkedExample";
import { BatteryComparisonTable } from "./BatteryComparisonTable";
import { PVComparisonTable } from "./PVComparisonTable";
import { PVEconomicsCard } from "./PVEconomicsCard";
import { SystemComparisonTable } from "./SystemComparisonTable";
import { PackageEconomicsCard } from "./PackageEconomicsCard";
import { ContactCta } from "./ContactCta";
import { LeadCaptureForm } from "./LeadCaptureForm";
import { STRATEGY_ORDER, STRATEGY_SHORT, StrategyCards } from "./StrategyCards";
import { ContractEcho, ContractNote } from "./ContractNote"; // electricity-contract hook
import { Co2Card } from "./Co2Card"; // co2 hook
import { PriceScenarioCards } from "./PriceScenarioCards"; // price-scenarios hook
import { scenarioRangeText, type ScenarioState } from "../priceScenarios";
import { AncillaryCard } from "./AncillaryCard"; // ancillary hook
import { OperationSection, type LoadTimeseries } from "../operation/OperationSection"; // operation-chart hook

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
  priceScenarios?: ScenarioState; // price-scenarios hook
  branding: Branding;
  leadsEnabled: boolean;
  onSubmitLead: (contact: LeadContact) => Promise<void>;
  onBack: () => void;
  loadTimeseries?: LoadTimeseries; // operation-chart hook: "Drift over året" when set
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

function year1Interval(s: StrategyEconomics): string {
  return dkkInterval(
    Math.min(s.year1.savings_total_dkk, s.year1_upper.savings_total_dkk),
    Math.max(s.year1.savings_total_dkk, s.year1_upper.savings_total_dkk),
  );
}

// True on phone-width viewports; the floating chart tooltip is replaced by an
// always-visible value list there (it would cover the bars).
function useNarrow(maxWidth = 560): boolean {
  const query = `(max-width: ${maxWidth}px)`;
  const get = () => typeof window !== "undefined" && window.matchMedia?.(query).matches === true;
  const [narrow, setNarrow] = useState(get);
  useEffect(() => {
    const mq = window.matchMedia?.(query);
    if (!mq) return;
    const onChange = () => setNarrow(mq.matches);
    onChange();
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, [query]);
  return narrow;
}

function paybackInterval(s: StrategyEconomics, lifetime: number): string {
  return paybackYearsText(
    s.payback_years_low,
    s.payback_years_high,
    `over ${lifetime} år (batteriets levetid)`,
  );
}

export function ResultStep({
  result,
  battery,
  alternatives,
  pvAlternatives,
  priceScenarios = { status: "idle" },
  branding,
  leadsEnabled,
  onSubmitLead,
  onBack,
  loadTimeseries,
}: Props) {
  const strategyB = result.strategies.price_optimized;
  const lifetime = battery.lifetime_years;

  const period = savingsPeriod(result, lifetime);
  const taxNote = elafgiftNote(result);
  const narrow = useNarrow();

  // Lifetime-average split (same basis as the headline); `lifetime` sums all years.
  // One bar per computed strategy (Optimal (beta) only when the engine ran it).
  const perYear = (v: number) => (Number.isFinite(v) ? Math.max(Math.round(v / lifetime), 0) : 0);
  const chartData = STRATEGY_ORDER.filter((key) => result.strategies[key] != null).map((key) => {
    const s = result.strategies[key];
    return {
      name: STRATEGY_SHORT[key], // short axis label; full name in the list below
      fullName: s.label_da,
      Egetforbrug: perYear(s.lifetime.savings_self_consumption_dkk),
      Tarifbesparelse: perYear(s.lifetime.savings_tariff_avoidance_dkk),
      Arbitrage: perYear(s.lifetime.savings_arbitrage_dkk),
    };
  });

  const scenarioRange =
    priceScenarios.status === "done" ? scenarioRangeText(priceScenarios.data) : null;
  const syntheticWarning = hasSyntheticWarning(result.assumptions);
  const unverified = unverifiedNotes(result.assumptions);
  const echo = result.input_echo;

  return (
    <div className="bc-result">
      <div className="bc-result-actions">
        <button className="bc-back" onClick={onBack}>
          ← Ret indtastning
        </button>
        <button className="bc-print-button" onClick={() => window.print()}>
          Udskriv resultat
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
              Se alle forudsætninger nedenfor.
            </a>
          </span>
        </div>
      ) : unverified.length > 0 ? (
        <div className="bc-callout bc-callout--warning">
          <span className="bc-callout-icon" aria-hidden="true">
            ⚠
          </span>
          <span>
            Nogle satser i beregningen er endnu ikke verificeret.{" "}
            <a className="bc-callout-link" href="#bc-forudsaetninger">
              Se alle forudsætninger nedenfor.
            </a>
          </span>
        </div>
      ) : null}

      <div className="bc-headline">
        <div className="bc-stat">
          <span className="bc-stat-label">{period.avgLabel}, prisoptimeret styring</span>
          <span className="bc-stat-value">{avgSavingsText(strategyB)}</span>
          {scenarioRange ? ( // price-scenarios hook
            <span className="bc-stat-range">
              ({scenarioRange}){" "}
              <a className="bc-callout-link" href="#bc-prisscenarier">
                afhænger af prisudsving
              </a>
            </span>
          ) : null}
          <span className="bc-stat-sub">
            {period.year1Label}: {year1Interval(strategyB)}
          </span>
        </div>
        <div className="bc-stat">
          <span className="bc-stat-label">Tilbagebetalingstid</span>
          <span className="bc-stat-value">{paybackInterval(strategyB, lifetime)}</span>
        </div>
        <div className="bc-stat">
          <span className="bc-stat-label">
            Nutidsværdi efter {lifetime} år ({battery.name})
          </span>
          <span className="bc-stat-value">
            {dkk(strategyB.npv_dkk)}
            {strategyB.npv_dkk_high - strategyB.npv_dkk > 500
              ? ` til ${dkk(strategyB.npv_dkk_high)}`
              : ""}
          </span>
        </div>
      </div>

      {taxNote ? <p className="bc-note">{taxNote}</p> : null}
      <ContractNote site={echo.site} /* electricity-contract hook */ />

      <h3 className="bc-section-title">Sådan hænger tallene sammen – {period.year1Label}</h3>
      <WorkedExample strategy={strategyB} year1Label={period.year1Label} />

      {echo.pv ? (
        <>
          {echo.pv.ownership !== "existing" ? ( // existing-solar: PV already paid for
            <>
              <h3 className="bc-section-title">Giver solceller alene mening?</h3>
              <PVEconomicsCard
                pvEconomics={result.pv_economics}
                lifetimeYears={lifetime}
                avgLabel={period.avgLabel}
                year1Label={period.year1Label}
              />
            </>
          ) : null}

          <h3 className="bc-section-title">Ingen anlæg vs. kun solceller vs. solceller + batteri</h3>
          <SystemComparisonTable
            costWithoutPv={result.cost_without_pv_dkk_year1}
            costWithoutPvAvg={result.cost_without_pv_dkk_avg}
            strategyB={strategyB}
            lifetimeYears={lifetime}
            avgLabel={period.avgLabel}
            year1Label={period.year1Label}
          />
          {taxNote ? <p className="bc-note">{taxNote}</p> : null}
        </>
      ) : null}

      <h3 className="bc-section-title">Hvor kommer besparelsen fra? (gns. pr. år, {period.range})</h3>
      <div className="bc-chart">
        <ResponsiveContainer width="100%" height={260}>
          <BarChart data={chartData} margin={{ top: 8, right: 8, bottom: 4, left: 8 }}>
            <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#e6e5e0" />
            <XAxis
              dataKey="name"
              interval={0}
              // Three strategy names must fit side by side on a phone.
              tick={{ fontSize: narrow && chartData.length > 2 ? 11 : 12, fill: "#52514e" }}
            />
            <YAxis
              tickFormatter={(v: number) => v.toLocaleString("da-DK")}
              tick={{ fontSize: 12, fill: "#52514e" }}
              width={56}
              label={{
                value: "kr./år",
                angle: -90,
                position: "insideLeft",
                style: { fontSize: 12, fill: "#52514e" },
              }}
            />
            {narrow ? null : (
              <Tooltip
                formatter={(value: number | string) => dkk(Number(value))}
                cursor={{ fill: "rgba(0,0,0,0.04)" }}
                // Series colors fail WCAG contrast as text on white; keep text dark.
                itemStyle={{ color: "#2b2b2b" }}
              />
            )}
            <Legend wrapperStyle={{ fontSize: 13 }} />
            <Bar
              dataKey="Egetforbrug"
              stackId="savings"
              isAnimationActive={false}
              fill={COLORS.self_consumption}
              stroke="#ffffff"
              strokeWidth={2}
            />
            <Bar
              dataKey="Tarifbesparelse"
              stackId="savings"
              isAnimationActive={false}
              fill={COLORS.tariff}
              stroke="#ffffff"
              strokeWidth={2}
            />
            <Bar
              dataKey="Arbitrage"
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
        Bjælken for '{strategyB.label_da}' svarer til den gennemsnitlige besparelse ovenfor.
      </p>
      <ul className="bc-chart-values" aria-label="Værdier pr. år i diagrammet">
        {chartData.map((row) => (
          <li key={row.name}>
            <strong>{row.fullName}</strong>
            {(
              [
                ["Egetforbrug", COLORS.self_consumption],
                ["Tarifbesparelse", COLORS.tariff],
                ["Arbitrage", COLORS.arbitrage],
              ] as const
            ).map(([key, color]) => (
              <span key={key} className="bc-chart-value">
                <span className="bc-swatch" style={{ background: color }} aria-hidden="true" />
                {key}: {dkk(row[key])}/år
              </span>
            ))}
          </li>
        ))}
      </ul>

      {alternatives && alternatives.length > 1 ? (
        <>
          <h3 className="bc-section-title">Sammenligning af batteristørrelser (nutidsværdi)</h3>
          <BatteryComparisonTable
            alternatives={alternatives}
            selectedName={battery.name}
            avgLabel={period.avgLabel}
          />
        </>
      ) : null}

      {pvAlternatives && pvAlternatives.length > 1 && echo.pv ? (
        <>
          <h3 className="bc-section-title">Sammenligning af solcellestørrelser (nutidsværdi)</h3>
          <PVComparisonTable
            alternatives={pvAlternatives}
            selectedKwp={echo.pv.kwp}
            avgLabel={period.avgLabel}
          />
        </>
      ) : null}

      {result.package_economics ? (
        <>
          <h3 className="bc-section-title">Samlet pakke-økonomi (solceller + batteri)</h3>
          <PackageEconomicsCard
            packageEconomics={result.package_economics}
            lifetimeYears={lifetime}
            avgLabel={period.avgLabel}
          />
        </>
      ) : null}

      <Co2Card // co2 hook
        co2={result.co2}
        strategy="price_optimized"
        hasPv={echo.pv != null}
        year1Label={period.year1Label}
      />
      {priceScenarios.status !== "idle" ? ( // price-scenarios hook
        <>
          <h3 className="bc-section-title" id="bc-prisscenarier">
            Hvis elpriserne svinger som i tidligere år (prisscenarier)
          </h3>
          <PriceScenarioCards
            state={priceScenarios}
            lifetimeYears={lifetime}
            avgLabel={period.avgLabel}
            year1Label={period.year1Label}
          />
        </>
      ) : null}
      {result.ancillary ? ( // ancillary hook: systemydelser, separate from the savings above
        <>
          <h3 className="bc-section-title">Systemydelser via aggregator</h3>
          <AncillaryCard
            ancillary={result.ancillary}
            strategyKey="price_optimized"
            strategyLabel={strategyB.label_da}
            lifetimeYears={lifetime}
            avgRange={period.range}
            year1Label={period.year1Label}
          />
        </>
      ) : null}

      <h3 className="bc-section-title">Sammenlign styringer af batteriet</h3>
      <StrategyCards
        strategies={result.strategies}
        lifetimeYears={lifetime}
        avgLabel={period.avgLabel}
        year1Label={period.year1Label}
        hasPv={echo.pv != null}
        wearCost={result.wear_cost?.wear_cost_dkk_kwh}
      />

      {loadTimeseries ? ( // operation-chart hook
        <OperationSection request={echo} load={loadTimeseries} yearLabel={period.year1Label} />
      ) : null}

      <details className="bc-details">
        <summary>Dine indtastninger</summary>
        <dl>
          <dt>Elområde</dt>
          <dd>
            {echo.site.price_area} · netselskab {DSO_LABELS[echo.site.dso] ?? echo.site.dso}
          </dd>
          <dt>Forbrug</dt>
          <dd>
            {Math.round(echo.consumption.annual_kwh).toLocaleString("da-DK")} kWh/år (
            {echo.consumption.series_info /* eloverblik hook */
              ? "dit eget forbrug fra Eloverblik"
              : labelOf(PROFILE_LABELS, echo.consumption.profile)})
          </dd>
          <dt>Solceller</dt>
          <dd>
            {echo.pv
              ? `${num(echo.pv.kwp)} kWp, orientering ${labelOf(ORIENTATION_LABELS, echo.pv.orientation)}` +
                (echo.pv.price_dkk_installed
                  ? ` · ${echo.pv.price_dkk_installed.toLocaleString("da-DK")} kr. installeret`
                  : "") +
                (echo.pv.ownership === "existing" ? " · eksisterende anlæg" : "")
              : "Ingen solceller"}
          </dd>
          <dt>Batteri</dt>
          <dd>
            {battery.name} — {num(battery.capacity_kwh)} kWh ·{" "}
            {battery.price_dkk_installed.toLocaleString("da-DK")} kr. installeret
          </dd>
          <ContractEcho site={echo.site} /* electricity-contract hook */ />
          <dt>Afgiftsscenarie</dt>
          <dd>{labelOf(TAX_SCENARIO_LABELS, echo.scenario.tax_scenario)}</dd>
        </dl>
      </details>

      <details className="bc-details" id="bc-forudsaetninger" open>
        <summary>Forudsætninger</summary>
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
          Referenceår {result.reference_year} · beregnerversion {result.engine_version}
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
