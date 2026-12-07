// Readable Danish names for internal request codes shown in the widget.
// Mirrors engine/src/besscalc/format_da.py.

export const ORIENTATION_LABELS: Record<string, string> = {
  S: "syd",
  SE_SW: "sydøst/sydvest",
  E_W: "øst/vest",
};

export const PROFILE_LABELS: Record<string, string> = {
  base: "almindelig husstand",
  base_ev: "husstand med elbil",
  base_hp: "husstand med varmepumpe",
  base_ev_hp: "husstand med elbil og varmepumpe",
};

export const TAX_SCENARIO_LABELS: Record<string, string> = {
  low_2026_27: "nedsat elafgift 2026–27, derefter fuld sats",
  normalized_post_2027: "fuld elafgift alle år",
};

export const labelOf = (labels: Record<string, string>, code: string): string =>
  labels[code] ?? code;
