// Small canvas helpers shared by the heatmap and the time chart.
import { useEffect, useState, type RefObject } from "react";

/** Sizes a canvas for crisp drawing at the device pixel ratio and returns its
 * 2D context scaled to CSS pixels (null when canvas is unavailable). */
export function prepareCanvas(
  canvas: HTMLCanvasElement,
  width: number,
  height: number,
): CanvasRenderingContext2D | null {
  const dpr = Math.min(3, Math.max(1, window.devicePixelRatio || 1));
  const w = Math.max(1, Math.round(width * dpr));
  const h = Math.max(1, Math.round(height * dpr));
  if (canvas.width !== w) canvas.width = w;
  if (canvas.height !== h) canvas.height = h;
  canvas.style.width = `${width}px`;
  canvas.style.height = `${height}px`;
  const ctx = canvas.getContext("2d");
  if (!ctx) return null;
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, width, height);
  return ctx;
}

/** Width of an element in CSS px, tracked with ResizeObserver. */
export function useWidth(ref: RefObject<HTMLElement>, fallback = 600): number {
  const [width, setWidth] = useState(fallback);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const update = () => setWidth(Math.max(200, Math.floor(el.clientWidth)));
    update();
    if (typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(update);
    ro.observe(el);
    return () => ro.disconnect();
  }, [ref]);
  return width;
}

/** "Nice" axis ticks covering [lo, hi] with about `count` steps. */
export function niceTicks(lo: number, hi: number, count = 4): number[] {
  if (!(hi > lo)) return [lo];
  const raw = (hi - lo) / count;
  const mag = 10 ** Math.floor(Math.log10(raw));
  // Nearest nice step at or a little below the raw step (up to count*1.5 ticks).
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw / 1.5) ?? 10 * mag;
  const out: number[] = [];
  const first = Math.ceil(lo / step - 1e-9);
  for (let i = first; i * step <= hi + 1e-9; i++) {
    const v = Math.round(i * step * 1e9) / 1e9;
    out.push(v === 0 ? 0 : v);
  }
  return out;
}

/** Times a block with the User Timing API (visible in dev tools / e2e). */
export function timed<T>(name: string, fn: () => T): T {
  const t0 = performance.now();
  try {
    return fn();
  } finally {
    try {
      performance.measure(name, { start: t0, end: performance.now() });
    } catch {
      /* older browsers: no-op */
    }
  }
}
