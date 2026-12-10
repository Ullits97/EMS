// Savings for prisoptimeret styring under three assumptions about future
// price volatility: Lav / Middel / Høj. Cards use the strategy-card grid and
// look (stacked on phones) under their own class names. Middel is the regular calculation shown above.
import { dkk, paybackYearsText } from "../format";
import type { ScenarioState } from "../priceScenarios";
import { factorText, scenarioTriple } from "../priceScenarios";

interface Props {
  state: ScenarioState;
  lifetimeYears: number;
  avgLabel: string;
  year1Label: string;
}

const finite = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);
const money = (v: unknown) => (finite(v) ? dkk(v) : "–");

export function PriceScenarioCards({ state, lifetimeYears, avgLabel, year1Label }: Props) {
  if (state.status === "idle") return null;
  if (state.status === "loading") {
    return (
      <p className="bc-note" role="status">
        Beregner besparelsen med lavere og højere prisudsving…
      </p>
    );
  }
  const triple = state.status === "done" ? scenarioTriple(state.data) : null;
  if (!triple || state.status !== "done") {
    return <p className="bc-note">Prisscenarierne kunne ikke beregnes lige nu.</p>;
  }
  return (
    <>
      <p className="bc-strategy-text bc-scenario-intro">{state.data.note_da}</p>
      <ul className="bc-strategy-cards bc-scenario-cards" aria-label="Prisscenarier for prisoptimeret styring">
        {triple.map((sc) => {
          const f = sc.strategies?.price_optimized;
          const rows: [string, string][] = [
            [avgLabel, f && finite(f.annual_savings_dkk_avg) ? `${money(f.annual_savings_dkk_avg)}/år` : "–"],
            [`Besparelse ${year1Label}`, money(f?.year1_savings_dkk)],
            [
              "Tilbagebetalingstid",
              f ? paybackYearsText(f.payback_years, f.payback_years, `over ${lifetimeYears} år`) : "–",
            ],
            ["Nutidsværdi (NPV)", money(f?.npv_dkk)],
          ];
          return (
            <li
              key={sc.key}
              className={`bc-scenario-card${sc.key === "middle" ? " bc-scenario-card--main" : ""}`}
            >
              <h4 className="bc-strategy-name">
                {sc.label_da}
                <span className="bc-scenario-factor">prisudsving {factorText(sc.volatility_factor)}</span>
              </h4>
              <p className="bc-strategy-text">{sc.description_da}</p>
              <dl className="bc-strategy-figures">
                {rows.map(([label, value]) => (
                  <div key={label}>
                    <dt className="bc-strategy-label">{label}</dt>
                    <dd>{value}</dd>
                  </div>
                ))}
              </dl>
            </li>
          );
        })}
      </ul>
      <p className="bc-note">
        Scenarierne er forudsætninger, ikke prognoser: de viser prisoptimeret styring med samme
        gennemsnitspris pr. døgn, men mindre eller større udsving end i referenceåret. Tallene er
        skaleret med realismefaktoren ligesom overslaget øverst.
      </p>
    </>
  );
}
