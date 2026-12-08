// Small CO₂ card on the result page (engine: co2.py, docs/co2.md). Renders
// nothing when the result carries no CO₂ block.
import type { Co2Summary } from "../types";
import { co2Texts } from "../co2";
import { STRATEGY_SHORT } from "./StrategyCards";
import "./co2.css";

interface Props {
  co2: Co2Summary | null | undefined;
  strategy: string; // the headline strategy (price_optimized)
  hasPv: boolean;
  year1Label: string; // "2026 (år 1)"
}

export function Co2Card({ co2, strategy, hasPv, year1Label }: Props) {
  const texts = co2Texts(co2, strategy, hasPv, year1Label, STRATEGY_SHORT);
  if (!texts) return null;
  const label = STRATEGY_SHORT[strategy] ?? strategy;
  return (
    <section className={`bc-co2 bc-co2--${texts.tone}`} aria-labelledby="bc-co2-title">
      <h3 className="bc-co2-title" id="bc-co2-title">
        CO₂ · {label.toLowerCase()} styring, {year1Label}
      </h3>
      <p className="bc-co2-headline">{texts.headline}</p>
      {texts.details.map((d) => (
        <p key={d} className="bc-co2-detail">
          {d}
        </p>
      ))}
      {texts.others ? <p className="bc-co2-detail">{texts.others}</p> : null}
      <p className="bc-co2-source">{texts.source}</p>
    </section>
  );
}
