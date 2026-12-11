// Time-series view with zoom (year -> month -> week -> day) and pan: three
// panels on one shared time axis (no dual y-axes):
//   1. energy flows in kW, stacked around zero - sources above (PV, battery
//      discharge, grid import), uses below (battery charge from PV / from the
//      grid (hatched), grid export, household load);
//   2. battery state of charge in % (min-max band + mean when aggregated);
//   3. buy price (band + mean) and sell price (dashed) in kr./kWh.
// Year view aggregates to days, month view to hours, week/day show 15-min steps.
import {
  useEffect,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
  type PointerEvent,
} from "react";
import { niceTicks, prepareCanvas, timed, useWidth } from "./canvas";
import { LIGHT, readPalette, withAlpha, type Palette } from "./colors";
import { localParts, type OperationData, type StrategyData } from "./data";
import {
  aggregate,
  bucketBounds,
  MONTHS_SHORT_DA,
  panView,
  viewDays,
  WEEKDAYS_SHORT_DA,
  zoomView,
  type Buckets,
  type View,
} from "./aggregate";

export interface Toggles {
  pv: boolean;
  load: boolean;
  net: boolean;
  battery: boolean;
  soc: boolean;
  price: boolean;
}

interface Props {
  data: OperationData;
  strategy: StrategyData;
  view: View;
  onView: (v: View) => void;
  toggles: Toggles;
}

type Layer = {
  key: keyof Buckets;
  entity: "pv" | "battery" | "net" | "load";
  label: string;
  sign: 1 | -1;
  hatched?: boolean;
};

// Stack order from the zero line outwards (adjacent pairs validated).
export const LAYERS: Layer[] = [
  { key: "pv", entity: "pv", label: "Solceller", sign: 1 },
  { key: "discharge", entity: "battery", label: "Afladning", sign: 1 },
  { key: "imp", entity: "net", label: "Køb fra nettet", sign: 1 },
  { key: "chargePv", entity: "battery", label: "Opladning fra sol", sign: -1 },
  { key: "chargeGrid", entity: "battery", label: "Opladning fra nettet", sign: -1, hatched: true },
  { key: "exp", entity: "net", label: "Salg til nettet", sign: -1 },
  { key: "load", entity: "load", label: "Forbrug", sign: -1 },
];

const FONT = "11px system-ui, -apple-system, 'Segoe UI', sans-serif";
const R = 8;
const TITLE = 16;
const GAP = 10;
const XAXIS = 18;

const fmt = (v: number, d: number) =>
  v.toLocaleString("da-DK", { minimumFractionDigits: d, maximumFractionDigits: d });

/** Fewest decimals (0-2) that show every tick exactly. */
export function tickDecimals(ticks: number[]): number {
  for (let d = 0; d < 2; d++) {
    if (ticks.every((t) => Math.abs(t * 10 ** d - Math.round(t * 10 ** d)) < 1e-6)) return d;
  }
  return 2;
}

interface Panel {
  key: "flow" | "soc" | "price";
  title: string;
  top: number;
  height: number;
  lo: number;
  hi: number;
  ticks: number[];
  tickFmt: (v: number) => string;
}

function hatchPattern(ctx: CanvasRenderingContext2D, color: string): CanvasPattern | string {
  const c = document.createElement("canvas");
  c.width = 6;
  c.height = 6;
  const p = c.getContext("2d");
  if (!p) return color;
  p.fillStyle = withAlpha(color, 0.35);
  p.fillRect(0, 0, 6, 6);
  p.strokeStyle = color;
  p.lineWidth = 2;
  p.beginPath();
  p.moveTo(-1, 7);
  p.lineTo(7, -1);
  p.moveTo(5, 7);
  p.lineTo(7, 5);
  p.moveTo(-1, 1);
  p.lineTo(1, -1);
  p.stroke();
  return ctx.createPattern(c, "repeat") ?? color;
}

/** Human label of a bucket's time span. */
export function bucketLabel(data: OperationData, view: View, b: Buckets, i: number): string {
  const stepMs = data.stepHours * 3_600_000;
  const s = localParts(data.startMs + b.bounds[i] * stepMs);
  const e = localParts(data.startMs + b.bounds[i + 1] * stepMs);
  const day = `${WEEKDAYS_SHORT_DA[(s.weekday + 7) % 7]} ${s.date}. ${MONTHS_SHORT_DA[s.month]}`;
  const hm = (p: { hour: number; minute: number }) =>
    `${String(p.hour).padStart(2, "0")}.${String(p.minute).padStart(2, "0")}`;
  if (view.level === "year") return day;
  if (view.level === "month") return `${day} kl. ${hm(s)}–${hm(e)}`;
  return `${day} kl. ${hm(s)}–${hm(e)}`;
}

export function TimeChart({ data, strategy, view, onView, toggles }: Props) {
  const wrapRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const width = useWidth(wrapRef);
  const narrow = width < 480;
  const L = narrow ? 36 : 46;
  const plotW = width - L - R;
  const [cursor, setCursor] = useState<number | null>(null);
  const [pal, setPal] = useState<Palette>(LIGHT);
  useEffect(() => setPal(readPalette(wrapRef.current)), []);
  const swipe = useRef<{ x: number; y: number; id: number } | null>(null);

  const buckets = useMemo(
    () => timed("bc-op-aggregate", () => aggregate(data, strategy, bucketBounds(data, view))),
    [data, strategy, view],
  );
  const k = buckets.bounds.length - 1;
  useEffect(() => setCursor(null), [view.level, view.day]);

  const layers = LAYERS.filter((l) => toggles[l.entity]);

  const panels = useMemo<Panel[]>(() => {
    const out: Panel[] = [];
    let top = TITLE;
    // Flow extent: largest stack either side of zero.
    let pos = 0.1;
    let neg = 0.1;
    for (let i = 0; i < k; i++) {
      let p = 0;
      let n = 0;
      for (const l of layers) {
        const v = (buckets[l.key] as Float64Array)[i];
        if (l.sign > 0) p += v;
        else n += v;
      }
      if (p > pos) pos = p;
      if (n > neg) neg = n;
    }
    const fTicks = niceTicks(-neg, pos, narrow ? 4 : 5);
    const fh = narrow ? 156 : 190;
    out.push({
      key: "flow", title: "Energistrømme (kW) – kilder over nul, forbrug under nul",
      top, height: fh, lo: Math.min(-neg, fTicks[0]), hi: Math.max(pos, fTicks[fTicks.length - 1]),
      ticks: fTicks, tickFmt: (v) => fmt(Math.abs(v), tickDecimals(fTicks)),
    });
    top += fh + GAP + TITLE;
    if (toggles.soc) {
      out.push({
        key: "soc", title: "Ladetilstand (% af kapaciteten)", top, height: 64, lo: 0, hi: 100,
        ticks: [0, 50, 100], tickFmt: (v) => `${v}`,
      });
      top += 64 + GAP + TITLE;
    }
    if (toggles.price) {
      let lo = Infinity;
      let hi = -Infinity;
      const aggregated = view.level === "year" || view.level === "month";
      for (let i = 0; i < k; i++) {
        lo = Math.min(lo, buckets.sellMean[i], aggregated ? buckets.buyMin[i] : buckets.buyMean[i]);
        hi = Math.max(hi, aggregated ? buckets.buyMax[i] : buckets.buyMean[i]);
      }
      if (!(hi > lo)) hi = lo + 0.1;
      const ticks = niceTicks(Math.min(0, lo), hi, 3);
      out.push({
        key: "price", title: "Elpris (kr./kWh) – køb og salg", top, height: 78,
        lo: Math.min(ticks[0], lo), hi: Math.max(ticks[ticks.length - 1], hi), ticks,
        tickFmt: (v) => fmt(v, tickDecimals(ticks)),
      });
    }
    return out;
  }, [buckets, k, layers, narrow, toggles.soc, toggles.price, view.level]);

  const last = panels[panels.length - 1];
  const height = last.top + last.height + XAXIS;

  // X ticks (bucket index -> label).
  const xTicks = useMemo(() => {
    const out: { i: number; label: string }[] = [];
    const [a, b] = viewDays(data, view);
    if (view.level === "year") {
      for (let d = a; d < b; d++) {
        if (data.dateOfDay[d] === 1 && (!narrow || data.monthOfDay[d] % 3 === 0)) {
          out.push({ i: d - a, label: MONTHS_SHORT_DA[data.monthOfDay[d]] });
        }
      }
    } else if (view.level === "month") {
      for (let d = a; d < b; d++) {
        const date = data.dateOfDay[d];
        if (narrow ? date === 1 || date === 15 : [1, 8, 15, 22, 29].includes(date)) {
          const i = buckets.bounds.findIndex((t) => t >= data.dayStarts[d]);
          out.push({ i, label: `${date}. ${MONTHS_SHORT_DA[data.monthOfDay[d]]}` });
        }
      }
    } else if (view.level === "week") {
      for (let d = a; d < b; d++) {
        const i = data.dayStarts[d] - data.dayStarts[a];
        out.push({
          i,
          label: narrow ? `${data.dateOfDay[d]}.` : `${WEEKDAYS_SHORT_DA[data.weekdayOfDay[d]]} ${data.dateOfDay[d]}.`,
        });
      }
    } else {
      for (let i = 0; i < k; i++) {
        const m = data.minuteOfDay[buckets.bounds[i]];
        if (m % 60 === 0 && (m / 60) % (narrow ? 6 : 3) === 0) {
          out.push({ i, label: `kl. ${String(m / 60).padStart(2, "0")}` });
        }
      }
    }
    return out;
  }, [data, view, buckets, k, narrow]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    timed("bc-op-timechart", () => {
      const ctx = prepareCanvas(canvas, width, height);
      if (!ctx) return;
      const xOf = (i: number) => L + (i / k) * plotW;
      ctx.font = FONT;

      for (const p of panels) {
        const yOf = (v: number) => p.top + ((p.hi - v) / (p.hi - p.lo)) * p.height;
        // Title + grid + y labels.
        ctx.fillStyle = pal.text2;
        ctx.textAlign = "left";
        ctx.textBaseline = "bottom";
        ctx.fillText(narrow ? p.title.replace(/ –.*$/, "") : p.title, L, p.top - 4);
        ctx.textAlign = "right";
        ctx.textBaseline = "middle";
        for (const t of p.ticks) {
          const y = Math.round(yOf(t)) + 0.5;
          ctx.strokeStyle = t === 0 && p.key === "flow" ? pal.axis : pal.grid;
          ctx.lineWidth = 1;
          ctx.beginPath();
          ctx.moveTo(L, y);
          ctx.lineTo(L + plotW, y);
          ctx.stroke();
          ctx.fillText(p.tickFmt(t), L - 5, y);
        }
        // Vertical guides at x ticks.
        ctx.strokeStyle = pal.grid;
        for (const t of xTicks) {
          const x = Math.round(xOf(t.i)) + 0.5;
          ctx.beginPath();
          ctx.moveTo(x, p.top);
          ctx.lineTo(x, p.top + p.height);
          ctx.stroke();
        }

        if (p.key === "flow") {
          const cumPos = new Float64Array(k);
          const cumNeg = new Float64Array(k);
          for (const l of layers) {
            const vals = buckets[l.key] as Float64Array;
            const base = l.sign > 0 ? cumPos : cumNeg;
            const color = pal[l.entity];
            ctx.fillStyle = l.hatched ? hatchPattern(ctx, color) : color;
            ctx.beginPath();
            for (let i = 0; i < k; i++) {
              const y = yOf(l.sign * (base[i] + vals[i]));
              if (i === 0) ctx.moveTo(xOf(0), y);
              else ctx.lineTo(xOf(i), y);
              ctx.lineTo(xOf(i + 1), y);
            }
            for (let i = k - 1; i >= 0; i--) {
              const y = yOf(l.sign * base[i]);
              ctx.lineTo(xOf(i + 1), y);
              ctx.lineTo(xOf(i), y);
            }
            ctx.closePath();
            ctx.fill();
            for (let i = 0; i < k; i++) base[i] += vals[i];
          }
          // Zero line on top of the fills.
          ctx.strokeStyle = pal.text2;
          ctx.lineWidth = 1;
          const y0 = Math.round(yOf(0)) + 0.5;
          ctx.beginPath();
          ctx.moveTo(L, y0);
          ctx.lineTo(L + plotW, y0);
          ctx.stroke();
        } else if (p.key === "soc") {
          const aggregated = view.level === "year" || view.level === "month";
          // Reserve (bottom of the usable window).
          const reserve = (100 * data.socMinKwh) / data.capacityKwh;
          if (reserve > 0.5) {
            ctx.fillStyle = withAlpha(pal.text2, 0.08);
            ctx.fillRect(L, yOf(reserve), plotW, yOf(0) - yOf(reserve));
          }
          if (aggregated) {
            ctx.fillStyle = withAlpha(pal.battery, 0.25);
            ctx.beginPath();
            for (let i = 0; i < k; i++) {
              const y = yOf(buckets.socMax[i]);
              if (i === 0) ctx.moveTo(xOf(0), y);
              else ctx.lineTo(xOf(i), y);
              ctx.lineTo(xOf(i + 1), y);
            }
            for (let i = k - 1; i >= 0; i--) {
              const y = yOf(buckets.socMin[i]);
              ctx.lineTo(xOf(i + 1), y);
              ctx.lineTo(xOf(i), y);
            }
            ctx.closePath();
            ctx.fill();
          }
          ctx.strokeStyle = pal.battery;
          ctx.lineWidth = 2;
          ctx.lineJoin = "round";
          ctx.beginPath();
          for (let i = 0; i < k; i++) {
            const x = (xOf(i) + xOf(i + 1)) / 2;
            const y = yOf(buckets.socMean[i]);
            if (i === 0) ctx.moveTo(x, y);
            else ctx.lineTo(x, y);
          }
          ctx.stroke();
        } else {
          const aggregated = view.level === "year" || view.level === "month";
          if (aggregated) {
            ctx.fillStyle = withAlpha(pal.price, 0.12);
            ctx.beginPath();
            for (let i = 0; i < k; i++) {
              const y = yOf(buckets.buyMax[i]);
              if (i === 0) ctx.moveTo(xOf(0), y);
              else ctx.lineTo(xOf(i), y);
              ctx.lineTo(xOf(i + 1), y);
            }
            for (let i = k - 1; i >= 0; i--) {
              const y = yOf(buckets.buyMin[i]);
              ctx.lineTo(xOf(i + 1), y);
              ctx.lineTo(xOf(i), y);
            }
            ctx.closePath();
            ctx.fill();
          }
          const stepLine = (vals: Float64Array, color: string, dash: number[]) => {
            ctx.strokeStyle = color;
            ctx.lineWidth = 1.5;
            ctx.setLineDash(dash);
            ctx.beginPath();
            for (let i = 0; i < k; i++) {
              const y = yOf(vals[i]);
              if (i === 0) ctx.moveTo(xOf(0), y);
              else ctx.lineTo(xOf(i), y);
              ctx.lineTo(xOf(i + 1), y);
            }
            ctx.stroke();
            ctx.setLineDash([]);
          };
          stepLine(buckets.sellMean, pal.priceSell, [4, 3]);
          stepLine(buckets.buyMean, pal.price, []);
        }
      }

      // X axis labels.
      ctx.fillStyle = pal.text2;
      ctx.textBaseline = "top";
      ctx.textAlign = "left";
      let lastRight = -Infinity;
      for (const t of xTicks) {
        const x = xOf(t.i) + 2;
        const w = ctx.measureText(t.label).width;
        if (x < lastRight + 4 || x + w > width) continue;
        ctx.fillText(t.label, x, last.top + last.height + 4);
        lastRight = x + w;
      }

      // Crosshair.
      if (cursor !== null && cursor < k) {
        const x0 = xOf(cursor);
        const x1 = xOf(cursor + 1);
        ctx.fillStyle = withAlpha(pal.text, 0.07);
        ctx.fillRect(x0, panels[0].top, Math.max(1, x1 - x0), last.top + last.height - panels[0].top);
        ctx.strokeStyle = pal.text;
        ctx.lineWidth = 1;
        const xm = Math.round((x0 + x1) / 2) + 0.5;
        ctx.beginPath();
        ctx.moveTo(xm, panels[0].top);
        ctx.lineTo(xm, last.top + last.height);
        ctx.stroke();
      }
    });
  }, [buckets, panels, xTicks, cursor, width, height, k, L, plotW, layers, narrow, view.level, data, pal]);

  const indexAt = (clientX: number, el: Element): number | null => {
    const r = el.getBoundingClientRect();
    const x = clientX - r.left - L;
    if (x < 0 || x > plotW) return null;
    return Math.max(0, Math.min(k - 1, Math.floor((x / plotW) * k)));
  };

  const zoomInAt = (i: number | null) => {
    if (view.level === "day") return;
    const day = i === null ? undefined : data.dayOf[buckets.bounds[i]];
    onView(zoomView(data, view, 1, day));
  };

  const onPointerDown = (e: PointerEvent<HTMLCanvasElement>) => {
    swipe.current = { x: e.clientX, y: e.clientY, id: e.pointerId };
  };
  const onPointerUp = (e: PointerEvent<HTMLCanvasElement>) => {
    const s = swipe.current;
    swipe.current = null;
    if (!s || s.id !== e.pointerId) return;
    const dx = e.clientX - s.x;
    if (Math.abs(dx) > 40 && Math.abs(dx) > Math.abs(e.clientY - s.y)) {
      const next = panView(data, view, dx < 0 ? 1 : -1);
      if (next) onView(next);
      return;
    }
    const i = indexAt(e.clientX, e.currentTarget);
    if (e.pointerType === "mouse") zoomInAt(i);
    else setCursor(i);
  };

  const onKey = (e: KeyboardEvent<HTMLDivElement>) => {
    const pan = (dir: -1 | 1) => {
      const next = panView(data, view, dir);
      if (next) onView(next);
    };
    switch (e.key) {
      case "ArrowLeft":
      case "ArrowRight": {
        e.preventDefault();
        const dir = e.key === "ArrowLeft" ? -1 : 1;
        if (e.shiftKey) pan(dir);
        else setCursor((c) => Math.max(0, Math.min(k - 1, c === null ? (dir > 0 ? 0 : k - 1) : c + dir)));
        break;
      }
      case "PageUp":
      case "PageDown":
        e.preventDefault();
        pan(e.key === "PageUp" ? -1 : 1);
        break;
      case "Home":
      case "End":
        e.preventDefault();
        setCursor(e.key === "Home" ? 0 : k - 1);
        break;
      case "+":
      case "=":
      case "Enter":
        e.preventDefault();
        zoomInAt(cursor);
        break;
      case "-":
      case "Escape":
      case "Backspace":
        if (view.level !== "year") {
          e.preventDefault();
          onView(zoomView(data, view, -1));
        }
        break;
    }
  };

  const readout = readoutFor(data, view, buckets, cursor, toggles, pal);

  return (
    <div className="bc-op-time" ref={wrapRef}>
      <div className="bc-op-readout-box" aria-live="polite">
        <strong>{readout.title}</strong>
        <span className="bc-op-readout-rows">
          {readout.rows.map((r) => (
            <span key={r.label} className="bc-op-readout-row">
              <span
                className={`bc-op-key${r.dashed ? " bc-op-key--dashed" : ""}${r.hatched ? " bc-op-key--hatched" : ""}`}
                style={{ color: r.color }}
                aria-hidden="true"
              />
              <span className="bc-op-readout-value">{r.value}</span> {r.label}
            </span>
          ))}
        </span>
      </div>
      <div
        className="bc-op-canvas-wrap"
        tabIndex={0}
        role="img"
        aria-label="Tidsgraf. Piletaster flytter markøren, Skift+pil eller Page Up/Down bladrer, Enter eller + zoomer ind, minus eller Escape zoomer ud."
        onKeyDown={onKey}
      >
        <canvas
          ref={canvasRef}
          className="bc-op-canvas bc-op-canvas--time"
          onPointerMove={(e) => {
            if (e.pointerType === "mouse") setCursor(indexAt(e.clientX, e.currentTarget));
          }}
          onPointerLeave={(e) => {
            if (e.pointerType === "mouse") setCursor(null);
          }}
          onPointerDown={onPointerDown}
          onPointerUp={onPointerUp}
          onPointerCancel={() => (swipe.current = null)}
        />
      </div>
    </div>
  );
}

interface ReadoutRow {
  label: string;
  value: string;
  color: string;
  dashed?: boolean;
  hatched?: boolean;
}

export function readoutFor(
  data: OperationData,
  view: View,
  b: Buckets,
  cursor: number | null,
  toggles: Toggles,
  pal: Palette = LIGHT,
): { title: string; rows: ReadoutRow[] } {
  const rows: ReadoutRow[] = [];
  const k = b.bounds.length - 1;
  const range = cursor === null ? [0, k] : [cursor, cursor + 1];
  const steps = b.bounds[range[1]] - b.bounds[range[0]];
  const hours = steps * data.stepHours;
  // Window: energy totals (kWh); one bucket: mean power (kW).
  const total = cursor === null;
  const pick = (arr: Float64Array) => {
    let s = 0;
    for (let i = range[0]; i < range[1]; i++) {
      s += arr[i] * (b.bounds[i + 1] - b.bounds[i]) * data.stepHours;
    }
    return total ? s : s / hours;
  };
  const unit = total ? "kWh" : "kW";
  const d = total ? (view.level === "day" ? 1 : 0) : 2;
  for (const l of LAYERS) {
    if (!toggles[l.entity]) continue;
    rows.push({
      label: l.label,
      value: `${fmt(pick(b[l.key] as Float64Array), d)} ${unit}`,
      color: pal[l.entity],
      hatched: l.hatched,
    });
  }
  if (toggles.soc) {
    let lo = Infinity;
    let hi = -Infinity;
    let mean = 0;
    for (let i = range[0]; i < range[1]; i++) {
      lo = Math.min(lo, b.socMin[i]);
      hi = Math.max(hi, b.socMax[i]);
      mean += b.socMean[i] * (b.bounds[i + 1] - b.bounds[i]);
    }
    mean /= steps;
    const kwh = (mean / 100) * data.capacityKwh;
    rows.push({
      label: "ladetilstand",
      value:
        hi - lo < 0.5
          ? `${fmt(mean, 0)} % (${fmt(kwh, 1)} kWh)`
          : `${fmt(lo, 0)}–${fmt(hi, 0)} % (gns. ${fmt(mean, 0)} %)`,
      color: pal.battery,
    });
  }
  if (toggles.price) {
    let buy = 0;
    let sell = 0;
    for (let i = range[0]; i < range[1]; i++) {
      const w = b.bounds[i + 1] - b.bounds[i];
      buy += b.buyMean[i] * w;
      sell += b.sellMean[i] * w;
    }
    rows.push({ label: "købspris", value: `${fmt(buy / steps, 2)} kr./kWh`, color: pal.price });
    rows.push({
      label: "salgspris",
      value: `${fmt(sell / steps, 2)} kr./kWh`,
      color: pal.priceSell,
      dashed: true,
    });
  }
  const title =
    cursor === null
      ? `I alt i perioden${toggles.price ? " (priser: gennemsnit)" : ""}:`
      : `${bucketLabel(data, view, b, cursor)}${view.level === "year" ? " (gns. effekt)" : ""}:`;
  return { title, rows };
}
