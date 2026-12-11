// Year overview as a carpet plot: one column per day (x), one row per
// quarter hour (y, 00:00 at the top). Hover / arrow keys read a cell out;
// a click or Enter opens that day in the time chart below.
import { useEffect, useMemo, useRef, useState, type KeyboardEvent, type MouseEvent } from "react";
import { prepareCanvas, timed, useWidth } from "./canvas";
import { DIVERGING, SEQ_BLUE, rampColor, rgbCss, readPalette, hexToRgb, type Rgb } from "./colors";
import type { OperationData, StrategyData } from "./data";
import { MONTHS_SHORT_DA, WEEKDAYS_SHORT_DA } from "./aggregate";

export type HeatMetric = "soc" | "battery" | "import" | "price";

export const HEAT_METRICS: { key: HeatMetric; label: string }[] = [
  { key: "soc", label: "Ladetilstand" },
  { key: "battery", label: "Op-/afladning" },
  { key: "import", label: "Køb fra nettet" },
  { key: "price", label: "Elpris" },
];

const ROWS = 96;
const LEFT = 36;
const RIGHT = 4;
const BOTTOM = 18;

interface Scale {
  lo: number;
  hi: number;
  diverging: boolean;
  unit: string;
  decimals: number;
  value: (t: number) => number;
  legendLo: string;
  legendHi: string;
}

function percentile(values: Float64Array, q: number): number {
  const sorted = Float64Array.from(values).sort();
  return sorted[Math.min(sorted.length - 1, Math.max(0, Math.round(q * (sorted.length - 1))))];
}

export function heatScale(data: OperationData, s: StrategyData, metric: HeatMetric): Scale {
  const toKw = 1 / data.stepHours;
  switch (metric) {
    case "soc":
      return {
        lo: 0, hi: 100, diverging: false, unit: "%", decimals: 0,
        value: (t) => (100 * s.soc[t]) / data.capacityKwh,
        legendLo: "0 %", legendHi: "100 %",
      };
    case "battery": {
      let m = 0.1;
      const v = new Float64Array(data.n);
      for (let t = 0; t < data.n; t++) {
        v[t] = (s.discharge[t] - s.chargePv[t] - s.chargeGrid[t]) * toKw;
        if (Math.abs(v[t]) > m) m = Math.abs(v[t]);
      }
      const r = Math.ceil(m * 10) / 10;
      return {
        lo: -r, hi: r, diverging: true, unit: "kW", decimals: 1,
        value: (t) => v[t],
        legendLo: `Opladning ${r.toLocaleString("da-DK")} kW`,
        legendHi: `Afladning ${r.toLocaleString("da-DK")} kW`,
      };
    }
    case "import": {
      const v = s.imp.map((x) => x * toKw);
      const hi = Math.max(0.1, percentile(v, 0.99));
      return {
        lo: 0, hi, diverging: false, unit: "kW", decimals: 1,
        value: (t) => v[t],
        legendLo: "0 kW", legendHi: `${hi.toLocaleString("da-DK", { maximumFractionDigits: 1 })} kW+`,
      };
    }
    case "price": {
      const lo = percentile(data.buy, 0.01);
      const hi = Math.max(lo + 0.01, percentile(data.buy, 0.99));
      const f = (x: number) => x.toLocaleString("da-DK", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
      return {
        lo, hi, diverging: false, unit: "kr./kWh", decimals: 2,
        value: (t) => data.buy[t],
        legendLo: `${f(lo)} kr.`, legendHi: `${f(hi)} kr./kWh`,
      };
    }
  }
}

function colorOf(scale: Scale, v: number): Rgb {
  const u = (v - scale.lo) / (scale.hi - scale.lo);
  return rampColor(scale.diverging ? DIVERGING : SEQ_BLUE, u);
}

interface Props {
  data: OperationData;
  strategy: StrategyData;
  metric: HeatMetric;
  onPickDay: (day: number) => void;
}

export function Heatmap({ data, strategy, metric, onPickDay }: Props) {
  const wrapRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const width = useWidth(wrapRef);
  const narrow = width < 480;
  const height = (narrow ? 144 : 192) + BOTTOM;
  const plotH = height - BOTTOM;
  const plotW = width - LEFT - RIGHT;
  const days = data.dayStarts.length - 1;
  const [cell, setCell] = useState<{ day: number; row: number } | null>(null);

  const scale = useMemo(() => heatScale(data, strategy, metric), [data, strategy, metric]);
  // Step index per (day, row); -1 where the clock skips a quarter (DST).
  const grid = useMemo(() => {
    const g = new Int32Array(days * ROWS).fill(-1);
    for (let t = 0; t < data.n; t++) {
      const row = Math.floor(data.minuteOfDay[t] / 15);
      const idx = data.dayOf[t] * ROWS + row;
      if (g[idx] < 0) g[idx] = t; // DST fall-back: the first of the two hours
    }
    return g;
  }, [data, days]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    timed("bc-op-heatmap", () => {
      const ctx = prepareCanvas(canvas, width, height);
      if (!ctx) return;
      const pal = readPalette(wrapRef.current);
      // Paint the days x 96 image at 1 px per cell, then scale it up.
      const img = new ImageData(days, ROWS);
      const empty = hexToRgb(pal.empty.startsWith("#") ? pal.empty : "#f3f3f3");
      for (let d = 0; d < days; d++) {
        for (let r = 0; r < ROWS; r++) {
          const t = grid[d * ROWS + r];
          const c = t < 0 ? empty : colorOf(scale, scale.value(t));
          const o = (r * days + d) * 4;
          img.data[o] = c[0];
          img.data[o + 1] = c[1];
          img.data[o + 2] = c[2];
          img.data[o + 3] = 255;
        }
      }
      const off = document.createElement("canvas");
      off.width = days;
      off.height = ROWS;
      off.getContext("2d")?.putImageData(img, 0, 0);
      ctx.imageSmoothingEnabled = false;
      ctx.drawImage(off, LEFT, 0, plotW, plotH);

      // Axes: hours left, month starts below.
      ctx.fillStyle = pal.text2;
      ctx.font = "11px system-ui, -apple-system, 'Segoe UI', sans-serif";
      ctx.textAlign = "right";
      ctx.textBaseline = "middle";
      for (const h of [0, 6, 12, 18, 24]) {
        const y = (h / 24) * plotH;
        ctx.fillText(`kl. ${String(h).padStart(2, "0")}`, LEFT - 4, Math.min(plotH - 5, Math.max(5, y)));
      }
      ctx.textAlign = "left";
      ctx.textBaseline = "top";
      ctx.strokeStyle = pal.surface;
      ctx.lineWidth = 1;
      for (let d = 0; d < days; d++) {
        if (data.dateOfDay[d] !== 1) continue;
        const x = LEFT + (d / days) * plotW;
        if (d > 0) {
          ctx.beginPath();
          ctx.moveTo(Math.round(x) + 0.5, 0);
          ctx.lineTo(Math.round(x) + 0.5, plotH);
          ctx.stroke();
        }
        const m = data.monthOfDay[d];
        if (!narrow || m % 3 === 0) ctx.fillText(MONTHS_SHORT_DA[m], x + 2, plotH + 4);
      }
      // Cursor cell outline.
      if (cell) {
        const cw = plotW / days;
        const ch = plotH / ROWS;
        ctx.strokeStyle = pal.text;
        ctx.lineWidth = 1.5;
        ctx.strokeRect(LEFT + cell.day * cw - 1.5, cell.row * ch - 1.5, Math.max(cw, 1) + 3, ch * 4 + 3);
      }
    });
  }, [data, grid, scale, width, height, plotW, plotH, days, narrow, cell]);

  const at = (e: MouseEvent<HTMLCanvasElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    const x = e.clientX - r.left - LEFT;
    const y = e.clientY - r.top;
    if (x < 0 || x >= plotW || y < 0 || y >= plotH) return null;
    return {
      day: Math.min(days - 1, Math.floor((x / plotW) * days)),
      row: Math.min(ROWS - 4, Math.floor(((y / plotH) * ROWS) / 4) * 4),
    };
  };

  const onKey = (e: KeyboardEvent<HTMLDivElement>) => {
    const c = cell ?? { day: 0, row: 48 };
    const moves: Record<string, [number, number]> = {
      ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -4], ArrowDown: [0, 4],
      PageUp: [-7, 0], PageDown: [7, 0],
    };
    if (moves[e.key]) {
      e.preventDefault();
      const [dd, dr] = moves[e.key];
      setCell({
        day: Math.max(0, Math.min(days - 1, c.day + dd)),
        row: Math.max(0, Math.min(ROWS - 4, c.row + dr)),
      });
    } else if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      onPickDay(c.day);
    }
  };

  let readout = "Peg på et felt for at se værdien – klik for at åbne dagen i grafen nedenfor.";
  if (cell) {
    const d = cell.day;
    // Hour mean of the 4 quarters in the cell (skipping DST gaps).
    let sum = 0;
    let k = 0;
    for (let r = cell.row; r < cell.row + 4; r++) {
      const t = grid[d * ROWS + r];
      if (t >= 0) {
        sum += scale.value(t);
        k++;
      }
    }
    const label = HEAT_METRICS.find((m) => m.key === metric)?.label ?? "";
    const hh = String(cell.row / 4).padStart(2, "0");
    const v = k
      ? `${(sum / k).toLocaleString("da-DK", { minimumFractionDigits: scale.decimals, maximumFractionDigits: scale.decimals })} ${scale.unit}`
      : "–";
    readout =
      `${WEEKDAYS_SHORT_DA[data.weekdayOfDay[d]]} ${data.dateOfDay[d]}. ${MONTHS_SHORT_DA[data.monthOfDay[d]]} ` +
      `kl. ${hh}–${String(cell.row / 4 + 1).padStart(2, "0")}: ${label} ${v}` +
      (metric === "battery" && k ? (sum > 0 ? " (afladning)" : sum < 0 ? " (opladning)" : "") : "");
  }

  const gradient = (scale.diverging ? DIVERGING : SEQ_BLUE).map(rgbCss).join(", ");
  return (
    <div className="bc-op-heat" ref={wrapRef}>
      <div
        className="bc-op-canvas-wrap"
        tabIndex={0}
        role="img"
        aria-label={`Kalenderkort over året: ${HEAT_METRICS.find((m) => m.key === metric)?.label}. Piletaster flytter markøren, Enter åbner dagen.`}
        onKeyDown={onKey}
      >
        <canvas
          ref={canvasRef}
          className="bc-op-canvas"
          onPointerMove={(e) => {
            const c = at(e);
            if (c) setCell(c);
          }}
          onClick={(e) => {
            const c = at(e);
            if (c) onPickDay(c.day);
          }}
        />
      </div>
      <div className="bc-op-legend-scale" aria-hidden="true">
        <span>{scale.legendLo}</span>
        <span className="bc-op-gradient" style={{ background: `linear-gradient(90deg, ${gradient})` }} />
        <span>{scale.legendHi}</span>
      </div>
      <p className="bc-op-readout" aria-live="polite">
        {readout}
      </p>
    </div>
  );
}
