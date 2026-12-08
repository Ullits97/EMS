import type { FieldDef, FieldValue } from "../advanced/fields";
import { rangeHint } from "../advanced/fields";

interface Props {
  field: FieldDef;
  value: FieldValue;
  defaultValue: FieldValue;
  changed: boolean;
  error: string | null;
  disabled?: boolean;
  disabledNote?: string;
  extraHint?: string; // e.g. the DSO area for a postcode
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
  extraHint,
  onChange,
  onReset,
}: Props) {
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
          {field.label}
        </label>
        {changed ? (
          <button type="button" className="bc-adv-reset" onClick={onReset}>
            Nulstil
          </button>
        ) : null}
      </div>
    );
  }

  const defaultText =
    field.kind === "select"
      ? (field.options.find((o) => o.value === defaultValue)?.label ?? String(defaultValue))
      : String(defaultValue) === ""
        ? "ikke sat"
        : String(defaultValue).replace(".", ",");

  return (
    <div className={"bc-adv-field" + (changed ? " is-changed" : "") + (error ? " has-error" : "")}>
      <label className="bc-label" htmlFor={id}>
        {field.label}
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
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>
        ) : (
          <>
            <input
              id={id}
              className="bc-input"
              inputMode={field.kind === "text" ? "numeric" : "decimal"}
              maxLength={field.kind === "text" ? field.maxLength : undefined}
              value={String(value)}
              placeholder={field.kind === "text" ? "fx 2100" : field.optional ? "ikke sat" : undefined}
              disabled={disabled}
              aria-invalid={error ? true : undefined}
              aria-describedby={describedBy}
              onChange={(e) => onChange(e.target.value)}
            />
            {field.kind === "number" && field.unit ? <span className="bc-adv-unit">{field.unit}</span> : null}
          </>
        )}
      </div>
      <p className="bc-adv-hint" id={hintId}>
        {disabled && disabledNote
          ? disabledNote
          : field.kind === "number"
            ? rangeHint(field)
            : (extraHint ?? null)}
        {field.help && !(disabled && disabledNote) ? (
          <span className="bc-adv-help">{field.help}</span>
        ) : null}
        {changed && !disabled ? (
          <button
            type="button"
            className="bc-adv-reset"
            onClick={onReset}
            aria-label={`Nulstil ${field.label} til standard (${defaultText})`}
          >
            Nulstil ({defaultText})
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
