import { type RefObject, useEffect, useRef, useState } from "react";
import type { BatterySpec, DegradationSummary, StrategyEconomics } from "../types";
import "../insights.css";

interface Props {
  strategies: StrategyEconomics[]; // in display order; entries without degradation are skipped
  battery: BatterySpec;
}

interface Series {
  key: string;
  label: string;
  deg: DegradationSummary;
  points: number[]; // SoH % at start of year 1..N plus end of life
}

const num = (v: number, digits = 0): string =>
  v.toLocaleString("da-DK", { minimumFractionDigits: digits, maximumFractionDigits: digits });

// Engine floor for state of health (besscalc.degradation.SOH_FLOOR).
const SOH_FLOOR_PCT = 50;

// Chart geometry in CSS px: the viewBox follows the rendered width (see
// useChartWidth), so axis text stays at its real size on phones too.
const H = 190;
const M = { top: 12, right: 54, bottom: 30, left: 40 };

function useChartWidth(): [RefObject<HTMLDivElement>, number] {
  const ref = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(340);
  useEffect(() => {
    const el = ref.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(([entry]) => {
      const w = entry.contentRect.width;
      if (w > 0) setWidth(Math.round(Math.min(Math.max(w, 260), 460)));
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  return [ref, width];
}

function SohChart({
  series,
  threshold,
  width: W,
}: {
  series: Series[];
  threshold: number;
  width: number;
}) {
  const n = series[0].points.length - 1; // years
  const lowest = Math.min(...series.flatMap((s) => s.points), threshold);
  const yMin = Math.max(Math.floor((lowest - 5) / 10) * 10, 0);
  const x = (i: number) => M.left + (i / n) * (W - M.left - M.right);
  const y = (v: number) => M.top + ((100 - v) / (100 - yMin)) * (H - M.top - M.bottom);
  const yTicks: number[] = [];
  for (let v = 100; v >= yMin; v -= 10) yTicks.push(v);
  const xTicks = [0, ...Array.from({ length: n }, (_, i) => i + 1).filter((i) => i % 5 === 0)];
  if (xTicks[xTicks.length - 1] !== n) xTicks.push(n);

  // Keep the two end labels from overlapping.
  const ends = series.map((s) => y(s.points[n]));
  if (ends.length === 2 && Math.abs(ends[0] - ends[1]) < 12) {
    const mid = (ends[0] + ends[1]) / 2;
    const up = ends[0] <= ends[1] ? 0 : 1;
    ends[up] = mid - 6;
    ends[1 - up] = mid + 6;
  }

  const summary = series
    .map(
      (s) =>
        `${s.label}: fra 100 % til ${num(s.deg.soh_end_of_life_pct, 1)} % efter ${n} år` +
        (s.deg.end_of_life_year != null
          ? `, når ${num(threshold)} % i år ${s.deg.end_of_life_year}`
          : ""),
    )
    .join(". ");

  return (
    <svg
      className="bc-soh-chart"
      viewBox={`0 0 ${W} ${H}`}
      role="img"
      aria-label={`Batteriets kapacitet over tid. ${summary}.`}
    >
      {yTicks.map((v) => (
        <g key={v}>
          <line
            x1={M.left}
            x2={W - M.right}
            y1={y(v)}
            y2={y(v)}
            className={v === threshold ? "bc-soh-threshold" : "bc-soh-grid"}
          />
          <text x={M.left - 6} y={y(v) + 4} textAnchor="end" className="bc-soh-axis">
            {v} %
          </text>
        </g>
      ))}
      {yTicks.includes(threshold) ? null : (
        <line
          x1={M.left}
          x2={W - M.right}
          y1={y(threshold)}
          y2={y(threshold)}
          className="bc-soh-threshold"
        />
      )}
      {xTicks.map((i) => (
        <text key={i} x={x(i)} y={H - M.bottom + 16} textAnchor="middle" className="bc-soh-axis">
          {i}
        </text>
      ))}
      <text x={(M.left + W - M.right) / 2} y={H - 2} textAnchor="middle" className="bc-soh-axis">
        år
      </text>
      {series.map((s, si) => (
        <g key={s.key} className={`bc-soh-series bc-soh-series--${s.key}`}>
          <polyline fill="none" points={s.points.map((v, i) => `${x(i)},${y(v)}`).join(" ")} />
          <text x={W - M.right + 6} y={ends[si] + 4} className="bc-soh-endlabel">
            {num(s.points[n], 0)} %
          </text>
          {s.points.map((v, i) => (
            <circle key={i} cx={x(i)} cy={y(v)} r={6} className="bc-soh-hit">
              <title>{`${s.label}, ${i === 0 ? "start" : `efter år ${i}`}: ${num(v, 1)} %`}</title>
            </circle>
          ))}
        </g>
      ))}
    </svg>
  );
}

function StrategyFacts({ s, battery }: { s: Series; battery: BatterySpec }) {
  const d = s.deg;
  const totalLoss = d.capacity_loss_calendar_pct + d.capacity_loss_cycle_pct;
  const calShare = totalLoss > 0 ? (d.capacity_loss_calendar_pct / totalLoss) * 100 : 50;
  const lifetime = d.soh_by_year_pct.length;
  return (
    <div className={`bc-life-card bc-life-card--${s.key}`}>
      <h4 className="bc-life-card-title">
        <span className="bc-swatch bc-soh-swatch" aria-hidden="true" /> {s.label}
      </h4>
      <dl className="bc-life-facts">
        <dt>Opladninger pr. år</dt>
        <dd>
          ca. {num(d.equivalent_full_cycles_year1)} fulde cyklusser i år 1,{" "}
          {num(d.equivalent_full_cycles_avg)} i snit
        </dd>
        <dt>Restkapacitet efter {lifetime} år</dt>
        <dd>
          {num(d.soh_end_of_life_pct, 1)} % (ca.{" "}
          {num((battery.capacity_kwh * d.soh_end_of_life_pct) / 100, 1)} af{" "}
          {num(battery.capacity_kwh, 1)} kWh)
        </dd>
        <dt>Når {num(d.end_of_life_threshold_pct)} % kapacitet</dt>
        <dd>
          {d.end_of_life_year != null
            ? `i år ${d.end_of_life_year}`
            : `ikke inden for ${lifetime} år`}
        </dd>
        <dt>Brugt af cyklusgarantien</dt>
        <dd>
          {num(d.equivalent_full_cycles_total)} af {num(battery.cycle_life)} cyklusser (
          {num(d.cycle_life_used_pct)} %)
          {d.cycle_life_used_pct > 100 ? " — mere end producenten angiver" : ""}
        </dd>
      </dl>
      <p className="bc-life-split-label">
        Kapacitetstab i alt {num(totalLoss, 1)} %-point: {num(d.capacity_loss_calendar_pct, 1)} fra
        alder og {num(d.capacity_loss_cycle_pct, 1)} fra brug
      </p>
      <div className="bc-life-split" aria-hidden="true">
        {calShare > 0 ? (
          <span className="bc-life-split-cal" style={{ width: `${calShare}%` }}>
            {calShare >= 15 ? "alder" : ""}
          </span>
        ) : null}
        {calShare < 100 ? (
          <span className="bc-life-split-cyc" style={{ width: `${100 - calShare}%` }}>
            {calShare <= 85 ? "brug" : ""}
          </span>
        ) : null}
      </div>
      {d.soh_end_of_life_pct <= SOH_FLOOR_PCT + 0.05 ? (
        <p className="bc-life-note">
          Beregningen holder kapaciteten på mindst {SOH_FLOOR_PCT} %; i praksis ville batteriet nok
          blive udskiftet før.
        </p>
      ) : null}
    </div>
  );
}

/** Collapsible "Batteriets levetid": SoH per strategy over the years plus key facts. */
export function BatteryLifeSection({ strategies, battery }: Props) {
  const series: Series[] = strategies
    .filter((s) => s.degradation)
    .map((s) => ({
      key: s.strategy,
      label: s.label_da,
      deg: s.degradation as DegradationSummary,
      points: [...s.degradation!.soh_by_year_pct, s.degradation!.soh_end_of_life_pct],
    }));
  const [chartRef, chartWidth] = useChartWidth();
  if (series.length === 0) return null;
  const threshold = series[0].deg.end_of_life_threshold_pct;
  const calRate = num(battery.calendar_degradation_pct_yr, 1);

  return (
    <details className="bc-details bc-insight" id="bc-levetid">
      <summary>Batteriets levetid</summary>
      <div className="bc-insight-body">
        <p className="bc-insight-lead">
          Et batteri mister kapacitet på to måder: med alderen ({calRate} % om året) og hver gang
          det lades op og ud. Prisoptimeret styring bruger batteriet mere og slider det derfor
          hurtigere. {num(threshold)} % kapacitet er typisk grænsen i producentens garanti;
          beregningen regner videre med den lavere kapacitet.
        </p>
        <div className="bc-key" aria-hidden="true">
          {series.map((s) => (
            <span key={s.key} className={`bc-key-item bc-soh-series--${s.key}`}>
              <span className="bc-swatch bc-soh-swatch" /> {s.label}
            </span>
          ))}
          <span className="bc-key-item">
            <span className="bc-swatch bc-swatch--threshold" /> {num(threshold)} %-grænse
          </span>
        </div>
        <div ref={chartRef}>
          <SohChart series={series} threshold={threshold} width={chartWidth} />
        </div>
        <div className="bc-life-cards">
          {series.map((s) => (
            <StrategyFacts key={s.key} s={s} battery={battery} />
          ))}
        </div>
      </div>
    </details>
  );
}
