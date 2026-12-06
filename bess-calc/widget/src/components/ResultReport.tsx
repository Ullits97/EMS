import type { BatterySpec, Branding, SimulationResult, StrategyEconomics } from "../types";
import type { InputValues } from "./InputStep";
import { dkk, dkkInterval, paybackYearsText, years } from "../format";
import { assumptionSeverity, hasSyntheticWarning } from "../assumptions";
import { mapPostcode } from "../postcode";

// Print-optimised, installer-branded report rendered from an existing result.
// Pure presentation: no extra API calls. Styles live in report.css (bcr-*).

interface Props {
  result: SimulationResult;
  battery: BatterySpec;
  branding: Branding;
  inputValues: InputValues | null;
  createdAt: Date;
}

const PROFILE_LABELS: Record<string, string> = {
  base: "Standardhusstand",
  base_ev: "Husstand med elbil",
  base_hp: "Husstand med varmepumpe",
  base_ev_hp: "Husstand med elbil og varmepumpe",
};

const ORIENTATION_LABELS: Record<string, string> = {
  S: "Syd",
  SE_SW: "Sydøst/Sydvest",
  E_W: "Øst/Vest",
};

const DSO_LABELS: Record<string, string> = { n1: "N1", radius: "Radius", cerius: "Cerius" };

const TAX_LABELS: Record<string, string> = {
  low_2026_27: "Nedsat elafgift 2026–27, derefter normal sats",
  normalized_post_2027: "Normal elafgift i alle år",
};

function perYear(low: number, high: number): string {
  return `${dkkInterval(low, high)}/år`;
}

function year1Range(s: StrategyEconomics, pick: (b: StrategyEconomics["year1"]) => number) {
  const a = pick(s.year1);
  const b = pick(s.year1_upper);
  return dkkInterval(Math.min(a, b), Math.max(a, b));
}

function npvText(low: number, high: number): string {
  return high - low > 500 ? `${dkk(low)} til ${dkk(high)}` : dkk(low);
}

function Row({ label, value }: { label: string; value: string }) {
  return (
    <tr>
      <th scope="row">{label}</th>
      <td>{value}</td>
    </tr>
  );
}

export function ResultReport({ result, battery, branding, inputValues, createdAt }: Props) {
  const b = result.strategies.price_optimized;
  const a = result.strategies.self_consumption;
  const lifetime = battery.lifetime_years;
  const echo = result.input_echo;
  const pkg = result.package_economics;
  const pvEco = result.pv_economics;
  const warning = hasSyntheticWarning(result.assumptions);
  const site = inputValues ? mapPostcode(inputValues.postcode) : null;
  const never = `over ${lifetime} år (batteriets levetid)`;
  const dateText = createdAt.toLocaleDateString("da-DK", {
    day: "numeric",
    month: "long",
    year: "numeric",
  });

  const packageHeading =
    inputValues && inputValues.batteryName !== "auto" ? "Valgt pakke" : "Anbefalet pakke";
  const packageName = echo.pv
    ? `${battery.name} + ${echo.pv.kwp.toLocaleString("da-DK")} kWp solceller`
    : battery.name;

  const strategyRows: [string, (s: StrategyEconomics) => string][] = [
    ["Elregning uden batteri (år 1)", (s) => dkk(s.year1.baseline_cost_dkk)],
    ["Elregning med batteri (år 1)", (s) => year1Range(s, (x) => x.cost_with_battery_dkk)],
    ["Heraf egetforbrug", (s) => year1Range(s, (x) => x.savings_self_consumption_dkk)],
    ["Heraf tarifbesparelse", (s) => year1Range(s, (x) => x.savings_tariff_avoidance_dkk)],
    ["Heraf arbitrage", (s) => year1Range(s, (x) => x.savings_arbitrage_dkk)],
    ["Besparelse år 1", (s) => year1Range(s, (x) => x.savings_total_dkk)],
    [
      `Gns. årlig besparelse (${lifetime} år)`,
      (s) => perYear(s.annual_savings_dkk_low, s.annual_savings_dkk_high),
    ],
    [
      "Tilbagebetalingstid",
      (s) => paybackYearsText(s.payback_years_low, s.payback_years_high, never),
    ],
    ["Nutidsværdi (NPV)", (s) => npvText(s.npv_dkk, s.npv_dkk_high)],
  ];

  return (
    <article className="bcr-page" lang="da" aria-label="Rapport">
      <header className="bcr-head">
        <div className="bcr-brand">
          {branding.logo_url ? (
            <img
              className="bcr-logo"
              src={branding.logo_url}
              alt=""
              onError={(e) => {
                e.currentTarget.style.display = "none";
              }}
            />
          ) : null}
          <div>
            <div className="bcr-installer">{branding.name}</div>
            {branding.contact_phone || branding.contact_email ? (
              <div className="bcr-contact">
                {[branding.contact_phone, branding.contact_email].filter(Boolean).join(" · ")}
              </div>
            ) : null}
          </div>
        </div>
        <div className="bcr-date">
          Udarbejdet
          <br />
          <strong>{dateText}</strong>
        </div>
      </header>
      <div className="bcr-band" aria-hidden="true" />

      <h1 className="bcr-title">Beregning af hjemmebatteri</h1>
      <p className="bcr-lead">
        Vejledende beregning af besparelse og tilbagebetalingstid for {packageName}, simuleret
        kvarter for kvarter over et helt år med historiske elpriser (referenceår{" "}
        {result.reference_year}).
      </p>

      {warning ? (
        <div className="bcr-warning" role="note">
          <strong>Bemærk:</strong> {warning}
        </div>
      ) : null}

      <section className="bcr-section bcr-avoid">
        <h2>Resultat i overblik</h2>
        <div className="bcr-kpis">
          <div className="bcr-kpi">
            <span className="bcr-kpi-label">{packageHeading}</span>
            <span className="bcr-kpi-value">{packageName}</span>
          </div>
          <div className="bcr-kpi">
            <span className="bcr-kpi-label">Besparelse, prisoptimeret styring (gns.)</span>
            <span className="bcr-kpi-value">
              {perYear(b.annual_savings_dkk_low, b.annual_savings_dkk_high)}
            </span>
          </div>
          <div className="bcr-kpi">
            <span className="bcr-kpi-label">Tilbagebetalingstid (batteri)</span>
            <span className="bcr-kpi-value">
              {paybackYearsText(b.payback_years_low, b.payback_years_high, never)}
            </span>
          </div>
          <div className="bcr-kpi">
            <span className="bcr-kpi-label">Nutidsværdi efter {lifetime} år</span>
            <span className="bcr-kpi-value">{npvText(b.npv_dkk, b.npv_dkk_high)}</span>
          </div>
        </div>
      </section>

      <section className="bcr-section bcr-avoid">
        <h2>{packageHeading}</h2>
        <table className="bcr-table bcr-kv">
          <tbody>
            <Row
              label="Batteri"
              value={`${battery.name} · ${battery.capacity_kwh.toLocaleString("da-DK")} kWh · ${battery.power_kw.toLocaleString("da-DK")} kW`}
            />
            <Row label="Batteri, installeret pris" value={dkk(battery.price_dkk_installed)} />
            <Row label="Forventet levetid" value={`${lifetime} år`} />
            {echo.pv ? (
              <Row
                label="Solceller"
                value={`${echo.pv.kwp.toLocaleString("da-DK")} kWp · ${ORIENTATION_LABELS[echo.pv.orientation] ?? echo.pv.orientation}`}
              />
            ) : null}
            {echo.pv?.price_dkk_installed ? (
              <Row label="Solceller, installeret pris" value={dkk(echo.pv.price_dkk_installed)} />
            ) : null}
            {pkg ? (
              <>
                <Row label="Samlet pris (pakke)" value={dkk(pkg.price_dkk_installed)} />
                <Row
                  label="Samlet besparelse (gns.)"
                  value={perYear(pkg.annual_savings_dkk_low, pkg.annual_savings_dkk_high)}
                />
                <Row
                  label="Samlet tilbagebetalingstid"
                  value={paybackYearsText(
                    pkg.payback_years_low,
                    pkg.payback_years_high,
                    `over ${lifetime} år`,
                  )}
                />
                <Row label="Samlet nutidsværdi" value={npvText(pkg.npv_dkk, pkg.npv_dkk_high)} />
              </>
            ) : null}
          </tbody>
        </table>
      </section>

      <section className="bcr-section bcr-avoid">
        <h2>Dine indtastninger</h2>
        <table className="bcr-table bcr-kv">
          <tbody>
            {inputValues ? (
              <Row
                label="Postnummer"
                value={`${inputValues.postcode}${site ? ` · ${site.label}` : ""}`}
              />
            ) : null}
            <Row
              label="Elområde og netselskab"
              value={`${echo.site.price_area} · ${DSO_LABELS[echo.site.dso] ?? echo.site.dso}`}
            />
            <Row
              label="Husstand"
              value={PROFILE_LABELS[echo.consumption.profile] ?? echo.consumption.profile}
            />
            <Row
              label="Årsforbrug"
              value={`${echo.consumption.annual_kwh.toLocaleString("da-DK")} kWh`}
            />
            <Row
              label="Solceller"
              value={
                echo.pv
                  ? inputValues?.pvName === "auto"
                    ? "Ja · størrelse anbefalet af beregneren"
                    : "Ja"
                  : "Nej"
              }
            />
            <Row
              label="Batterivalg"
              value={
                inputValues?.batteryName === "auto"
                  ? "Størrelse anbefalet af beregneren (bedste økonomi)"
                  : "Valgt af dig"
              }
            />
            <Row
              label="Afgiftsscenarie"
              value={TAX_LABELS[echo.scenario.tax_scenario] ?? echo.scenario.tax_scenario}
            />
          </tbody>
        </table>
      </section>

      <section className="bcr-section bcr-avoid">
        <h2>Standard vs. prisoptimeret styring</h2>
        <table className="bcr-table bcr-compare">
          <thead>
            <tr>
              <th scope="col"></th>
              <th scope="col">{a.label_da}</th>
              <th scope="col">{b.label_da} (anbefalet)</th>
            </tr>
          </thead>
          <tbody>
            {strategyRows.map(([label, fn]) => (
              <tr key={label}>
                <th scope="row">{label}</th>
                <td>{fn(a)}</td>
                <td>{fn(b)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="bcr-note">
          Intervallerne spænder fra en forsigtig vurdering af den prisoptimerede styring til den
          teoretiske øvre grænse med perfekt prisviden.
        </p>
      </section>

      {pvEco ? (
        <section className="bcr-section bcr-avoid">
          <h2>Solceller alene</h2>
          <table className="bcr-table bcr-kv">
            <tbody>
              <Row label="Besparelse år 1" value={dkk(pvEco.savings_dkk_year1)} />
              <Row
                label={`Gns. årlig besparelse (${lifetime} år)`}
                value={`${dkk(pvEco.savings_dkk_avg)}/år`}
              />
              <Row
                label="Tilbagebetalingstid"
                value={
                  pvEco.payback_years != null
                    ? `${years(pvEco.payback_years)} år`
                    : `over ${lifetime} år (eller aldrig)`
                }
              />
              <Row label="Nutidsværdi (NPV)" value={dkk(pvEco.npv_dkk)} />
            </tbody>
          </table>
        </section>
      ) : null}

      <section className="bcr-section">
        <h2>Forudsætninger</h2>
        <ul className="bcr-assumptions">
          {result.assumptions.map((text) => (
            <li key={text} className={`bcr-assumption--${assumptionSeverity(text)}`}>
              {text}
            </li>
          ))}
        </ul>
      </section>

      <p className="bcr-disclaimer">{result.disclaimer}</p>

      <footer className="bcr-foot">
        {branding.name} · udarbejdet {dateText} · referenceår {result.reference_year} · motor v
        {result.engine_version}
      </footer>
    </article>
  );
}
