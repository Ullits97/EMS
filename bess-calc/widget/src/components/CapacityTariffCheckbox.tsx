import { InfoTooltip } from "./InfoTooltip";

interface Props {
  checked: boolean;
  onChange: (checked: boolean) => void;
}

// Input-step opt-in for the hypothetical capacity-tariff scenario (only
// rendered when the tenant enables capacity_tariff_scenarios).
export function CapacityTariffCheckbox({ checked, onChange }: Props) {
  return (
    <div className="bc-field">
      <label className="bc-check">
        <input
          type="checkbox"
          checked={checked}
          onChange={(e) => onChange(e.target.checked)}
        />{" "}
        Vis scenarie med effektbetaling
        <InfoTooltip id="bc-tip-capacity-tariff" label="Forklaring: effektbetaling">
          Netselskaberne har drøftet at lade husholdninger betale for deres højeste
          effektforbrug (kW), fx i tidsrummet kl. 17-21. Scenariet er hypotetisk og viser,
          hvor meget batteriet kunne spare ekstra ved at barbere forbrugstoppene.
        </InfoTooltip>
      </label>
    </div>
  );
}
