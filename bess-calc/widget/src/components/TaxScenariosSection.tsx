import { useEffect, useState } from "react";
import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { SimulationRequest } from "../types";
import { dkk, dkkInterval, paybackYearsText } from "../format";
import { fetchTaxScenarios, type TaxScenariosResult } from "../taxScenarios";
import "../taxScenarios.css";

interface Props {
  apiBase: string;
  tenantId: string;
  request: SimulationRequest;
}

// Same validated categorical slots as the savings chart in ResultStep.
const SCENARIO_COLORS = ["#2a78d6", "#1baf7a", "#eda100"];

// Tenants that answered 204 (feature off): don't ask again this page view.
const disabledTenants = new Set<string>();

const ore = (dkkPerKwh: number): string =>
  `${(dkkPerKwh * 100).toLocaleString("da-DK", { maximumFractionDigits: 1 })} øre`;

export function TaxScenariosSection({ apiBase, tenantId, request }: Props) {
  const key = `${apiBase}|${tenantId}`;
  const [data, setData] = useState<TaxScenariosResult | null>(null);
  const [state, setState] = useState<"loading" | "ready" | "off" | "error">(
    disabledTenants.has(key) ? "off" : "loading",
  );

  useEffect(() => {
    if (disabledTenants.has(key)) return;
    let cancelled = false;
    setState("loading");
    fetchTaxScenarios(apiBase, tenantId, request)
      .then((res) => {
        if (cancelled) return;
        if (res == null) {
          disabledTenants.add(key);
          setState("off");
        } else {
          setData(res);
          setState("ready");
        }
      })
      .catch(() => !cancelled && setState("error"));
    return () => {
      cancelled = true;
    };
  }, [apiBase, tenantId, request, key]);

  if (state === "off") return null;
  if (state === "loading") {
    return (
      <p className="bc-hint" role="status">
        Beregner afgiftsscenarier…
      </p>
    );
  }
  if (state === "error" || !data) {
    return <p className="bc-hint">Afgiftsscenarierne kunne ikke beregnes lige nu.</p>;
  }

  const lifetime = data.lifetime_years;
  const chartData = data.scenarios[0].years.map((y, i) => {
    const row: Record<string, number> = { year: y.year };
    for (const s of data.scenarios) row[s.id] = Math.round(s.years[i].savings_dkk);
    return row;
  });
  const after = (s: (typeof data.scenarios)[number]) =>
    s.years.find((y) => y.year >= 2028) ?? s.years[s.years.length - 1];
  const sourceById = new Map(data.sources.map((s) => [s.id, s]));
  const avg = (id: string) =>
    data.scenarios.find((s) => s.id === id)?.strategies.price_optimized.annual_savings_dkk_low;
  const lowTax = avg("lav_afgift_fortsaetter");
  const legislated = avg("vedtaget");
  // With PV, each self-consumed kWh avoids the full per-kWh charge, so higher
  // charges raise the value. Without PV the battery charges from the grid and
  // its round-trip losses are bought at full charge, so the sign can flip.
  const explanation =
    lowTax != null && legislated != null && lowTax > legislated
      ? "Her giver lav afgift den største besparelse: batteriet lader primært fra nettet, og tabet ved op- og afladning betales med fuld afgift. Værdien kommer fra prisforskelle over døgnet, ikke fra afgiften."
      : "Jo højere afgift og tarif pr. kWh, jo mere er hver kWh fra batteriet værd — derfor betaler batteriet sig bedst, når elafgiften er høj.";

  return (
    <section className="bc-tax-scenarios" aria-labelledby="bc-tax-scenarios-title">
      <h3 className="bc-section-title" id="bc-tax-scenarios-title">
        Hvad hvis elafgiften ændrer sig?
      </h3>
      <p className="bc-hint">
        Elafgiften er sat ned til 0,8 øre/kWh i 2026 og 2027. Batteriets værdi afhænger af, hvad
        hver kWh fra nettet koster — her er prisoptimeret styring regnet igennem med tre politiske
        scenarier for elafgift og Energinets tariffer.
      </p>

      <div className="bc-table-wrap">
        <table className="bc-table bc-tax-table">
          <thead>
            <tr>
              <th>Scenarie</th>
              <th>Elafgift 2028+</th>
              <th>Besparelse/år</th>
              <th>Tilbagebetaling</th>
              <th>NPV</th>
            </tr>
          </thead>
          <tbody>
            {data.scenarios.map((s, i) => {
              const b = s.strategies.price_optimized;
              const y = after(s);
              return (
                <tr key={s.id}>
                  <td>
                    <span
                      className="bc-tax-swatch"
                      style={{ background: SCENARIO_COLORS[i % SCENARIO_COLORS.length] }}
                      aria-hidden="true"
                    />
                    {s.label_da}
                    <span className={s.hypothetical ? "bc-tax-tag" : "bc-tax-tag bc-tax-tag--law"}>
                      {s.hypothetical ? "Hypotese" : "Lov"}
                    </span>
                  </td>
                  <td>
                    {ore(y.elafgift_dkk_kwh)}
                    {y.elafgift_verified ? "" : " *"}
                  </td>
                  <td>{dkkInterval(b.annual_savings_dkk_low, b.annual_savings_dkk_high)}</td>
                  <td>
                    {paybackYearsText(
                      b.payback_years_low,
                      b.payback_years_high,
                      `over ${lifetime} år`,
                    )}
                  </td>
                  <td>{dkk(b.npv_dkk)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <p className="bc-chart-caption">
        Gennemsnit over {lifetime} år med prisoptimeret styring, {data.price_level}-priser. * Satsen
        er et skøn eller en politisk antagelse, ikke en offentliggjort sats.
      </p>
      <p className="bc-hint">{explanation}</p>

      <div className="bc-chart" aria-label="Årlig besparelse pr. scenarie">
        <ResponsiveContainer width="100%" height={200}>
          <LineChart data={chartData} margin={{ top: 8, right: 12, bottom: 0, left: 0 }}>
            <CartesianGrid stroke="#e6e5e0" vertical={false} />
            <XAxis dataKey="year" tick={{ fontSize: 11 }} />
            <YAxis
              tick={{ fontSize: 11 }}
              width={56}
              tickFormatter={(v: number) => v.toLocaleString("da-DK")}
            />
            <Tooltip formatter={(v: number) => dkk(v)} labelFormatter={(l) => `År ${l}`} />
            <Legend wrapperStyle={{ fontSize: 12 }} />
            {data.scenarios.map((s, i) => (
              <Line
                key={s.id}
                type="stepAfter"
                dataKey={s.id}
                name={s.label_da}
                stroke={SCENARIO_COLORS[i % SCENARIO_COLORS.length]}
                strokeWidth={2}
                dot={false}
                isAnimationActive={false}
              />
            ))}
          </LineChart>
        </ResponsiveContainer>
      </div>
      <p className="bc-chart-caption">
        Årlig besparelse (kr.) pr. scenarie. Faldet over tid skyldes batteriets aldring.
      </p>

      <details className="bc-details">
        <summary>Satser og kilder</summary>
        <p className="bc-hint">{data.note_da}</p>
        {data.scenarios.map((s) => (
          <div key={s.id} className="bc-tax-detail">
            <strong>{s.label_da}</strong>
            <p>{s.description_da}</p>
            <ul>
              {s.years
                .filter((y, i) => {
                  const prev = s.years[i - 1];
                  return (
                    !prev ||
                    prev.elafgift_dkk_kwh !== y.elafgift_dkk_kwh ||
                    prev.energinet_dkk_kwh !== y.energinet_dkk_kwh ||
                    prev.dso_tariff_factor !== y.dso_tariff_factor
                  );
                })
                .map((y) => (
                  <li key={y.year}>
                    Fra {y.year}: elafgift {ore(y.elafgift_dkk_kwh)}/kWh
                    {y.elafgift_verified ? " (verificeret)" : " (ikke verificeret)"}, Energinet{" "}
                    {ore(y.energinet_dkk_kwh)}/kWh
                    {y.energinet_verified ? " (verificeret)" : " (ikke verificeret)"}
                  </li>
                ))}
            </ul>
            <p className="bc-hint">
              Kilder:{" "}
              {s.source_ids
                .map((id) => sourceById.get(id))
                .filter((src) => src != null)
                .map((src, j) => (
                  <span key={src!.id}>
                    {j > 0 ? "; " : ""}
                    <a href={src!.url} target="_blank" rel="noopener noreferrer">
                      {src!.title}
                    </a>
                  </span>
                ))}
            </p>
          </div>
        ))}
        <p className="bc-hint">
          Alle satser ekskl. moms. Satser opdateret{" "}
          {data.version_date}.
        </p>
      </details>
    </section>
  );
}
