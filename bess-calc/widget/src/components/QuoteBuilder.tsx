import { parseNumber } from "../advanced/fields";
import { MAX_MARGIN_PCT, computeQuote, type QuoteInput } from "../advanced/quote";
import { dkk } from "../format";

export type QuoteText = Record<Exclude<keyof QuoteInput, "vatIncluded">, string> & {
  vatIncluded: boolean;
};

export const DEFAULT_QUOTE_TEXT: QuoteText = {
  batteryCost: "",
  inverterCost: "",
  pvCost: "",
  mountingCost: "",
  installHours: "",
  hourlyRate: "650",
  otherCost: "",
  marginPct: "25",
  vatIncluded: true,
  discountDkk: "",
};

const FIELDS: { key: Exclude<keyof QuoteInput, "vatIncluded">; label: string; unit: string; max: number }[] = [
  { key: "batteryCost", label: "Batteri (kostpris)", unit: "kr.", max: 2_000_000 },
  { key: "inverterCost", label: "Inverter (kostpris)", unit: "kr.", max: 500_000 },
  { key: "pvCost", label: "Solcellepaneler (kostpris)", unit: "kr.", max: 2_000_000 },
  { key: "mountingCost", label: "Montagesystem (kostpris)", unit: "kr.", max: 500_000 },
  { key: "installHours", label: "Installation", unit: "timer", max: 500 },
  { key: "hourlyRate", label: "Timepris", unit: "kr./time", max: 5_000 },
  { key: "otherCost", label: "Andet (kostpris)", unit: "kr.", max: 1_000_000 },
  { key: "marginPct", label: "Avance (dækningsgrad)", unit: "%", max: MAX_MARGIN_PCT },
  { key: "discountDkk", label: "Rabat (ekskl. moms)", unit: "kr.", max: 1_000_000 },
];

export function quoteFromText(t: QuoteText): { quote: QuoteInput; errors: Record<string, string> } {
  const errors: Record<string, string> = {};
  const quote = { vatIncluded: t.vatIncluded } as QuoteInput;
  for (const f of FIELDS) {
    const text = t[f.key].trim();
    const v = text === "" ? 0 : parseNumber(text);
    if (Number.isNaN(v)) errors[f.key] = "Skal være et tal.";
    else if (v < 0 || v > f.max) {
      errors[f.key] = `Skal være mellem 0 og ${f.max.toLocaleString("da-DK")} ${f.unit}.`;
    }
    quote[f.key] = Number.isNaN(v) ? 0 : v;
  }
  return { quote, errors };
}

export function quoteToText(q: QuoteInput): QuoteText {
  const t = { ...DEFAULT_QUOTE_TEXT, vatIncluded: q.vatIncluded };
  for (const f of FIELDS) t[f.key] = q[f.key] ? String(q[f.key]) : f.key === "marginPct" ? "0" : "";
  return t;
}

interface Props {
  text: QuoteText;
  includePv: boolean;
  useQuote: boolean;
  onChange: (text: QuoteText) => void;
  onUseQuote: (use: boolean) => void;
}

export function QuoteBuilder({ text, includePv, useQuote, onChange, onUseQuote }: Props) {
  const { quote, errors } = quoteFromText(text);
  const q = computeQuote(quote, includePv);
  return (
    <div className="bc-adv-quote">
      <p className="bc-hint">
        Kostpriser ekskl. moms. Avancen er dækningsgrad (andel af salgsprisen ekskl. moms).
      </p>
      <div className="bc-adv-grid">
        {FIELDS.map((f) => {
          const id = `bc-quote-${f.key}`;
          return (
            <div key={f.key} className={"bc-adv-field" + (errors[f.key] ? " has-error" : "")}>
              <label className="bc-label" htmlFor={id}>
                {f.label}
              </label>
              <div className="bc-adv-input-row">
                <input
                  id={id}
                  className="bc-input"
                  inputMode="decimal"
                  placeholder="0"
                  value={text[f.key]}
                  aria-invalid={errors[f.key] ? true : undefined}
                  aria-describedby={errors[f.key] ? `${id}-err` : undefined}
                  onChange={(e) => onChange({ ...text, [f.key]: e.target.value })}
                />
                <span className="bc-adv-unit">{f.unit}</span>
              </div>
              {errors[f.key] ? (
                <p className="bc-error bc-adv-error" id={`${id}-err`} role="alert">
                  {errors[f.key]}
                </p>
              ) : null}
            </div>
          );
        })}
      </div>
      <label className="bc-check">
        <input
          type="checkbox"
          checked={text.vatIncluded}
          onChange={(e) => onChange({ ...text, vatIncluded: e.target.checked })}
        />{" "}
        Tillæg moms (25 %)
      </label>
      <div className="bc-adv-quote-total" aria-live="polite">
        <span>Kundepris {text.vatIncluded ? "inkl. moms" : "ekskl. moms"}</span>
        <strong>{dkk(q.customerTotalDkk)}</strong>
      </div>
      <p className="bc-adv-margin">
        Avance: {dkk(q.marginDkk)} ({q.marginPctEffective.toLocaleString("da-DK", { maximumFractionDigits: 1 })} %)
        · kun synlig for installatør
      </p>
      <label className="bc-check">
        <input
          type="checkbox"
          checked={useQuote}
          disabled={q.customerTotalDkk <= 0}
          onChange={(e) => onUseQuote(e.target.checked)}
        />{" "}
        Brug tilbudsprisen som investering i beregningen (tilbagebetaling og nutidsværdi)
      </label>
      {useQuote && q.customerTotalDkk > 0 ? (
        <p className="bc-hint">
          Fordeling: batteri {dkk(q.batteryShareDkk)}
          {includePv ? ` · solceller ${dkk(q.pvShareDkk)}` : ""} (fælles poster fordeles
          forholdsmæssigt).
        </p>
      ) : null}
    </div>
  );
}
