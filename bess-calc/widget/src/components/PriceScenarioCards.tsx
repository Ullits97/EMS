// Savings for prisoptimeret styring with the day-ahead prices of real
// historical years: one card per range year (the reference year is the regular
// calculation shown above), then the comparison-only years (2022, the energy
// crisis) in their own row. Cards use the strategy-card grid and look (stacked
// on phones) under their own class names.
import { dkk, paybackYearsText } from "../format";
import type { ScenarioState } from "../priceScenarios";
import { scenarioGroups, spreadText } from "../priceScenarios";
import type { PriceScenario } from "../types";

interface Props {
  state: ScenarioState;
  lifetimeYears: number;
  avgLabel: string;
  year1Label: string;
}

const finite = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);
const money = (v: unknown) => (finite(v) ? dkk(v) : "–");

function ScenarioCard({
  sc,
  lifetimeYears,
  avgLabel,
  year1Label,
}: { sc: PriceScenario } & Omit<Props, "state">) {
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
  const classes = ["bc-scenario-card"];
  if (sc.reference) classes.push("bc-scenario-card--main");
  if (!sc.in_range) classes.push("bc-scenario-card--outlier");
  const spread = spreadText(sc.daily_spread_dkk_kwh);
  return (
    <li className={classes.join(" ")} data-year={sc.year}>
      <h4 className="bc-strategy-name">{sc.label_da || String(sc.year)}</h4>
      <p className="bc-strategy-text">{sc.description_da}</p>
      {spread ? <p className="bc-scenario-spread">{spread}</p> : null}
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
}

export function PriceScenarioCards({ state, lifetimeYears, avgLabel, year1Label }: Props) {
  if (state.status === "idle") return null;
  if (state.status === "loading") {
    return (
      <p className="bc-note" role="status">
        Beregner besparelsen med elpriserne fra tidligere år…
      </p>
    );
  }
  const groups = state.status === "done" ? scenarioGroups(state.data) : null;
  if (!groups || state.status !== "done") {
    return <p className="bc-note">Prisscenarierne kunne ikke beregnes lige nu.</p>;
  }
  const cardProps = { lifetimeYears, avgLabel, year1Label };
  return (
    <>
      <p className="bc-strategy-text bc-scenario-intro">{state.data.note_da}</p>
      <ul className="bc-strategy-cards bc-scenario-cards" aria-label="Prisscenarier for prisoptimeret styring">
        {groups.inRange.map((sc) => (
          <ScenarioCard key={sc.key} sc={sc} {...cardProps} />
        ))}
      </ul>
      {groups.outside.length ? (
        <>
          <p className="bc-strategy-text bc-scenario-intro bc-scenario-outlier-intro">
            Til sammenligning (indgår ikke i spændet lav–høj):
          </p>
          <ul
            className="bc-strategy-cards bc-scenario-cards bc-scenario-cards--outlier"
            aria-label="Prisscenarier kun til sammenligning"
          >
            {groups.outside.map((sc) => (
              <ScenarioCard key={sc.key} sc={sc} {...cardProps} />
            ))}
          </ul>
        </>
      ) : null}
      <p className="bc-note bc-scenario-method">
        {state.data.method_da} Døgnudsving er forskellen mellem døgnets 4 dyreste og 4 billigste
        timer i gennemsnit (spotpris uden moms og afgifter). Scenarierne er forudsætninger, ikke
        prognoser. Tallene er skaleret med realismefaktoren ligesom overslaget øverst.
      </p>
    </>
  );
}
