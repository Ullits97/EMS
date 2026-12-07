import { useT } from "../i18n";
import { InfoTooltip } from "./InfoTooltip";

interface Props {
  checked: boolean;
  onChange: (checked: boolean) => void;
}

// Input-step opt-in for the hypothetical capacity-tariff scenario (only
// rendered when the tenant enables capacity_tariff_scenarios).
export function CapacityTariffCheckbox({ checked, onChange }: Props) {
  const tc = useT().capacityTariff;
  return (
    <div className="bc-field">
      <label className="bc-check">
        <input
          type="checkbox"
          checked={checked}
          onChange={(e) => onChange(e.target.checked)}
        />{" "}
        {tc.optIn}
        <InfoTooltip id="bc-tip-capacity-tariff" label={tc.tipLabel}>
          {tc.tip}
        </InfoTooltip>
      </label>
    </div>
  );
}
