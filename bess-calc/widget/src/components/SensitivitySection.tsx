import type { SensitivityAnalysis } from "../types";
import { dkk } from "../format";
import { npvUncertaintyText, paybackUncertaintyText } from "./PriceUncertaintyNote";
import "../insights.css";

interface Props {
  sensitivity: SensitivityAnalysis;
  lifetime: number;
}

/**
 * Tornado chart of NPV swings (price-optimized strategy, headline NPV), drawn
 * with plain CSS. Every bar has its values written out next to it, so the
 * colours (lower / higher than the main result) are never the only cue.
 */
export function SensitivitySection({ sensitivity, lifetime }: Props) {
  const { tornado, base_npv_dkk: base, price_uncertainty: pu } = sensitivity;
  if (tornado.length === 0) return null;

  const caseLabel = (key: string | null): string =>
    key == null
      ? "Hovedberegning"
      : (sensitivity.cases.find((c) => c.key === key)?.label_da ?? key);

  const values = tornado.flatMap((b) => [b.npv_low_dkk, b.npv_high_dkk]).concat(base, 0);
  const rawMin = Math.min(...values);
  const rawMax = Math.max(...values);
  const pad = (rawMax - rawMin) * 0.04 || 1;
  const min = rawMin - pad;
  const max = rawMax + pad;
  const pos = (v: number): number => ((v - min) / (max - min)) * 100;
  const basePos = pos(base);
  const zeroPos = pos(0);

  return (
    <details className="bc-details bc-insight" id="bc-foelsomhed">
      <summary>Følsomhed: hvad hvis priserne bliver anderledes?</summary>
      <div className="bc-insight-body">
        <p className="bc-insight-lead">
          Elpriser og tariffer kendes ikke for de næste {lifetime} år. Her ændres én forudsætning ad
          gangen, og vi viser, hvor meget nutidsværdien (prisoptimeret styring) flytter sig. Den
          længste bjælke er den største usikkerhed.
        </p>
        <p className="bc-insight-summary">
          Samlet med prisusikkerhed: tilbagebetaling{" "}
          <strong>{paybackUncertaintyText(pu, lifetime)}</strong>, nutidsværdi{" "}
          <strong>{npvUncertaintyText(pu)}</strong>.
        </p>

        <div className="bc-key" aria-hidden="true">
          <span className="bc-key-item">
            <span className="bc-swatch bc-swatch--low" /> Lavere end hovedberegningen
          </span>
          <span className="bc-key-item">
            <span className="bc-swatch bc-swatch--high" /> Højere end hovedberegningen
          </span>
        </div>

        <ol className="bc-tornado">
          {tornado.map((bar) => {
            const lowW = Math.max(basePos - pos(bar.npv_low_dkk), 0);
            const highW = Math.max(pos(bar.npv_high_dkk) - basePos, 0);
            return (
              <li key={bar.driver} className="bc-tornado-row">
                <div className="bc-tornado-head">
                  <span className="bc-tornado-label">{bar.label_da}</span>
                  <span className="bc-tornado-swing">spænd {dkk(bar.swing_dkk)}</span>
                </div>
                <div className="bc-tornado-track" aria-hidden="true">
                  {zeroPos > 0 && zeroPos < 100 ? (
                    <span className="bc-tornado-zero" style={{ left: `${zeroPos}%` }} />
                  ) : null}
                  {lowW > 0 ? (
                    <span
                      className="bc-tornado-bar bc-tornado-bar--low"
                      style={{ left: `${basePos - lowW}%`, width: `${lowW}%` }}
                    />
                  ) : null}
                  {highW > 0 ? (
                    <span
                      className="bc-tornado-bar bc-tornado-bar--high"
                      style={{ left: `${basePos}%`, width: `${highW}%` }}
                    />
                  ) : null}
                  <span className="bc-tornado-base" style={{ left: `${basePos}%` }} />
                </div>
                <div className="bc-tornado-values">
                  <span>
                    {caseLabel(bar.low_case)}: <strong>{dkk(bar.npv_low_dkk)}</strong>
                  </span>
                  <span>
                    {caseLabel(bar.high_case)}: <strong>{dkk(bar.npv_high_dkk)}</strong>
                  </span>
                </div>
              </li>
            );
          })}
        </ol>
        <p className="bc-chart-caption">
          Fuldt optrukket lodret streg: hovedberegningen ({dkk(base)}).
          {zeroPos > 0 && zeroPos < 100
            ? " Stiplet streg: 0 kr. (batteriet tjener sig netop hjem)."
            : ""}
        </p>
      </div>
    </details>
  );
}

/** Danish assumption texts of the sensitivity analysis, for the "Forudsætninger" section. */
export function SensitivityAssumptions({
  sensitivity,
}: {
  sensitivity: SensitivityAnalysis | null | undefined;
}) {
  if (!sensitivity) return null;
  return (
    <>
      <h4 className="bc-assumptions-subtitle">Følsomhedsanalyse og prisusikkerhed</h4>
      <ul>
        {sensitivity.assumptions.map((a) => (
          <li key={a}>{a}</li>
        ))}
      </ul>
    </>
  );
}
