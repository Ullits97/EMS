import type { FieldDef, FieldValue } from "../advanced/fields";
import { fieldHelp, fieldLabel, optionLabel, rangeHint } from "../advanced/fields";
import { useContext } from "react";
import { LangContext, useT } from "../i18n";

interface Props {
  field: FieldDef;
  value: FieldValue;
  defaultValue: FieldValue;
  changed: boolean;
  error: string | null;
  disabled?: boolean;
  disabledNote?: string;
  onChange: (value: FieldValue) => void;
  onReset: () => void;
}

const domId = (id: string): string => `bc-adv-${id.replace(/\./g, "-")}`;

export function AdvancedField({
  field,
  value,
  defaultValue,
  changed,
  error,
  disabled,
  disabledNote,
  onChange,
  onReset,
}: Props) {
  const t = useT().adv;
  const lang = useContext(LangContext);
  const label = fieldLabel(t, field);
  const help = fieldHelp(t, field);
  const id = domId(field.id);
  const hintId = `${id}-hint`;
  const errId = `${id}-err`;
  const describedBy = [hintId, error ? errId : null].filter(Boolean).join(" ");

  if (field.kind === "bool") {
    return (
      <div className={"bc-adv-field bc-adv-field--bool" + (changed ? " is-changed" : "")}>
        <label className="bc-check" htmlFor={id}>
          <input
            id={id}
            type="checkbox"
            checked={value === true}
            disabled={disabled}
            onChange={(e) => onChange(e.target.checked)}
          />{" "}
          {label}
        </label>
        {changed ? (
          <button type="button" className="bc-adv-reset" onClick={onReset}>
            {t.reset}
          </button>
        ) : null}
      </div>
    );
  }

  const defaultText =
    field.kind === "select"
      ? optionLabel(t, field, String(defaultValue))
      : String(defaultValue) === ""
        ? t.notSet
        : lang === "da"
          ? String(defaultValue).replace(".", ",")
          : String(defaultValue);

  return (
    <div className={"bc-adv-field" + (changed ? " is-changed" : "") + (error ? " has-error" : "")}>
      <label className="bc-label" htmlFor={id}>
        {label}
      </label>
      <div className="bc-adv-input-row">
        {field.kind === "select" ? (
          <select
            id={id}
            className="bc-input"
            value={String(value)}
            disabled={disabled}
            aria-describedby={describedBy}
            onChange={(e) => onChange(e.target.value)}
          >
            {field.options.map((o) => (
              <option key={o} value={o}>
                {optionLabel(t, field, o)}
              </option>
            ))}
          </select>
        ) : (
          <>
            <input
              id={id}
              className="bc-input"
              inputMode="decimal"
              value={String(value)}
              placeholder={field.optional ? t.notSet : undefined}
              disabled={disabled}
              aria-invalid={error ? true : undefined}
              aria-describedby={describedBy}
              onChange={(e) => onChange(e.target.value)}
            />
            {t.units[field.unit] ? <span className="bc-adv-unit">{t.units[field.unit]}</span> : null}
          </>
        )}
      </div>
      <p className="bc-adv-hint" id={hintId}>
        {disabled && disabledNote
          ? disabledNote
          : field.kind === "number"
            ? rangeHint(field, t)
            : null}
        {help && !(disabled && disabledNote) ? (
          <span className="bc-adv-help">{help}</span>
        ) : null}
        {changed && !disabled ? (
          <button
            type="button"
            className="bc-adv-reset"
            onClick={onReset}
            aria-label={t.resetTo(label, defaultText)}
          >
            {t.resetShort(defaultText)}
          </button>
        ) : null}
      </p>
      {error ? (
        <p className="bc-error bc-adv-error" id={errId} role="alert">
          {error}
        </p>
      ) : null}
    </div>
  );
}
