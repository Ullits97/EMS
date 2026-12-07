import "../gridServices.css";
import { useT } from "../i18n";

interface Props {
  checked: boolean;
  onChange: (checked: boolean) => void;
}

// Opt-in for the "Netydelser via aggregator" scenario. Rendered only when the
// tenant catalog has grid_services_offered: true.
export function GridServicesOptIn({ checked, onChange }: Props) {
  const t = useT();
  return (
    <fieldset className="bc-fieldset">
      <legend className="bc-legend">{t.gridServices.legend}</legend>
      <div className="bc-field">
        <label className="bc-check">
          <input
            type="checkbox"
            checked={checked}
            onChange={(e) => onChange(e.target.checked)}
          />{" "}
          {t.gridServices.optIn}
        </label>
        <p className="bc-hint bc-gs-explain">{t.gridServices.explain}</p>
      </div>
    </fieldset>
  );
}
