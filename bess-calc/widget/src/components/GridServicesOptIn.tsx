import "../gridServices.css";

interface Props {
  checked: boolean;
  onChange: (checked: boolean) => void;
}

// Opt-in for the "Netydelser via aggregator" scenario. Rendered only when the
// tenant catalog has grid_services_offered: true.
export function GridServicesOptIn({ checked, onChange }: Props) {
  return (
    <fieldset className="bc-fieldset">
      <legend className="bc-legend">Netydelser (valgfrit)</legend>
      <div className="bc-field">
        <label className="bc-check">
          <input
            type="checkbox"
            checked={checked}
            onChange={(e) => onChange(e.target.checked)}
          />{" "}
          Tilmeld netydelser (aggregator)
        </label>
        <p className="bc-hint bc-gs-explain">
          En aggregator kan samle mange hjemmebatterier og sælge dem som reserve til
          Energinet (fx FCR-D), og du får en andel af betalingen. Til gengæld reserveres en
          del af batteriets effekt og opladning, så det sparer lidt mindre på din elregning.
          Indtægten er meget usikker, og priserne har været faldende — vi viser den som et
          separat interval, der ikke indregnes i batteriets besparelse og
          tilbagebetalingstid.
        </p>
      </div>
    </fieldset>
  );
}
