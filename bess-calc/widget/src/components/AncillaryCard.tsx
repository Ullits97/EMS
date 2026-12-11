// Result page: ancillary services ("systemydelser") via an aggregator, shown
// separately from the battery's own savings (ancillary hook).
import { finite } from "../ancillary";
import { dkk, num, paybackYearsText } from "../format";
import type { AncillaryResult } from "../types";

interface Props {
  ancillary: AncillaryResult;
  strategyKey: string; // the strategy of the headline (price_optimized)
  strategyLabel: string;
  lifetimeYears: number;
  avgRange: string; // "2026–2040" (or "15 år" for older results)
  year1Label: string; // "2026 (år 1)"
}

const money = (v: unknown): string => {
  const x = finite(v);
  return x === null ? "–" : dkk(x);
};
const perYear = (v: unknown): string => {
  const x = finite(v);
  return x === null ? "–" : `${dkk(x)}/år`;
};
const signed = (v: unknown): string => {
  const x = finite(v);
  if (x === null) return "–";
  return x > 0 ? `+${dkk(x)}/år` : `${dkk(x)}/år`;
};

function Stat({
  label,
  avg,
  year1,
  year1Label,
  tone,
}: {
  label: string;
  avg: string;
  year1: string;
  year1Label: string;
  tone?: "good" | "bad";
}) {
  return (
    <div className={"bc-stat" + (tone ? ` bc-anc-stat--${tone}` : "")}>
      <span className="bc-stat-label">{label}</span>
      <span className="bc-stat-value">{avg}</span>
      <span className="bc-stat-sub">
        {year1Label}: {year1}
      </span>
    </div>
  );
}

/** End a sentence with one period ("12.951 kr." already has one). */
function sentence(text: string): string {
  return text.endsWith(".") ? text : `${text}.`;
}

export function AncillaryCard({
  ancillary: a,
  strategyKey,
  strategyLabel,
  lifetimeYears,
  avgRange,
  year1Label,
}: Props) {
  const effect = a.strategies?.[strategyKey];
  const netAvg = finite(effect?.net_gain_dkk_avg);
  const hours = finite(a.reserved_hours_per_year);
  const allYear = hours !== null && hours >= 8700;
  const share = finite(a.aggregator_share);
  const priceScale = finite(a.year1_price_scale);
  const lastFactor = Array.isArray(a.price_factor_by_year)
    ? finite(a.price_factor_by_year[a.price_factor_by_year.length - 1])
    : null;
  const firstFactor = Array.isArray(a.price_factor_by_year) ? finite(a.price_factor_by_year[0]) : null;
  const decline =
    lastFactor !== null && firstFactor !== null && firstFactor > 0
      ? Math.round((1 - lastFactor / firstFactor) * 100)
      : null;

  return (
    <div className="bc-anc" data-testid="ancillary-card">
      <p className="bc-anc-lead">
        <strong>{a.label_da}</strong> via en aggregator: {num(a.reserved_kw, 1)} kW af batteriet er
        reserveret {allYear ? "hele året" : `${num(hours ?? 0, 0)} timer om året`}
        {a.reserved_kw_source === "clamped" ? " (begrænset af batteriets effekt og kapacitet)" : ""}.
        I de timer holder batteriet {num(a.reservoir_up_kwh, 1)} kWh klar til at levere og{" "}
        {num(a.reservoir_down_kwh, 1)} kWh fri plads, og din egen styring må bruge mindre effekt.
      </p>

      <div className="bc-anc-grid">
        <Stat
          label={`Indtægt efter aggregatorens andel (gns. ${avgRange})`}
          avg={perYear(a.revenue_net_dkk_avg)}
          year1={perYear(a.revenue_net_dkk_year1)}
          year1Label={year1Label}
        />
        <Stat
          label={`Tabt besparelse pga. reservationen (gns. ${avgRange})`}
          avg={perYear(effect?.lost_value_dkk_avg)}
          year1={perYear(effect?.lost_value_dkk_year1)}
          year1Label={year1Label}
        />
        <Stat
          label={`Aktiveret energi og tab (gns. ${avgRange})`}
          avg={perYear(a.activation_cost_dkk_avg)}
          year1={perYear(a.activation_cost_dkk_year1)}
          year1Label={year1Label}
        />
        <Stat
          label={`Nettogevinst ved systemydelser (gns. ${avgRange})`}
          avg={signed(effect?.net_gain_dkk_avg)}
          year1={signed(effect?.net_gain_dkk_year1)}
          year1Label={year1Label}
          tone={netAvg === null ? undefined : netAvg > 0 ? "good" : "bad"}
        />
      </div>

      <p className="bc-hint">
        Tabt besparelse gælder {strategyLabel.toLowerCase()}; aktiveret energi er et forsigtigt
        skøn til husstandens egne elpriser.
      </p>

      {effect ? (
        <p className="bc-anc-total">
          Batteri + systemydelser i alt: {perYear(effect.total_with_ancillary_dkk_avg)} i gennemsnit
          (uden systemydelser: {perYear(effect.savings_without_dkk_avg)}). Tilbagebetalingstid med
          systemydelser:{" "}
          {paybackYearsText(
            finite(effect.payback_years_with_ancillary),
            finite(effect.payback_years_with_ancillary),
            `over ${lifetimeYears} år`,
          )}
          ; nutidsværdi {sentence(money(effect.npv_dkk_with_ancillary))}
          {finite(effect.soh_end_of_life_pct_with) !== null &&
          finite(effect.soh_end_of_life_pct_without) !== null
            ? ` Restkapacitet efter ${lifetimeYears} år: ${num(
                effect.soh_end_of_life_pct_with as number,
                0,
              )} % med systemydelser, ${num(effect.soh_end_of_life_pct_without as number, 0)} % uden.`
            : ""}
        </p>
      ) : null}

      {netAvg !== null && netAvg <= 0 ? (
        <p className="bc-note">
          Med disse forudsætninger betaler systemydelser sig ikke for dette batteri: den tabte
          besparelse og den aktiverede energi koster mere, end indtægten giver.
        </p>
      ) : null}

      <ul className="bc-anc-facts">
        <li>
          Kræver en aftale med en aggregator, der understøtter dit batteri og har det godkendt hos
          Energinet. Aggregatoren beholder her {share === null ? "–" : `${num(share * 100, 0)} %`} af
          betalingen
          {finite(a.fixed_fee_dkk_yr) ? ` og et gebyr på ${money(a.fixed_fee_dkk_yr)}/år` : ""}; vilkår
          og binding varierer.
        </li>
        <li>
          Indtægten bygger på Energinets historiske kapacitetspriser
          {priceScale !== null ? `, skaleret til prisniveauet i år 1 (×${num(priceScale, 2)})` : ""}.
          Priserne er faldet kraftigt siden 2024, og beregningen antager, at de falder yderligere
          {decline !== null ? ` (ca. ${decline} % lavere i sidste år end i år 1)` : ""}. Det er et
          skøn, ikke en garanti.
        </li>
        <li>
          aFRR og mFRR er ikke med: de kræver bud på mindst 1 MW og krav, som ingen aggregator i dag
          opfylder med hjemmebatterier. Indtægten kan være skattepligtig.
        </li>
      </ul>
    </div>
  );
}
