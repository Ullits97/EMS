import { parseNumber } from "../advanced/fields";
import { MAX_MARGIN_PCT, computeQuote, type QuoteInput } from "../advanced/quote";
import { dkk, num } from "../format";
import { DICTS, useT, type Dict } from "../i18n";

type Adv = Dict["adv"];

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

type QuoteUnit = "dkk" | "hours" | "dkk_hour" | "pct";

// Labels: adv.quoteFields[key]; units: adv.units[unit].
const FIELDS: { key: Exclude<keyof QuoteInput, "vatIncluded">; unit: QuoteUnit; max: number }[] = [
  { key: "batteryCost", unit: "dkk", max: 2_000_000 },
  { key: "inverterCost", unit: "dkk", max: 500_000 },
  { key: "pvCost", unit: "dkk", max: 2_000_000 },
  { key: "mountingCost", unit: "dkk", max: 500_000 },
  { key: "installHours", unit: "hours", max: 500 },
  { key: "hourlyRate", unit: "dkk_hour", max: 5_000 },
  { key: "otherCost", unit: "dkk", max: 1_000_000 },
  { key: "marginPct", unit: "pct", max: MAX_MARGIN_PCT },
  { key: "discountDkk", unit: "dkk", max: 1_000_000 },
];

export function quoteFromText(
  text: QuoteText,
  t: Adv = DICTS.da.adv,
): { quote: QuoteInput; errors: Record<string, string> } {
  const errors: Record<string, string> = {};
  const quote = { vatIncluded: text.vatIncluded } as QuoteInput;
  for (const f of FIELDS) {
    const raw = text[f.key].trim();
    const v = raw === "" ? 0 : parseNumber(raw);
    if (Number.isNaN(v)) errors[f.key] = t.notNumber;
    else if (v < 0 || v > f.max) {
      errors[f.key] = t.between("0", num(f.max), ` ${t.units[f.unit]}`);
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
  const t = useT().adv;
  const { quote, errors } = quoteFromText(text, t);
  const q = computeQuote(quote, includePv, t);
  return (
    <div className="bc-adv-quote">
      <p className="bc-hint">{t.quoteHint}</p>
      <div className="bc-adv-grid">
        {FIELDS.map((f) => {
          const id = `bc-quote-${f.key}`;
          return (
            <div key={f.key} className={"bc-adv-field" + (errors[f.key] ? " has-error" : "")}>
              <label className="bc-label" htmlFor={id}>
                {t.quoteFields[f.key]}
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
                <span className="bc-adv-unit">{t.units[f.unit]}</span>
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
        {t.addVat}
      </label>
      <div className="bc-adv-quote-total" aria-live="polite">
        <span>{t.customerPrice(text.vatIncluded ? t.inclVat : t.exclVat)}</span>
        <strong>{dkk(q.customerTotalDkk)}</strong>
      </div>
      <p className="bc-adv-margin">{t.marginLine(dkk(q.marginDkk), num(q.marginPctEffective, 1))}</p>
      <label className="bc-check">
        <input
          type="checkbox"
          checked={useQuote}
          disabled={q.customerTotalDkk <= 0}
          onChange={(e) => onUseQuote(e.target.checked)}
        />{" "}
        {t.useQuote}
      </label>
      {useQuote && q.customerTotalDkk > 0 ? (
        <p className="bc-hint">{t.split(dkk(q.batteryShareDkk), includePv ? dkk(q.pvShareDkk) : "")}</p>
      ) : null}
    </div>
  );
}
