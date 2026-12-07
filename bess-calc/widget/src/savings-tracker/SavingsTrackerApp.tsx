// Opt-in post-installation view: "Faktisk besparelse mod beregnet".
// Rendered instead of the calculator when the embed div has
// data-view="savings-tracker"; the API endpoint additionally requires the
// tenant flag `savings_tracker: true`.

import { useEffect, useMemo, useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { ApiClient } from "../api";
import { dkk } from "../format";
import { mapPostcode } from "../postcode";
import type { SimulationRequest, TenantCatalog } from "../types";
import type { SavingsTrackerResult, TrackerCause, TrackerStrategy } from "./types";
import "./savings-tracker.css";

interface Props {
  tenantId: string;
  apiBase: string;
}

const PROFILES = [
  { value: "base", label: "Almindelig husstand" },
  { value: "base_ev", label: "Med elbil" },
  { value: "base_hp", label: "Med varmepumpe" },
  { value: "base_ev_hp", label: "Med elbil og varmepumpe" },
];

const TEMPLATE_CSV =
  "timestamp,import_kwh,export_kwh,soc_pct,spot_dkk_kwh\n" +
  "2026-05-01T00:00:00+02:00,0.42,0.00,35.0,0.61\n" +
  "2026-05-01T01:00:00+02:00,0.38,0.00,31.5,0.58\n";

const PREDICTED_COLOR = "#9aa6a1";

async function postTracker(
  apiBase: string,
  tenantId: string,
  body: { request: SimulationRequest; csv: string; strategy: TrackerStrategy },
): Promise<SavingsTrackerResult> {
  const resp = await fetch(
    `${apiBase}/api/v1/tenants/${encodeURIComponent(tenantId)}/savings-tracker`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    },
  );
  if (resp.status === 404) {
    throw new Error("Besparelsesopfølgning er ikke aktiveret hos din installatør.");
  }
  if (!resp.ok) {
    let detail = `Sammenligningen fejlede (${resp.status})`;
    try {
      const data = await resp.json();
      if (typeof data.detail === "string") detail = data.detail;
    } catch {
      /* keep generic message */
    }
    throw new Error(detail);
  }
  return resp.json();
}

const pct = (v: number | null): string =>
  v == null ? "–" : `${v > 0 ? "+" : ""}${v.toLocaleString("da-DK", { maximumFractionDigits: 0 })} %`;

// period_* are local (Danish) ISO timestamps: format their date part as-is,
// independent of the viewer's time zone.
const dateDa = (iso: string): string =>
  new Date(`${iso.slice(0, 10)}T12:00:00Z`).toLocaleDateString("da-DK", {
    day: "numeric",
    month: "short",
    year: "numeric",
    timeZone: "UTC",
  });

export function SavingsTrackerApp({ tenantId, apiBase }: Props) {
  const client = useMemo(() => new ApiClient(apiBase, tenantId), [apiBase, tenantId]);
  const [catalog, setCatalog] = useState<TenantCatalog | null>(null);
  const [catalogError, setCatalogError] = useState<string | null>(null);

  const [postcodeText, setPostcodeText] = useState("");
  const [annualKwh, setAnnualKwh] = useState("5500");
  const [profile, setProfile] = useState("base");
  const [hasPv, setHasPv] = useState(true);
  const [pvKwp, setPvKwp] = useState("6");
  const [pvOrientation, setPvOrientation] = useState<"S" | "SE_SW" | "E_W">("S");
  const [batteryName, setBatteryName] = useState("");
  const [strategy, setStrategy] = useState<TrackerStrategy>("price_optimized");
  const [csvText, setCsvText] = useState<string | null>(null);
  const [fileName, setFileName] = useState("");

  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<SavingsTrackerResult | null>(null);

  useEffect(() => {
    client
      .catalog()
      .then((c) => {
        setCatalog(c);
        if (c.products.length) setBatteryName(c.products[0].name);
      })
      .catch((err: Error) => setCatalogError(err.message));
  }, [client]);

  const site = mapPostcode(parseInt(postcodeText, 10));
  const kwh = parseFloat(annualKwh);
  const kwp = parseFloat(pvKwp);
  const battery = catalog?.products.find((p) => p.name === batteryName) ?? null;
  const valid =
    site !== null &&
    kwh > 0 &&
    kwh < 100000 &&
    (!hasPv || (kwp > 0 && kwp <= 50)) &&
    battery !== null &&
    csvText !== null;

  function onFile(e: React.ChangeEvent<HTMLInputElement>): void {
    const file = e.target.files?.[0];
    if (!file) return;
    setFileName(file.name);
    const reader = new FileReader();
    reader.onload = () => setCsvText(String(reader.result ?? ""));
    reader.onerror = () => setError("Filen kunne ikke læses.");
    reader.readAsText(file);
  }

  async function submit(e: React.FormEvent): Promise<void> {
    e.preventDefault();
    if (!valid || !site || !battery || csvText == null) return;
    setLoading(true);
    setError(null);
    try {
      const request: SimulationRequest = {
        battery,
        pv: hasPv ? { kwp, orientation: pvOrientation, tilt_deg: 35 } : null,
        consumption: { annual_kwh: kwh, profile },
        site: { price_area: site.price_area, dso: site.dso },
        scenario: { tax_scenario: "low_2026_27" },
      };
      setResult(await postTracker(apiBase, tenantId, { request, csv: csvText, strategy }));
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setLoading(false);
    }
  }

  const brandColor = catalog?.branding.primary_color ?? "#1d7a5f";

  return (
    <div className="bc-root" style={{ ["--bc-primary" as string]: brandColor }}>
      <header className="bc-header">
        {catalog?.branding.logo_url ? (
          <img className="bc-logo" src={catalog.branding.logo_url} alt={catalog.branding.name} />
        ) : null}
        <div>
          <h2 className="bc-title">Besparelse efter installation</h2>
          <p className="bc-subtitle">
            {catalog ? catalog.branding.name : "Indlæser…"} · Faktisk besparelse mod beregnet
          </p>
        </div>
      </header>

      {catalogError ? (
        <p className="bc-error">Kunne ikke kontakte beregningstjenesten: {catalogError}</p>
      ) : null}

      {result ? (
        <TrackerResult result={result} onBack={() => setResult(null)} />
      ) : loading ? (
        <div className="bc-loading" role="status">
          <div className="bc-spinner" aria-hidden="true" />
          <p>Sammenligner måledata med beregningen…</p>
        </div>
      ) : catalog ? (
        <form className="bc-form bc-st-form" onSubmit={submit}>
          <p className="bc-hint bc-st-intro">
            Upload målte timedata fra din elmåler eller dit batteri, og se hvad batteriet faktisk
            har sparet sammenlignet med beregningen — for samme periode og med samme priser.
          </p>

          <fieldset className="bc-fieldset">
            <legend className="bc-legend">Den oprindelige beregning</legend>
            <div className="bc-field">
              <label className="bc-label" htmlFor="bc-st-postcode">
                Postnummer
              </label>
              <input
                id="bc-st-postcode"
                className="bc-input"
                inputMode="numeric"
                maxLength={4}
                placeholder="fx 8000"
                value={postcodeText}
                onChange={(e) => setPostcodeText(e.target.value.replace(/\D/g, ""))}
              />
              {site ? <p className="bc-hint">Netområde: {site.label}</p> : null}
            </div>
            <div className="bc-row">
              <div className="bc-field">
                <label className="bc-label" htmlFor="bc-st-battery">
                  Batteri
                </label>
                <select
                  id="bc-st-battery"
                  className="bc-input"
                  value={batteryName}
                  onChange={(e) => setBatteryName(e.target.value)}
                >
                  {catalog.products.map((p) => (
                    <option key={p.name} value={p.name}>
                      {p.name}
                    </option>
                  ))}
                </select>
              </div>
              <div className="bc-field">
                <label className="bc-label" htmlFor="bc-st-strategy">
                  Batteristyring
                </label>
                <select
                  id="bc-st-strategy"
                  className="bc-input"
                  value={strategy}
                  onChange={(e) => setStrategy(e.target.value as TrackerStrategy)}
                >
                  <option value="price_optimized">Prisoptimeret</option>
                  <option value="self_consumption">Egetforbrug</option>
                </select>
              </div>
            </div>
            <div className="bc-row">
              <div className="bc-field">
                <label className="bc-label" htmlFor="bc-st-kwh">
                  Årsforbrug (kWh)
                </label>
                <input
                  id="bc-st-kwh"
                  className="bc-input"
                  inputMode="numeric"
                  value={annualKwh}
                  onChange={(e) => setAnnualKwh(e.target.value.replace(/[^\d]/g, ""))}
                />
              </div>
              <div className="bc-field">
                <label className="bc-label" htmlFor="bc-st-profile">
                  Forbrugstype
                </label>
                <select
                  id="bc-st-profile"
                  className="bc-input"
                  value={profile}
                  onChange={(e) => setProfile(e.target.value)}
                >
                  {PROFILES.map((p) => (
                    <option key={p.value} value={p.value}>
                      {p.label}
                    </option>
                  ))}
                </select>
              </div>
            </div>
            <label className="bc-check">
              <input type="checkbox" checked={hasPv} onChange={(e) => setHasPv(e.target.checked)} />{" "}
              Jeg har solceller
            </label>
            {hasPv ? (
              <div className="bc-row">
                <div className="bc-field">
                  <label className="bc-label" htmlFor="bc-st-kwp">
                    Solcelleanlæg (kWp)
                  </label>
                  <input
                    id="bc-st-kwp"
                    className="bc-input"
                    inputMode="decimal"
                    value={pvKwp}
                    onChange={(e) => setPvKwp(e.target.value.replace(",", "."))}
                  />
                </div>
                <div className="bc-field">
                  <label className="bc-label" htmlFor="bc-st-orient">
                    Retning
                  </label>
                  <select
                    id="bc-st-orient"
                    className="bc-input"
                    value={pvOrientation}
                    onChange={(e) => setPvOrientation(e.target.value as "S" | "SE_SW" | "E_W")}
                  >
                    <option value="S">Syd</option>
                    <option value="SE_SW">Sydøst/sydvest</option>
                    <option value="E_W">Øst/vest</option>
                  </select>
                </div>
              </div>
            ) : null}
          </fieldset>

          <fieldset className="bc-fieldset">
            <legend className="bc-legend">Målte data</legend>
            <div className="bc-field">
              <label className="bc-label" htmlFor="bc-st-file">
                CSV-fil med timedata
              </label>
              <input
                id="bc-st-file"
                className="bc-input"
                type="file"
                accept=".csv,text/csv,text/plain"
                onChange={onFile}
              />
              <p className="bc-hint">
                {fileName ? `Valgt: ${fileName}. ` : ""}Kolonner: timestamp, import_kwh,
                export_kwh — valgfrit soc_pct (batteriets ladetilstand) og spot_dkk_kwh. Med SoC
                bliver opgørelsen præcis.{" "}
                <a
                  className="bc-callout-link"
                  download="maaledata-skabelon.csv"
                  href={`data:text/csv;charset=utf-8,${encodeURIComponent(TEMPLATE_CSV)}`}
                >
                  Hent skabelon
                </a>
              </p>
            </div>
          </fieldset>

          {error ? <p className="bc-error">{error}</p> : null}
          <button className="bc-button" type="submit" disabled={!valid}>
            Sammenlign med beregningen
          </button>
        </form>
      ) : null}
    </div>
  );
}

function causeClass(c: TrackerCause): string {
  if (c.severity === "high") return "bc-callout bc-callout--critical";
  if (c.severity === "medium") return "bc-callout bc-callout--warning";
  return "bc-callout bc-st-callout--info";
}

function TrackerResult({ result, onBack }: { result: SavingsTrackerResult; onBack: () => void }) {
  const t = result.totals;
  const chartData = result.months.map((m) => ({
    name: m.label_da.replace(/ \d{4}$/, "").slice(0, 3),
    Beregnet: Math.round(m.predicted_savings_dkk),
    Faktisk: Math.round(m.actual_savings_dkk),
  }));
  const deviationClass =
    t.deviation_pct == null || Math.abs(t.deviation_pct) <= 10
      ? ""
      : t.deviation_pct < 0
        ? " bc-st-negative"
        : " bc-st-positive";

  return (
    <div className="bc-result">
      <div className="bc-result-actions">
        <button className="bc-back" onClick={onBack}>
          ← Ny sammenligning
        </button>
      </div>

      <p className="bc-hint">
        {dateDa(result.period_start)} – {dateDa(result.period_end)} ·{" "}
        {result.hours.toLocaleString("da-DK")} timer ·{" "}
        {result.has_soc ? "med batteridata (SoC)" : "uden batteridata (skøn)"}
      </p>

      <div className="bc-headline">
        <div className="bc-stat">
          <span className="bc-stat-label">Beregnet besparelse</span>
          <span className="bc-stat-value bc-st-muted">{dkk(t.predicted_savings_dkk)}</span>
        </div>
        <div className="bc-stat">
          <span className="bc-stat-label">Faktisk besparelse</span>
          <span className="bc-stat-value">{dkk(t.actual_savings_dkk)}</span>
        </div>
        <div className="bc-stat">
          <span className="bc-stat-label">Afvigelse</span>
          <span className={`bc-stat-value${deviationClass}`}>
            {pct(t.deviation_pct)}{" "}
            <span className="bc-st-sub">({dkk(t.deviation_dkk)})</span>
          </span>
        </div>
      </div>

      <h3 className="bc-section-title">Beregnet og faktisk besparelse pr. måned</h3>
      <div className="bc-chart">
        <ResponsiveContainer width="100%" height={240}>
          <BarChart data={chartData} margin={{ top: 8, right: 8, bottom: 4, left: 8 }}>
            <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#e6e5e0" />
            <XAxis dataKey="name" tick={{ fontSize: 12, fill: "#52514e" }} />
            <YAxis
              tickFormatter={(v: number) => v.toLocaleString("da-DK")}
              tick={{ fontSize: 12, fill: "#52514e" }}
              width={56}
              label={{
                value: "kr.",
                angle: -90,
                position: "insideLeft",
                style: { fontSize: 12, fill: "#52514e" },
              }}
            />
            <Tooltip
              formatter={(value: number | string) => dkk(Number(value))}
              cursor={{ fill: "rgba(0,0,0,0.04)" }}
            />
            <Legend wrapperStyle={{ fontSize: 13 }} />
            <Bar
              dataKey="Beregnet"
              isAnimationActive={false}
              fill={PREDICTED_COLOR}
              radius={[4, 4, 0, 0]}
            />
            <Bar
              dataKey="Faktisk"
              isAnimationActive={false}
              fill="var(--bc-primary)"
              radius={[4, 4, 0, 0]}
            />
          </BarChart>
        </ResponsiveContainer>
      </div>

      <div className="bc-table-wrap">
        <table className="bc-table bc-st-table">
          <thead>
            <tr>
              <th>Måned</th>
              <th>Beregnet</th>
              <th>Faktisk</th>
              <th>Afvigelse</th>
              <th>Data</th>
            </tr>
          </thead>
          <tbody>
            {result.months.map((m) => (
              <tr key={m.month}>
                <td>{m.label_da}</td>
                <td>{dkk(m.predicted_savings_dkk)}</td>
                <td>{dkk(m.actual_savings_dkk)}</td>
                <td>{pct(m.deviation_pct)}</td>
                <td>{m.coverage_pct.toLocaleString("da-DK", { maximumFractionDigits: 0 })} %</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <h3 className="bc-section-title">Mulige årsager</h3>
      {result.causes.length === 0 ? (
        <p className="bc-hint">Ingen tydelige årsager fundet.</p>
      ) : (
        result.causes.map((c) => (
          <div key={c.code} className={causeClass(c)}>
            <div>
              <strong>{c.title_da}</strong>
              {c.impact_dkk != null ? (
                <span className="bc-st-impact"> · ca. {dkk(c.impact_dkk)}</span>
              ) : null}
              <div>{c.detail_da}</div>
            </div>
          </div>
        ))
      )}

      <details className="bc-details">
        <summary>Sådan er der regnet</summary>
        <ul>
          {result.notes.map((n) => (
            <li key={n}>{n}</li>
          ))}
          {t.actual_cycles != null ? (
            <li>
              Fulde cyklusser i perioden: {t.actual_cycles.toLocaleString("da-DK")} faktisk mod{" "}
              {t.predicted_cycles.toLocaleString("da-DK")} beregnet.
            </li>
          ) : null}
        </ul>
      </details>

      <p className="bc-disclaimer">{result.disclaimer}</p>
    </div>
  );
}
