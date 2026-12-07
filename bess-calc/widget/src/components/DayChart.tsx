import { useEffect, useMemo, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import { useT } from "../i18n";
import type { SampleDay } from "../dayView/types";
import "../dayView/dayView.css";

// One sample day, plain SVG (no chart library):
//   top panel    - household load and PV as overlaid areas, battery discharge
//                  (up) / charge (down) as bars, kW on the left axis; the buy
//                  price as a step line on its own right-hand axis (kr./kWh).
//   bottom panel - battery state of charge (% of usable capacity).
// Hover / arrow keys move a crosshair with a tooltip; the parent renders the
// data table as the text alternative.

const SLOTS = 96;
const KW_PER_KWH = 4; // a quarter-hour value in kWh * 4 = average kW

const M = { left: 38, right: 46, top: 10 };
const TOP_H = 190;
const GAP = 34;
const SOC_H = 64;
const AXIS_H = 20;

export const DAY_COLORS = {
  load: "#257de0",
  pv: "#f2a600",
  charge: "#00b894",
  discharge: "#f47230",
  price: "#3d3d3a",
  soc: "#6a4ce2",
};

export function slotTime(i: number): string {
  const h = Math.floor(i / 4);
  const m = (i % 4) * 15;
  return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}`;
}

function niceStep(range: number, target: number): number {
  const raw = range / Math.max(target, 1);
  const mag = 10 ** Math.floor(Math.log10(raw));
  const norm = raw / mag;
  return (norm <= 1 ? 1 : norm <= 2 ? 2 : norm <= 2.5 ? 2.5 : norm <= 5 ? 5 : 10) * mag;
}

function ticks(min: number, max: number, target: number): number[] {
  const step = niceStep(max - min || 1, target);
  const out: number[] = [];
  for (let v = Math.ceil(min / step - 1e-9) * step; v <= max + 1e-9; v += step) {
    out.push(Math.round(v * 1000) / 1000 + 0); // + 0 avoids "-0" labels
  }
  return out;
}

const numIn =
  (locale: string) =>
  (v: number, digits = 1): string =>
    v.toLocaleString(locale, { minimumFractionDigits: digits, maximumFractionDigits: digits });

function useWidth(): [React.RefObject<HTMLDivElement>, number] {
  const ref = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(600);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    setWidth(el.clientWidth || 600);
    if (typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver((entries) => {
      const w = Math.round(entries[0].contentRect.width);
      if (w > 0) setWidth(w);
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  return [ref, width];
}

interface Props {
  day: SampleDay;
  strategy: string;
  /** id of the caption element that describes the chart */
  describedBy?: string;
}

export function DayChart({ day, strategy, describedBy }: Props) {
  const dv = useT().dayView;
  const num = numIn(dv.locale);
  const [ref, width] = useWidth();
  const [hover, setHover] = useState<number | null>(null);
  const s = day.strategies[strategy] ?? Object.values(day.strategies)[0];
  const hasPv = day.pv_kwh.some((v) => v > 0);

  const g = useMemo(() => {
    const kw = (a: number[]) => a.map((v) => v * KW_PER_KWH);
    const load = kw(day.load_kwh);
    const pv = kw(day.pv_kwh);
    const charge = kw(s.charge_kwh);
    const discharge = kw(s.discharge_kwh);
    const yMax = Math.max(0.5, ...load, ...pv, ...discharge);
    const yMin = -Math.max(0, ...charge);
    const kwTicks = ticks(yMin, yMax, 4);
    const lo = Math.min(yMin, kwTicks[0]);
    const hi = Math.max(yMax, kwTicks[kwTicks.length - 1]);

    const plotW = Math.max(width - M.left - M.right, 120);
    const slotW = plotW / SLOTS;
    const x = (i: number) => M.left + i * slotW;
    const y = (v: number) => M.top + ((hi - v) / (hi - lo)) * TOP_H;
    const zeroY = y(0);

    // Price axis shares the zero line with the kW axis.
    const pMax = Math.max(...day.price_dkk_kwh, 0.5);
    const priceTicks = ticks(0, pMax, 3);
    const pHi = Math.max(pMax, priceTicks[priceTicks.length - 1]);
    const yp = (v: number) => zeroY - (v / pHi) * (zeroY - M.top);

    const socTop = M.top + TOP_H + GAP;
    const ys = (v: number) => socTop + ((100 - v) / 100) * SOC_H;

    const area = (vals: number[]) => {
      const pts = vals.map((v, i) => `${x(i + 0.5).toFixed(1)},${y(v).toFixed(1)}`);
      return `M${x(0.5).toFixed(1)},${zeroY.toFixed(1)}L${pts.join("L")}L${x(SLOTS - 0.5).toFixed(1)},${zeroY.toFixed(1)}Z`;
    };
    const line = (vals: number[], f: (v: number) => number) =>
      "M" + vals.map((v, i) => `${x(i + 0.5).toFixed(1)},${f(v).toFixed(1)}`).join("L");
    const step = (vals: number[], f: (v: number) => number) =>
      vals
        .map((v, i) => `${i === 0 ? "M" : "L"}${x(i).toFixed(1)},${f(v).toFixed(1)}H${x(i + 1).toFixed(1)}`)
        .join("");

    return {
      load, pv, charge, discharge, kwTicks, priceTicks, plotW, slotW, x, y, yp, ys, zeroY, socTop,
      loadArea: area(load),
      loadLine: line(load, y),
      pvArea: area(pv),
      pvLine: line(pv, y),
      priceLine: step(day.price_dkk_kwh, yp),
      socLine: line(s.soc_pct, ys),
      height: socTop + SOC_H + AXIS_H,
    };
  }, [day, s, width]);

  if (!s) return null;
  const narrow = width < 480;
  const hourStep = width < 420 ? 6 : 3;
  const barW = Math.max(g.slotW - 1, 1);

  function slotFromEvent(e: PointerEvent<SVGRectElement>): number {
    const rect = (e.currentTarget.ownerSVGElement as SVGSVGElement).getBoundingClientRect();
    const px = e.clientX - rect.left;
    return Math.min(SLOTS - 1, Math.max(0, Math.floor((px - M.left) / g.slotW)));
  }

  function onKey(e: KeyboardEvent<SVGSVGElement>) {
    const cur = hover ?? -1;
    let next: number | null = cur;
    if (e.key === "ArrowRight") next = Math.min(SLOTS - 1, cur + 1);
    else if (e.key === "ArrowLeft") next = Math.max(0, cur < 0 ? SLOTS - 1 : cur - 1);
    else if (e.key === "PageUp") next = Math.min(SLOTS - 1, cur + 4);
    else if (e.key === "PageDown") next = Math.max(0, cur - 4);
    else if (e.key === "Home") next = 0;
    else if (e.key === "End") next = SLOTS - 1;
    else if (e.key === "Escape") next = null;
    else return;
    e.preventDefault();
    setHover(next);
  }

  const tip =
    hover == null
      ? null
      : {
          time: `${slotTime(hover)}–${slotTime(hover + 1 === SLOTS ? 0 : hover + 1)}`,
          rows: [
            [dv.tipPrice, dv.price(num(day.price_dkk_kwh[hover], 2)), DAY_COLORS.price],
            [dv.tipLoad, `${num(g.load[hover])} kW`, DAY_COLORS.load],
            ...(hasPv ? [[dv.tipPv, `${num(g.pv[hover])} kW`, DAY_COLORS.pv]] : []),
            g.charge[hover] > 0
              ? [dv.tipCharge, `${num(g.charge[hover])} kW`, DAY_COLORS.charge]
              : g.discharge[hover] > 0
                ? [dv.tipDischarge, `${num(g.discharge[hover])} kW`, DAY_COLORS.discharge]
                : [dv.tipBattery, dv.tipIdle, DAY_COLORS.soc],
            [dv.tipSoc, `${num(s.soc_pct[hover], 0)} %`, DAY_COLORS.soc],
          ] as [string, string, string][],
        };
  const tipLeft = hover == null ? 0 : g.x(hover + 0.5);
  const tipOnLeft = tipLeft > width / 2;

  return (
    <div className="bc-daychart" ref={ref}>
      <ul className="bc-daychart-legend" aria-hidden="true">
        <li><span className="bc-swatch bc-swatch--area" style={{ background: DAY_COLORS.load }} />{dv.legendLoad}</li>
        {hasPv ? (
          <li><span className="bc-swatch bc-swatch--area" style={{ background: DAY_COLORS.pv }} />{dv.legendPv}</li>
        ) : null}
        <li><span className="bc-swatch" style={{ background: DAY_COLORS.charge }} />{dv.legendCharge}</li>
        <li><span className="bc-swatch" style={{ background: DAY_COLORS.discharge }} />{dv.legendDischarge}</li>
        <li><span className="bc-swatch bc-swatch--line" style={{ background: DAY_COLORS.price }} />{dv.legendPrice}</li>
      </ul>
      <svg
        className="bc-daychart-svg"
        width={width}
        height={g.height}
        viewBox={`0 0 ${width} ${g.height}`}
        role="img"
        aria-label={dv.chartAria(day.label || day.label_da)}
        aria-describedby={describedBy}
        tabIndex={0}
        onKeyDown={onKey}
        onBlur={() => setHover(null)}
      >
        {/* kW grid + left axis */}
        {g.kwTicks.map((t) => (
          <g key={`kw${t}`}>
            <line
              x1={M.left}
              x2={M.left + g.plotW}
              y1={g.y(t)}
              y2={g.y(t)}
              className={t === 0 ? "bc-dc-zero" : "bc-dc-grid"}
            />
            <text x={M.left - 6} y={g.y(t) + 4} textAnchor="end" className="bc-dc-tick">
              {num(t, Number.isInteger(t) ? 0 : 1)}
            </text>
          </g>
        ))}
        <text x={4} y={M.top - 1} className="bc-dc-unit">kW</text>
        {/* price axis (right) */}
        {g.priceTicks.map((t) => (
          <text
            key={`p${t}`}
            x={M.left + g.plotW + 6}
            y={g.yp(t) + 4}
            className="bc-dc-tick"
          >
            {num(t, t < 10 && !Number.isInteger(t) ? 1 : 0)}
          </text>
        ))}
        <text x={width - 4} y={M.top - 1} textAnchor="end" className="bc-dc-unit">{dv.priceUnit}</text>

        {/* areas */}
        <path d={g.loadArea} fill={DAY_COLORS.load} fillOpacity={0.16} />
        {hasPv ? <path d={g.pvArea} fill={DAY_COLORS.pv} fillOpacity={0.3} /> : null}
        <path d={g.loadLine} fill="none" stroke={DAY_COLORS.load} strokeWidth={1.5} />
        {hasPv ? <path d={g.pvLine} fill="none" stroke={DAY_COLORS.pv} strokeWidth={1.5} /> : null}

        {/* battery bars */}
        {g.discharge.map((v, i) =>
          v > 0 ? (
            <rect key={`d${i}`} x={g.x(i) + 0.5} y={g.y(v)} width={barW} height={g.zeroY - g.y(v)}
              fill={DAY_COLORS.discharge} />
          ) : null,
        )}
        {g.charge.map((v, i) =>
          v > 0 ? (
            <rect key={`c${i}`} x={g.x(i) + 0.5} y={g.zeroY} width={barW} height={g.y(-v) - g.zeroY}
              fill={DAY_COLORS.charge} />
          ) : null,
        )}

        {/* price step line */}
        <path d={g.priceLine} fill="none" stroke="#ffffff" strokeWidth={4} strokeLinejoin="round" />
        <path d={g.priceLine} fill="none" stroke={DAY_COLORS.price} strokeWidth={2} strokeLinejoin="round" />

        {/* SoC panel */}
        <text x={M.left} y={g.socTop - 8} className="bc-dc-panel-title">
          {dv.socTitle}
        </text>
        {[0, 50, 100].map((t) => (
          <g key={`s${t}`}>
            <line x1={M.left} x2={M.left + g.plotW} y1={g.ys(t)} y2={g.ys(t)}
              className={t === 0 ? "bc-dc-zero" : "bc-dc-grid"} />
            <text x={M.left - 6} y={g.ys(t) + 4} textAnchor="end" className="bc-dc-tick">
              {t} %
            </text>
          </g>
        ))}
        <path d={g.socLine} fill="none" stroke={DAY_COLORS.soc} strokeWidth={2} strokeLinejoin="round" />

        {/* x axis */}
        {Array.from({ length: 24 / hourStep + 1 }, (_, k) => k * hourStep).map((h) => (
          <text
            key={`h${h}`}
            x={g.x(h * 4)}
            y={g.socTop + SOC_H + 15}
            textAnchor={h === 0 ? "start" : h === 24 ? "end" : "middle"}
            className="bc-dc-tick"
          >
            {h === 24 ? "24" : String(h).padStart(2, "0")}
          </text>
        ))}

        {/* crosshair */}
        {hover != null ? (
          <g pointerEvents="none">
            <line x1={g.x(hover + 0.5)} x2={g.x(hover + 0.5)} y1={M.top} y2={g.socTop + SOC_H}
              className="bc-dc-crosshair" />
            <circle cx={g.x(hover + 0.5)} cy={g.ys(s.soc_pct[hover])} r={4} fill={DAY_COLORS.soc}
              stroke="#ffffff" strokeWidth={2} />
            <circle cx={g.x(hover + 0.5)} cy={g.yp(day.price_dkk_kwh[hover])} r={4}
              fill={DAY_COLORS.price} stroke="#ffffff" strokeWidth={2} />
          </g>
        ) : null}

        <rect
          x={M.left}
          y={0}
          width={g.plotW}
          height={g.socTop + SOC_H}
          fill="transparent"
          onPointerMove={(e) => setHover(slotFromEvent(e))}
          onPointerDown={(e) => setHover(slotFromEvent(e))}
          onPointerLeave={(e) => {
            if (e.pointerType === "mouse") setHover(null);
          }}
        />
      </svg>
      {narrow ? (
        // Phones: a fixed readout under the chart instead of a floating tooltip.
        <div className="bc-daychart-tip bc-daychart-tip--inline" aria-hidden="true">
          {tip ? (
            <>
              <strong>{dv.at(tip.time)}</strong>
              {tip.rows.map(([label, value, color]) => (
                <span key={label} className="bc-daychart-tip-row">
                  <span className="bc-swatch" style={{ background: color }} />
                  {label}: {value}
                </span>
              ))}
            </>
          ) : (
            <span className="bc-daychart-tip-empty">{dv.tapHint}</span>
          )}
        </div>
      ) : tip ? (
        <div
          className="bc-daychart-tip"
          style={tipOnLeft ? { right: width - tipLeft + 10 } : { left: tipLeft + 10 }}
          aria-hidden="true"
        >
          <strong>{dv.at(tip.time)}</strong>
          {tip.rows.map(([label, value, color]) => (
            <span key={label} className="bc-daychart-tip-row">
              <span className="bc-swatch" style={{ background: color }} />
              {label}: {value}
            </span>
          ))}
        </div>
      ) : null}
      <p className="bc-sr-only" aria-live="polite">
        {tip ? `${dv.at(tip.time)}: ${tip.rows.map(([l, v]) => `${l} ${v}`).join(", ")}` : ""}
      </p>
    </div>
  );
}
