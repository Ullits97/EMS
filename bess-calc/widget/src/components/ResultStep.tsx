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
  orientationDa,
  paybackYearsText,
  profileDa,
  taxScenarioDa,
} from "../format";
import { assumptionSeverity, hasSyntheticWarning, unverifiedNotes } from "../assumptions";
import { WorkedExample } from "./WorkedExample";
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
  onSubmitLead: (contact: LeadContact) => Promise<void>;
  onBack: () => void;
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
  branding,
  inputValues,
  leadsEnabled,
  onSubmitLead,
  onBack,
}: Props) {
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
          <span aria-hidden="true">←</span> Ret indtastning
        </button>
        <ResultShareActions
          result={result}
          battery={battery}
          branding={branding}
          inputValues={inputValues}
        />
      </div>

      <h3 className="bc-result-heading" id="bc-result-heading" tabIndex={-1}>
        Dit resultat med {battery.name}
      </h3>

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
          <span className="bc-stat-label">Besparelse med prisoptimeret styring</span>
          <span className="bc-stat-value">{savingsInterval(strategyB)}</span>
        </div>
        <div className="bc-stat">
          <span className="bc-stat-label">Tilbagebetalingstid</span>
          <span className="bc-stat-value">{paybackInterval(strategyB, lifetime)}</span>
          <PriceUncertaintyNote
            interval={result.sensitivity?.price_uncertainty}
            kind="payback"
            lifetime={lifetime}
          />
        </div>
        <div className="bc-stat">
          <span className="bc-stat-label">
            Nutidsværdi efter {lifetime} år ({battery.name})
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

      <h3 className="bc-section-title">Sådan hænger tallene sammen (år 1)</h3>
      <WorkedExample strategy={strategyB} />

      {echo.pv ? (
        <>
          <h3 className="bc-section-title">Giver solceller alene mening?</h3>
          <PVEconomicsCard pvEconomics={result.pv_economics} lifetimeYears={lifetime} />

          <h3 className="bc-section-title">Ingen anlæg vs. kun solceller vs. solceller + batteri</h3>
          <SystemComparisonTable
            costWithoutPv={result.cost_without_pv_dkk_year1}
            strategyB={strategyB}
          />
        </>
      ) : null}

      <h3 className="bc-section-title">Hvor kommer besparelsen fra? (kr., år 1)</h3>
      <SavingsChart strategies={[strategyA, strategyB]} />
      <p className="bc-chart-caption">
        Bjælken for '{strategyB.label_da}' svarer til tallene ovenfor.
      </p>

      {alternatives && alternatives.length > 1 ? (
        <>
          <h3 className="bc-section-title">Sammenligning af batteristørrelser (nutidsværdi)</h3>
          <BatteryComparisonTable alternatives={alternatives} selectedName={battery.name} />
        </>
      ) : null}

      {pvAlternatives && pvAlternatives.length > 1 && echo.pv ? (
        <>
          <h3 className="bc-section-title">Sammenligning af solcellestørrelser (nutidsværdi)</h3>
          <PVComparisonTable alternatives={pvAlternatives} selectedKwp={echo.pv.kwp} />
        </>
      ) : null}

      {result.package_economics ? (
        <>
          <h3 className="bc-section-title">Samlet pakke-økonomi (solceller + batteri)</h3>
          <PackageEconomicsCard
            packageEconomics={result.package_economics}
            lifetimeYears={lifetime}
          />
        </>
      ) : null}

      <h3 className="bc-section-title">Standard vs. prisoptimeret styring</h3>
      <div className="bc-table-wrap">
        <table className="bc-table bc-table--stack">
          <caption className="bc-sr-only">Standard vs. prisoptimeret styring</caption>
          <thead>
            <tr>
              <td></td>
              <th scope="col">{strategyA.label_da}</th>
              <th scope="col">
                {strategyB.label_da}
                <span className="bc-badge">Anbefalet</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {[
              ["Besparelse år 1", year1Interval(strategyA), year1Interval(strategyB)],
              [
                `Gns. årlig besparelse (${lifetime} år)`,
                savingsInterval(strategyA),
                savingsInterval(strategyB),
              ],
              [
                "Tilbagebetalingstid",
                paybackInterval(strategyA, lifetime),
                paybackInterval(strategyB, lifetime),
              ],
              ["Nutidsværdi (NPV)", dkk(strategyA.npv_dkk), dkk(strategyB.npv_dkk)],
            ].map(([label, a, b]) => (
              <tr key={label}>
                <th scope="row">{label}</th>
                <td data-label={strategyA.label_da}>{a}</td>
                <td data-label={`${strategyB.label_da} (anbefalet)`}>{b}</td>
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
        <summary>Dine indtastninger</summary>
        <dl>
          <dt>Elområde</dt>
          <dd>
            {echo.site.price_area} · netselskab{" "}
            {echo.site.dso_display_name
              ? `${echo.site.dso_display_name} (tariffer tilnærmet med ${DSO_LABELS[echo.site.dso] ?? echo.site.dso})`
              : (DSO_LABELS[echo.site.dso] ?? echo.site.dso)}
          </dd>
          <dt>Forbrug</dt>
          <dd>
            {num(echo.consumption.annual_kwh)} kWh/år ({profileDa(echo.consumption.profile)})
            {echo.consumption.profile.includes("ev")
              ? echo.consumption.ev_charging === "night"
                ? " · elbil: smart natladning"
                : " · elbil: opladning ved hjemkomst"
              : ""}
          </dd>
          <dt>Solceller</dt>
          <dd>
            {echo.pv
              ? `${kwp(echo.pv.kwp)}, orientering ${orientationDa(echo.pv.orientation)}` +
                (echo.pv.price_dkk_installed
                  ? ` · ${dkk(echo.pv.price_dkk_installed)} installeret`
                  : "")
              : "Ingen solceller"}
          </dd>
          <dt>Batteri</dt>
          <dd>
            {battery.name} — {kwh(battery.capacity_kwh)} · {dkk(battery.price_dkk_installed)}{" "}
            installeret
          </dd>
          <dt>Afgiftsscenarie</dt>
          <dd>{taxScenarioDa(echo.scenario.tax_scenario)}</dd>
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
        <SensitivityAssumptions sensitivity={result.sensitivity} />
        <p className="bc-hint">
          Referenceår {result.reference_year} · motor v{result.engine_version}
        </p>
      </details>

      <p className="bc-disclaimer" role="note">
        <strong>Vigtigt: </strong>
        {result.disclaimer}
      </p>

      {leadsEnabled ? (
        <LeadCaptureForm installerName={branding.name} onSubmit={onSubmitLead} />
      ) : null}

      <ContactCta branding={branding} />
    </section>
  );
}
