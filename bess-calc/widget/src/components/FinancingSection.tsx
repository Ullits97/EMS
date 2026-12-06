import { useState } from "react";
import type { SimulationRequest, SimulationResult } from "../types";
import type { FinancingOffer, FinancingResult, FinancingSpec } from "../financingTypes";
import { dkk } from "../format";
import "../financing.css";

interface Props {
  offer: FinancingOffer;
  result: SimulationResult;
  simulate: (request: SimulationRequest) => Promise<SimulationResult>;
}

const MAX_RATE_PCT = 25; // Danish debitorrente cap (kreditaftaleloven § 7 a)

// Typographic minus so negative ranges read clearly ("−453 til −434 kr.").
const kr = (v: number): string => {
  const r = Math.round(v);
  return (r < 0 ? "−" : "") + Math.abs(r).toLocaleString("da-DK");
};

function krRange(low: number, high: number, unit = " kr."): string {
  const l = Math.round(Math.min(low, high));
  const h = Math.round(Math.max(low, high));
  if (Math.abs(h - l) < 10) return `${kr(l)}${unit}`;
  return l < 0 ? `${kr(l)} til ${kr(h)}${unit}` : `${kr(l)}–${kr(h)}${unit}`;
}

const valueClass = (v: number): string =>
  v < 0 ? "bc-stat-value bc-fin-neg" : "bc-stat-value";

const pct = (fraction: number): string =>
  `${(fraction * 100).toLocaleString("da-DK", { minimumFractionDigits: 2, maximumFractionDigits: 2 })} %`;

// Whole kroner: digits only (thousands separators are stripped on input).
function parseKr(text: string): number | null {
  return text === "" ? null : Number(text);
}

// Percent: accepts both "6,95" and "6.95".
function parseRate(text: string): number | null {
  const cleaned = text.replace(",", ".");
  if (cleaned === "" || (cleaned.match(/\./g) ?? []).length > 1) return null;
  const value = Number(cleaned);
  return Number.isFinite(value) ? value : null;
}

function financedPrice(result: SimulationResult): number {
  const echo = result.input_echo;
  return echo.battery.price_dkk_installed + (echo.pv?.price_dkk_installed ?? 0);
}

function breakEvenText(f: FinancingResult, horizon: number): string {
  const { break_even_year_low: lo, break_even_year_high: hi } = f;
  if (lo == null && hi == null) return `Ikke inden for ${horizon} år`;
  if (lo != null && hi != null) return lo === hi ? `År ${lo}` : `År ${lo}–${hi}`;
  return `År ${lo ?? hi} eller senere`;
}

export function FinancingSection({ offer, result, simulate }: Props) {
  const price = financedPrice(result);
  const [enabled, setEnabled] = useState(false);
  const [downText, setDownText] = useState(
    String(Math.round((price * offer.default_down_payment_pct) / 100)),
  );
  const [term, setTerm] = useState(offer.default_term_years);
  const [rateText, setRateText] = useState(
    offer.default_interest_rate_pct.toLocaleString("da-DK"),
  );
  const [financing, setFinancing] = useState<FinancingResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const down = parseKr(downText);
  const ratePct = parseRate(rateText);
  const inputError =
    down == null || down < 0
      ? "Angiv en udbetaling på 0 kr. eller mere."
      : down >= price
        ? `Udbetalingen skal være mindre end prisen (${dkk(price)}).`
        : ratePct == null || ratePct < 0 || ratePct > MAX_RATE_PCT
          ? `Angiv en rente mellem 0 og ${MAX_RATE_PCT} %.`
          : null;

  async function calculate(): Promise<void> {
    if (inputError || down == null || ratePct == null) return;
    const spec: FinancingSpec = {
      down_payment_dkk: down,
      term_years: term,
      annual_interest_rate: ratePct / 100,
      establishment_fee_dkk: offer.establishment_fee_dkk,
    };
    setLoading(true);
    setError(null);
    try {
      const res = await simulate({ ...result.input_echo, financing: spec });
      setFinancing(res.financing ?? null);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setLoading(false);
    }
  }

  function toggle(on: boolean): void {
    setEnabled(on);
    if (on && !financing) void calculate();
  }

  const horizon = result.input_echo.battery.lifetime_years;
  const f = financing;

  return (
    <section className="bc-fin" aria-labelledby="bc-fin-title">
      <div className="bc-fin-head">
        <h3 className="bc-section-title" id="bc-fin-title">
          Finansiering
        </h3>
        <label className="bc-fin-switch">
          <input
            type="checkbox"
            role="switch"
            checked={enabled}
            onChange={(e) => toggle(e.target.checked)}
          />
          <span>Vis eksempel med lån</span>
        </label>
      </div>
      <p className="bc-hint">
        Se hvad det koster om måneden, hvis anlægget{" "}
        {result.input_echo.pv?.price_dkk_installed ? "(solceller + batteri) " : ""}
        finansieres med lån{offer.partner_name ? ` via ${offer.partner_name}` : ""}.
      </p>

      {enabled ? (
        <div className="bc-fin-body">
          <form
            className="bc-fin-form"
            onSubmit={(e) => {
              e.preventDefault();
              void calculate();
            }}
          >
            <div className="bc-field">
              <label className="bc-label" htmlFor="bc-fin-down">
                Udbetaling (kr.)
              </label>
              <input
                id="bc-fin-down"
                className="bc-input"
                inputMode="numeric"
                value={downText}
                onChange={(e) => setDownText(e.target.value.replace(/\D/g, ""))}
              />
            </div>
            <div className="bc-field">
              <label className="bc-label" htmlFor="bc-fin-term">
                Løbetid
              </label>
              <select
                id="bc-fin-term"
                className="bc-input"
                value={term}
                onChange={(e) => setTerm(Number(e.target.value))}
              >
                {offer.terms_years.map((t) => (
                  <option key={t} value={t}>
                    {t} år
                  </option>
                ))}
              </select>
            </div>
            <div className="bc-field">
              <label className="bc-label" htmlFor="bc-fin-rate">
                Rente (% p.a.)
              </label>
              <input
                id="bc-fin-rate"
                className="bc-input"
                inputMode="decimal"
                value={rateText}
                onChange={(e) => setRateText(e.target.value.replace(/[^\d,.]/g, ""))}
              />
            </div>
            <button
              type="submit"
              className="bc-button bc-fin-submit"
              disabled={loading || inputError != null}
            >
              {loading ? "Beregner…" : "Beregn"}
            </button>
          </form>
          {inputError ? <p className="bc-error">{inputError}</p> : null}
          {error ? <p className="bc-error">Beregningen fejlede: {error}</p> : null}

          {f ? (
            <div className={loading ? "bc-fin-result bc-fin-result--stale" : "bc-fin-result"}>
              <p className="bc-fin-summary">
                Månedlig ydelse <strong>{kr(f.monthly_payment_dkk)} kr.</strong> – forventet
                månedlig besparelse{" "}
                <strong>
                  {krRange(f.monthly_savings_avg_dkk_low, f.monthly_savings_avg_dkk_high)}
                </strong>
              </p>
              <p className="bc-hint">
                Besparelsen er gennemsnittet over batteriets levetid ({horizon} år). År 1:{" "}
                {krRange(f.monthly_savings_year1_dkk_low, f.monthly_savings_year1_dkk_high)} pr.
                måned.
              </p>

              <div className="bc-headline bc-fin-stats">
                <div className="bc-stat">
                  <span className="bc-stat-label">Netto pr. måned i år 1</span>
                  <span className={valueClass(f.net_monthly_year1_dkk_high)}>
                    {krRange(f.net_monthly_year1_dkk_low, f.net_monthly_year1_dkk_high)}
                  </span>
                </div>
                <div className="bc-stat">
                  <span className="bc-stat-label">Tjent hjem (med lån)</span>
                  <span className="bc-stat-value">
                    {breakEvenText(f, Math.max(horizon, f.term_years))}
                  </span>
                </div>
                <div className="bc-stat">
                  <span className="bc-stat-label">Nutidsværdi med lån</span>
                  <span className={valueClass(f.npv_dkk_high)}>
                    {krRange(f.npv_dkk, f.npv_dkk_high)}
                  </span>
                </div>
              </div>

              <div className="bc-fin-example">
                <p className="bc-fin-example-title">
                  Illustrativt eksempel – ikke et kredittilbud
                </p>
                <dl className="bc-fin-dl">
                  <dt>Anlæggets pris</dt>
                  <dd>{kr(f.financed_price_dkk)} kr.</dd>
                  <dt>Udbetaling</dt>
                  <dd>{kr(f.down_payment_dkk)} kr.</dd>
                  <dt>Lånebeløb</dt>
                  <dd>{kr(f.loan_amount_dkk)} kr.</dd>
                  <dt>Løbetid</dt>
                  <dd>{f.term_months} måneder</dd>
                  <dt>Fast debitorrente</dt>
                  <dd>{pct(f.annual_interest_rate)} p.a.</dd>
                  <dt>Etableringsgebyr</dt>
                  <dd>{kr(f.establishment_fee_dkk)} kr.</dd>
                  <dt>ÅOP</dt>
                  <dd>
                    <strong>{pct(f.aaop)}</strong>
                  </dd>
                  <dt>Samlede kreditomkostninger</dt>
                  <dd>{kr(f.total_credit_cost_dkk)} kr.</dd>
                  <dt>Samlet beløb at tilbagebetale</dt>
                  <dd>{kr(f.total_repayable_dkk)} kr.</dd>
                  <dt>Samlet pris inkl. udbetaling</dt>
                  <dd>{kr(f.total_cost_incl_down_payment_dkk)} kr.</dd>
                </dl>
              </div>

              <details className="bc-details">
                <summary>År for år</summary>
                <div className="bc-table-wrap">
                  <table className="bc-table bc-fin-table">
                    <thead>
                      <tr>
                        <th>År</th>
                        <th>Ydelser (kr.)</th>
                        <th>Besparelse (kr.)</th>
                        <th>Akkumuleret (kr.)*</th>
                      </tr>
                    </thead>
                    <tbody>
                      {f.years.map((y) => (
                        <tr key={y.year}>
                          <td>{y.year}</td>
                          <td>{kr(y.loan_payments_dkk)}</td>
                          <td>{krRange(y.savings_dkk_low, y.savings_dkk_high, "")}</td>
                          <td>{krRange(y.cumulative_dkk_low, y.cumulative_dkk_high, "")}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <p className="bc-hint">
                  * Akkumuleret netto: besparelser minus ydelser og udbetaling.
                </p>
              </details>

              <ul className="bc-fin-notes">
                {f.notes_da.map((n) => (
                  <li key={n}>{n}</li>
                ))}
                {offer.partner_text_da ? <li>{offer.partner_text_da}</li> : null}
              </ul>
            </div>
          ) : loading ? (
            <p className="bc-hint">Beregner finansiering…</p>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}
