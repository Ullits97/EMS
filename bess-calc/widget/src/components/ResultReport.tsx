import type { BatterySpec, Branding, SimulationResult, StrategyEconomics } from "../types";
import type { InputValues } from "./InputStep";
import {
  dkk,
  dkkInterval,
  dkkPerYearInterval,
  formatLanguage,
  num,
  orientationText,
  paybackYearsText,
  profileText,
  taxScenarioText,
  years,
} from "../format";
import { strategyLabel, useT } from "../i18n";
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

const DSO_LABELS: Record<string, string> = { n1: "N1", radius: "Radius", cerius: "Cerius" };

const capitalize = (s: string): string => s.charAt(0).toUpperCase() + s.slice(1);

function year1Range(s: StrategyEconomics, pick: (b: StrategyEconomics["year1"]) => number) {
  const a = pick(s.year1);
  const b = pick(s.year1_upper);
  return dkkInterval(Math.min(a, b), Math.max(a, b));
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
  const t = useT();
  const r = t.report;
  const lang = formatLanguage();
  const b = result.strategies.price_optimized;
  const a = result.strategies.self_consumption;
  const lifetime = battery.lifetime_years;
  const echo = result.input_echo;
  const pkg = result.package_economics;
  const pvEco = result.pv_economics;
  const warning = hasSyntheticWarning(result.assumptions);
  const site = inputValues ? mapPostcode(inputValues.postcode) : null;
  const never = t.paybackNever(lifetime);
  const dateText = createdAt.toLocaleDateString(lang === "da" ? "da-DK" : "en-GB", {
    day: "numeric",
    month: "long",
    year: "numeric",
  });
  const npvText = (low: number, high: number): string =>
    high - low > 500 ? t.puNpvRange(dkk(low), dkk(high)) : dkk(low);

  const packageHeading =
    inputValues && inputValues.batteryName !== "auto" ? r.packageChosen : r.packageRecommended;
  const packageName = echo.pv ? r.packageName(battery.name, num(echo.pv.kwp, 1)) : battery.name;

  const strategyRows: [string, (s: StrategyEconomics) => string][] = [
    [r.billWithout, (s) => dkk(s.year1.baseline_cost_dkk)],
    [r.billWith, (s) => year1Range(s, (x) => x.cost_with_battery_dkk)],
    [r.ofWhichSelf, (s) => year1Range(s, (x) => x.savings_self_consumption_dkk)],
    [r.ofWhichTariff, (s) => year1Range(s, (x) => x.savings_tariff_avoidance_dkk)],
    [r.ofWhichArbitrage, (s) => year1Range(s, (x) => x.savings_arbitrage_dkk)],
    [t.savingsYear1, (s) => year1Range(s, (x) => x.savings_total_dkk)],
    [
      t.avgSavings(lifetime),
      (s) => dkkPerYearInterval(s.annual_savings_dkk_low, s.annual_savings_dkk_high),
    ],
    [t.payback, (s) => paybackYearsText(s.payback_years_low, s.payback_years_high, never)],
    [t.npv, (s) => npvText(s.npv_dkk, s.npv_dkk_high)],
  ];

  return (
    <article className="bcr-page" lang={lang} aria-label={r.ariaLabel}>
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
          {r.prepared}
          <br />
          <strong>{dateText}</strong>
        </div>
      </header>
      <div className="bcr-band" aria-hidden="true" />

      <h1 className="bcr-title">{r.title}</h1>
      <p className="bcr-lead">{r.lead(packageName, result.reference_year)}</p>

      {warning ? (
        <div className="bcr-warning" role="note">
          <strong>{r.note}</strong> {warning}
        </div>
      ) : null}

      <section className="bcr-section bcr-avoid">
        <h2>{r.overview}</h2>
        <div className="bcr-kpis">
          <div className="bcr-kpi">
            <span className="bcr-kpi-label">{packageHeading}</span>
            <span className="bcr-kpi-value">{packageName}</span>
          </div>
          <div className="bcr-kpi">
            <span className="bcr-kpi-label">{r.kpiSavings}</span>
            <span className="bcr-kpi-value">
              {dkkPerYearInterval(b.annual_savings_dkk_low, b.annual_savings_dkk_high)}
            </span>
          </div>
          <div className="bcr-kpi">
            <span className="bcr-kpi-label">{r.kpiPayback}</span>
            <span className="bcr-kpi-value">
              {paybackYearsText(b.payback_years_low, b.payback_years_high, never)}
            </span>
          </div>
          <div className="bcr-kpi">
            <span className="bcr-kpi-label">{r.kpiNpv(lifetime)}</span>
            <span className="bcr-kpi-value">{npvText(b.npv_dkk, b.npv_dkk_high)}</span>
          </div>
        </div>
      </section>

      <section className="bcr-section bcr-avoid">
        <h2>{packageHeading}</h2>
        <table className="bcr-table bcr-kv">
          <tbody>
            <Row
              label={t.battery}
              value={`${battery.name} · ${num(battery.capacity_kwh, 1)} kWh · ${num(battery.power_kw, 1)} kW`}
            />
            <Row label={r.batteryPrice} value={dkk(battery.price_dkk_installed)} />
            <Row label={r.expectedLifetime} value={`${lifetime} ${t.yearsUnit}`} />
            {echo.pv ? (
              <Row
                label={t.pv}
                value={`${num(echo.pv.kwp, 1)} kWp · ${orientationText(echo.pv.orientation)}`}
              />
            ) : null}
            {echo.pv?.price_dkk_installed ? (
              <Row label={r.pvPrice} value={dkk(echo.pv.price_dkk_installed)} />
            ) : null}
            {pkg ? (
              <>
                <Row label={r.packagePrice} value={dkk(pkg.price_dkk_installed)} />
                <Row
                  label={r.packageSavings}
                  value={dkkPerYearInterval(pkg.annual_savings_dkk_low, pkg.annual_savings_dkk_high)}
                />
                <Row
                  label={r.packagePayback}
                  value={paybackYearsText(
                    pkg.payback_years_low,
                    pkg.payback_years_high,
                    t.overYears(lifetime),
                  )}
                />
                <Row label={r.packageNpv} value={npvText(pkg.npv_dkk, pkg.npv_dkk_high)} />
              </>
            ) : null}
          </tbody>
        </table>
      </section>

      <section className="bcr-section bcr-avoid">
        <h2>{t.yourInputs}</h2>
        <table className="bcr-table bcr-kv">
          <tbody>
            {inputValues ? (
              <Row
                label={t.postcode}
                value={`${inputValues.postcode}${site ? ` · ${site.label}` : ""}`}
              />
            ) : null}
            <Row
              label={r.areaAndDso}
              value={`${echo.site.price_area} · ${DSO_LABELS[echo.site.dso] ?? echo.site.dso}`}
            />
            <Row label={r.household} value={capitalize(profileText(echo.consumption.profile))} />
            <Row label={r.annualConsumption} value={`${num(echo.consumption.annual_kwh)} kWh`} />
            <Row
              label={t.pv}
              value={
                echo.pv ? (inputValues?.pvName === "auto" ? r.pvYesRecommended : r.yes) : r.no
              }
            />
            <Row
              label={r.batteryChoice}
              value={inputValues?.batteryName === "auto" ? r.batteryRecommended : r.batteryChosen}
            />
            <Row label={t.taxScenario} value={taxScenarioText(echo.scenario.tax_scenario)} />
          </tbody>
        </table>
      </section>

      <section className="bcr-section bcr-avoid">
        <h2>{t.secStrategies}</h2>
        <table className="bcr-table bcr-compare">
          <thead>
            <tr>
              <th scope="col"></th>
              <th scope="col">{strategyLabel(t, a)}</th>
              <th scope="col">{t.recommendedSuffix(strategyLabel(t, b))}</th>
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
        <p className="bcr-note">{r.intervalNote}</p>
      </section>

      {pvEco ? (
        <section className="bcr-section bcr-avoid">
          <h2>{r.pvAlone}</h2>
          <table className="bcr-table bcr-kv">
            <tbody>
              <Row label={t.savingsYear1} value={dkk(pvEco.savings_dkk_year1)} />
              <Row
                label={t.avgSavings(lifetime)}
                value={`${dkk(pvEco.savings_dkk_avg)}${t.perYear}`}
              />
              <Row
                label={t.payback}
                value={
                  pvEco.payback_years != null
                    ? `${years(pvEco.payback_years)} ${t.yearsUnit}`
                    : t.paybackOrNever(lifetime)
                }
              />
              <Row label={t.npv} value={dkk(pvEco.npv_dkk)} />
            </tbody>
          </table>
        </section>
      ) : null}

      <section className="bcr-section">
        <h2>{t.assumptions}</h2>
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
        {r.footer(branding.name, dateText, result.reference_year, result.engine_version)}
      </footer>
    </article>
  );
}
