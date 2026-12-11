// Chart colours of the operation view. Roles, not raw hex, in the drawing
// code: the canvas reads the CSS custom properties of .bc-op (operation.css,
// light values plus a dark set), these constants are the fallbacks.
//
// Entities (validated with the dataviz palette validator, adjacent pairs in
// the stack order PV | battery | grid | load, light and dark: all checks pass;
// PV and battery sit below 3:1 on white, relieved by the legend, readout,
// monthly table and the text summary):
//   PV yellow, battery aqua, grid blue, household load red.
// Sequential ramp (heatmap magnitudes): one blue hue, light -> dark.
// Diverging (battery power): blue = charging, red = discharging, grey midpoint.

export interface Palette {
  surface: string;
  text: string;
  text2: string;
  grid: string;
  axis: string;
  pv: string;
  battery: string;
  net: string;
  load: string;
  price: string;
  priceSell: string;
  empty: string;
}

export const LIGHT: Palette = {
  surface: "#ffffff",
  text: "#191919",
  text2: "#666666",
  grid: "#e7e7e7",
  axis: "#c2c2c2",
  pv: "#f2a600",
  battery: "#00b894",
  net: "#257de0",
  load: "#ec4647",
  price: "#3d3d3d",
  priceSell: "#8a8a8a",
  empty: "#f3f3f3",
};

const VARS: Record<keyof Palette, string> = {
  surface: "--bc-op-surface",
  text: "--bc-op-text",
  text2: "--bc-op-text-2",
  grid: "--bc-op-grid",
  axis: "--bc-op-axis",
  pv: "--bc-op-pv",
  battery: "--bc-op-battery",
  net: "--bc-op-net",
  load: "--bc-op-load",
  price: "--bc-op-price",
  priceSell: "--bc-op-price-sell",
  empty: "--bc-op-empty",
};

/** The palette in effect for an element (CSS variables, light fallbacks). */
export function readPalette(el: Element | null): Palette {
  if (!el || typeof getComputedStyle !== "function") return LIGHT;
  const cs = getComputedStyle(el);
  const out = { ...LIGHT };
  for (const key of Object.keys(VARS) as (keyof Palette)[]) {
    const v = cs.getPropertyValue(VARS[key]).trim();
    if (v) out[key] = v;
  }
  return out;
}

export type Rgb = [number, number, number];

export function hexToRgb(hex: string): Rgb {
  const h = hex.replace("#", "");
  const full = h.length === 3 ? h.split("").map((c) => c + c).join("") : h;
  const v = parseInt(full, 16);
  return [(v >> 16) & 255, (v >> 8) & 255, v & 255];
}

/** Sequential blue ramp (palette steps 100 -> 700). */
export const SEQ_BLUE: Rgb[] = [
  "#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#2370cd", "#1757ac", "#0e3d7e",
].map(hexToRgb);

/** Diverging: charging (blue, -1) <- grey (0) -> discharging (red, +1). */
export const DIVERGING: Rgb[] = [
  "#0f4a96", "#257de0", "#84b9f3", "#ececec", "#f5a3a3", "#ec4647", "#a32a2b",
].map(hexToRgb);

/** Colour at position u in [0, 1] along evenly spaced stops (linear RGB mix). */
export function rampColor(stops: Rgb[], u: number): Rgb {
  const x = Math.max(0, Math.min(1, Number.isFinite(u) ? u : 0)) * (stops.length - 1);
  const i = Math.min(stops.length - 2, Math.floor(x));
  const f = x - i;
  const a = stops[i];
  const b = stops[i + 1];
  return [
    Math.round(a[0] + (b[0] - a[0]) * f),
    Math.round(a[1] + (b[1] - a[1]) * f),
    Math.round(a[2] + (b[2] - a[2]) * f),
  ];
}

export const rgbCss = (c: Rgb): string => `rgb(${c[0]}, ${c[1]}, ${c[2]})`;

export function withAlpha(hex: string, alpha: number): string {
  if (!hex.startsWith("#")) return hex;
  const [r, g, b] = hexToRgb(hex);
  return `rgba(${r}, ${g}, ${b}, ${alpha})`;
}
