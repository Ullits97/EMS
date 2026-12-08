// Asks explicitly whether the customer already owns solar panels or is
// considering buying them. Existing panels are a sunk cost: the engine then
// prices only the battery (pv.ownership = "existing").

export type PvChoice = "none" | "existing" | "considering";

const OPTIONS: { value: PvChoice; label: string }[] = [
  { value: "none", label: "Nej" },
  { value: "existing", label: "Ja, jeg har solceller" },
  { value: "considering", label: "Jeg overvejer solceller" },
];

interface Props {
  value: PvChoice;
  onChange: (value: PvChoice) => void;
}

export function PvOwnershipRadios({ value, onChange }: Props) {
  return (
    <div className="bc-field">
      <span className="bc-label" id="bc-pv-choice-label">
        Har du solceller?
      </span>
      <div className="bc-radio-group" role="radiogroup" aria-labelledby="bc-pv-choice-label">
        {OPTIONS.map((o) => (
          <label key={o.value} className="bc-radio">
            <input
              type="radio"
              name="bc-pv-choice"
              value={o.value}
              checked={value === o.value}
              onChange={() => onChange(o.value)}
            />
            <span>{o.label}</span>
          </label>
        ))}
      </div>
      {value === "existing" ? (
        <p className="bc-hint">
          Dine solceller er allerede betalt, så kun batteriets pris regnes som investering.
          Solcellernes produktion indgår både med og uden batteri.
        </p>
      ) : null}
    </div>
  );
}
