import { useState } from "react";
import type { SimulationRequest, SimulationResult } from "../types";
import type { FinancingOffer, FinancingResult, FinancingSpec } from "../financingTypes";
import { dkk, formatLanguage, num } from "../format";
import { errorMessage } from "../api";
import { type Dict, useT } from "../i18n";
import "../financing.css";

interface Props {
  offer: FinancingOffer;
  result: SimulationResult;
  simulate: (request: SimulationRequest) => Promise<SimulationResult>;
}

const MAX_RATE_PCT = 25; // Danish debitorrente cap (kreditaftaleloven § 7 a)

// Whole amounts without unit (table cells), typographic minus via num().
const kr = (v: number): string => num(Math.round(v) || 0);

function krRange(t: Dict, low: number, high: number, withUnit = true): string {
  const l = Math.round(Math.min(low, high));
  const h = Math.round(Math.max(low, high));
  const fmt = withUnit ? dkk : kr;
  if (Math.abs(h - l) < 10) return fmt(l);
  if (!withUnit) return l < 0 ? `${kr(l)} ${t.financing.rangeTo} ${kr(h)}` : `${kr(l)}–${kr(h)}`;
  return `${dkk(l)} ${t.financing.rangeTo} ${dkk(h)}`;
}

const valueClass = (v: number): string =>
  v < 0 ? "bc-stat-value bc-fin-neg" : "bc-stat-value";

const pct = (fraction: number): string =>
  `${(fraction * 100).toLocaleString(formatLanguage() === "da" ? "da-DK" : "en-GB", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })} %`;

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

function breakEvenText(t: Dict, f: FinancingResult, horizon: number): string {
  const { break_even_year_low: lo, break_even_year_high: hi } = f;
  if (lo == null && hi == null) return t.financing.notWithin(horizon);
  if (lo != null && hi != null) return lo === hi ? t.financing.yearN(lo) : t.financing.yearRange(lo, hi);
  return t.financing.yearOrLater((lo ?? hi) as number);
}

export function FinancingSection({ offer, result, simulate }: Props) {
  const t = useT();
  const tf = t.financing;
  const lang = formatLanguage();
  const price = financedPrice(result);
  const [enabled, setEnabled] = useState(false);
  const [downText, setDownText] = useState(
    String(Math.round((price * offer.default_down_payment_pct) / 100)),
  );
  const [term, setTerm] = useState(offer.default_term_years);
  const [rateText, setRateText] = useState(
    offer.default_interest_rate_pct.toLocaleString(lang === "da" ? "da-DK" : "en-GB"),
  );
  const [financing, setFinancing] = useState<FinancingResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<unknown>(null);

  const down = parseKr(downText);
  const ratePct = parseRate(rateText);
  const inputError =
    down == null || down < 0
      ? tf.errDown
      : down >= price
        ? tf.errDownTooHigh(dkk(price))
        : ratePct == null || ratePct < 0 || ratePct > MAX_RATE_PCT
          ? tf.errRate(MAX_RATE_PCT)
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
      setError(err);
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
  const partnerText =
    lang === "en" ? (offer.partner_text_en ?? offer.partner_text_da) : offer.partner_text_da;
  const notes = f ? (f.notes ?? f.notes_da) : [];

  return (
    <section className="bc-fin" aria-labelledby="bc-fin-title">
      <div className="bc-fin-head">
        <h3 className="bc-section-title" id="bc-fin-title">
          {tf.title}
        </h3>
        <label className="bc-fin-switch">
          <input
            type="checkbox"
            role="switch"
            checked={enabled}
            onChange={(e) => toggle(e.target.checked)}
          />
          <span>{tf.toggle}</span>
        </label>
      </div>
      <p className="bc-hint">
        {tf.intro(Boolean(result.input_echo.pv?.price_dkk_installed), offer.partner_name ?? null)}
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
                {tf.downPayment}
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
                {tf.term}
              </label>
              <select
                id="bc-fin-term"
                className="bc-input"
                value={term}
                onChange={(e) => setTerm(Number(e.target.value))}
              >
                {offer.terms_years.map((y) => (
                  <option key={y} value={y}>
                    {tf.termYears(y)}
                  </option>
                ))}
              </select>
            </div>
            <div className="bc-field">
              <label className="bc-label" htmlFor="bc-fin-rate">
                {tf.rate}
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
              {loading ? tf.calculating : tf.calculate}
            </button>
          </form>
          {inputError ? <p className="bc-error">{inputError}</p> : null}
          {error ? <p className="bc-error">{tf.failed(errorMessage(error, t))}</p> : null}

          {f ? (
            <div className={loading ? "bc-fin-result bc-fin-result--stale" : "bc-fin-result"}>
              <p className="bc-fin-summary">
                {tf.summaryPayment} <strong>{dkk(f.monthly_payment_dkk)}</strong> –{" "}
                {tf.summarySavings}{" "}
                <strong>
                  {krRange(t, f.monthly_savings_avg_dkk_low, f.monthly_savings_avg_dkk_high)}
                </strong>
              </p>
              <p className="bc-hint">
                {tf.savingsNote(
                  horizon,
                  krRange(t, f.monthly_savings_year1_dkk_low, f.monthly_savings_year1_dkk_high),
                )}
              </p>

              <div className="bc-headline bc-fin-stats">
                <div className="bc-stat">
                  <span className="bc-stat-label">{tf.netYear1}</span>
                  <span className={valueClass(f.net_monthly_year1_dkk_high)}>
                    {krRange(t, f.net_monthly_year1_dkk_low, f.net_monthly_year1_dkk_high)}
                  </span>
                </div>
                <div className="bc-stat">
                  <span className="bc-stat-label">{tf.breakEven}</span>
                  <span className="bc-stat-value">
                    {breakEvenText(t, f, Math.max(horizon, f.term_years))}
                  </span>
                </div>
                <div className="bc-stat">
                  <span className="bc-stat-label">{tf.npv}</span>
                  <span className={valueClass(f.npv_dkk_high)}>
                    {krRange(t, f.npv_dkk, f.npv_dkk_high)}
                  </span>
                </div>
              </div>

              <div className="bc-fin-example">
                <p className="bc-fin-example-title">{tf.exampleTitle}</p>
                <dl className="bc-fin-dl">
                  <dt>{tf.price}</dt>
                  <dd>{dkk(f.financed_price_dkk)}</dd>
                  <dt>{tf.down}</dt>
                  <dd>{dkk(f.down_payment_dkk)}</dd>
                  <dt>{tf.loan}</dt>
                  <dd>{dkk(f.loan_amount_dkk)}</dd>
                  <dt>{tf.termLabel}</dt>
                  <dd>{tf.months(f.term_months)}</dd>
                  <dt>{tf.fixedRate}</dt>
                  <dd>
                    {pct(f.annual_interest_rate)} {tf.perAnnum}
                  </dd>
                  <dt>{tf.fee}</dt>
                  <dd>{dkk(f.establishment_fee_dkk)}</dd>
                  <dt>{tf.aaop}</dt>
                  <dd>
                    <strong>{pct(f.aaop)}</strong>
                  </dd>
                  <dt>{tf.creditCost}</dt>
                  <dd>{dkk(f.total_credit_cost_dkk)}</dd>
                  <dt>{tf.repayable}</dt>
                  <dd>{dkk(f.total_repayable_dkk)}</dd>
                  <dt>{tf.totalCost}</dt>
                  <dd>{dkk(f.total_cost_incl_down_payment_dkk)}</dd>
                </dl>
              </div>

              <details className="bc-details">
                <summary>{tf.yearByYear}</summary>
                <div className="bc-table-wrap">
                  <table className="bc-table bc-fin-table">
                    <thead>
                      <tr>
                        <th>{tf.colYear}</th>
                        <th>{tf.colPayments}</th>
                        <th>{tf.colSavings}</th>
                        <th>{tf.colCumulative}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {f.years.map((y) => (
                        <tr key={y.year}>
                          <td>{y.year}</td>
                          <td>{kr(y.loan_payments_dkk)}</td>
                          <td>{krRange(t, y.savings_dkk_low, y.savings_dkk_high, false)}</td>
                          <td>{krRange(t, y.cumulative_dkk_low, y.cumulative_dkk_high, false)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <p className="bc-hint">{tf.cumulativeNote}</p>
              </details>

              <ul className="bc-fin-notes">
                {notes.map((n) => (
                  <li key={n}>{n}</li>
                ))}
                {partnerText ? <li>{partnerText}</li> : null}
              </ul>
            </div>
          ) : loading ? (
            <p className="bc-hint">{tf.calculatingFinancing}</p>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}
