// Side-by-side comparison of the battery control strategies the engine
// computed: Selvforbrug (A), Prisoptimeret (B′, the headline) and, when
// present, Optimal (beta) (C). Cards sit in a grid that stacks on phones.
import type { StrategyEconomics } from "../types";
import { dkk, dkkInterval, num, paybackYearsText, pyNum } from "../format";
import { avgSavingsText } from "../savings";

export const STRATEGY_ORDER = ["self_consumption", "price_optimized", "optimal"] as const;

export const STRATEGY_SHORT: Record<string, string> = {
  self_consumption: "Selvforbrug",
  price_optimized: "Prisoptimeret",
  optimal: "Optimal (beta)",
};

const EXPLANATION: Record<string, string> = {
  self_consumption:
    "Batteriet gemmer kun dit solcelleoverskud og bruger det, når huset mangler strøm. Elprisen spiller ingen rolle.",
  price_optimized:
    "Bruger de kendte elpriser for i dag og i morgen: gemmer strømmen til de dyreste timer og lader kun fra nettet, når prisforskellen dækker tabet.",
  optimal:
    "Regner hver dag den bedste plan ud fra prognoser for sol og forbrug. Ny metode under afprøvning, så tallet er mere usikkert.",
};

const finite = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);

function avgText(s: StrategyEconomics): string {
  return finite(s.annual_savings_dkk_low) && finite(s.annual_savings_dkk_high) ? avgSavingsText(s) : "–";
}

function year1Interval(s: StrategyEconomics): string {
  const a = s.year1?.savings_total_dkk;
  const b = s.year1_upper?.savings_total_dkk;
  if (!finite(a) || !finite(b)) return "–";
  return dkkInterval(Math.min(a, b), Math.max(a, b));
}

function npvText(s: StrategyEconomics): string {
  if (!finite(s.npv_dkk)) return "–";
  const high = s.npv_dkk_high;
  return finite(high) && high - s.npv_dkk > 500
    ? `${dkk(s.npv_dkk)} til ${dkk(high)}`
    : dkk(s.npv_dkk);
}

/** "ca. 270 cyklusser/år · 62 % tilbage efter 15 år", or null without aging data. */
export function agingText(s: StrategyEconomics, lifetime: number): string | null {
  const d = s.degradation;
  if (!d || !finite(d.equivalent_full_cycles_avg) || !finite(d.soh_end_of_life_pct)) return null;
  return (
    `ca. ${num(d.equivalent_full_cycles_avg, 0)} cyklusser/år · ` +
    `${num(d.soh_end_of_life_pct, 0)} % kapacitet tilbage efter ${lifetime} år`
  );
}

/** "0,06 kr./kWh" for the strategies the wear cost steers (B′, C), else null. */
export function wearText(key: string, wearCost: number | null | undefined): string | null {
  if (key === "self_consumption" || !finite(wearCost)) return null;
  return `${pyNum(wearCost, 2)} kr. pr. afladet kWh`;
}

interface Props {
  strategies: Record<string, StrategyEconomics>;
  lifetimeYears: number;
  avgLabel: string;
  year1Label: string;
  hasPv: boolean;
  wearCost?: number | null; // wear-cost hook: result.wear_cost.wear_cost_dkk_kwh
}

export function StrategyCards({ strategies, lifetimeYears, avgLabel, year1Label, hasPv, wearCost }: Props) {
  const shown = STRATEGY_ORDER.filter((key) => strategies[key] != null);
  return (
    <>
      <ul className="bc-strategy-cards" aria-label="Sammenligning af styringer">
        {shown.map((key) => {
          const s = strategies[key];
          const aging = agingText(s, lifetimeYears);
          const rows: [string, string][] = [
            [avgLabel, avgText(s)],
            [`Besparelse ${year1Label}`, year1Interval(s)],
            [
              "Tilbagebetalingstid",
              paybackYearsText(s.payback_years_low, s.payback_years_high, `over ${lifetimeYears} år`),
            ],
            ["Nutidsværdi (NPV)", npvText(s)],
          ];
          if (aging) rows.push(["Slid på batteriet", aging]);
          const wear = wearText(key, wearCost);
          if (wear) rows.push(["Slidomkostning i styringen", wear]);
          return (
            <li
              key={key}
              className={`bc-strategy-card${key === "price_optimized" ? " bc-strategy-card--main" : ""}`}
            >
              <h4 className="bc-strategy-name">
                {STRATEGY_SHORT[key]}
                {key === "price_optimized" ? <span className="bc-badge">Anbefalet</span> : null}
              </h4>
              <p className="bc-strategy-text">{EXPLANATION[key]}</p>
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
      {strategies.optimal == null && !hasPv ? (
        <p className="bc-note">
          Optimal styring (beta) beregnes kun, når der er solceller. Uden solceller kender
          prisoptimeret styring allerede priserne for næste døgn og når stort set det samme.
        </p>
      ) : null}
    </>
  );
}
