// Auto-generated Danish caption that explains one sample day in plain words,
// e.g. "Batteriet lader fra solcellerne kl. 10–14 og bruger strømmen kl. 17–21,
// hvor prisen er 3,10 kr./kWh."

import type { SampleDay, StrategyDaySeries } from "./types";

const SLOTS_PER_HOUR = 4;
const ACTIVE_KWH = 0.005; // a quarter counts as active above this...
const ACTIVE_SHARE_OF_PEAK = 0.3; // ...and from 30% of the day's peak (ignores trickles)
const IDLE_DAY_KWH = 0.05; // below this in total, the battery is "idle"
const MERGE_GAP_SLOTS = 2; // runs separated by <= 30 min are one window
const SECOND_WINDOW_SHARE = 0.25; // mention a 2nd window if it holds >= 25% of the energy

export interface Window {
  start: number; // first slot (inclusive)
  end: number; // last slot (inclusive)
  energy: number;
}

/** Contiguous active windows, merged across short gaps, largest energy first. */
export function activeWindows(values: number[]): Window[] {
  const runs: Window[] = [];
  const threshold = Math.max(ACTIVE_KWH, ACTIVE_SHARE_OF_PEAK * Math.max(0, ...values));
  values.forEach((v, i) => {
    if (v <= ACTIVE_KWH || v < threshold) return;
    const last = runs[runs.length - 1];
    if (last && i - last.end - 1 <= MERGE_GAP_SLOTS) {
      last.end = i;
      last.energy += v;
    } else {
      runs.push({ start: i, end: i, energy: v });
    }
  });
  return runs.sort((a, b) => b.energy - a.energy || a.start - b.start);
}

/** The windows worth mentioning (1-2), in time order. */
export function mainWindows(values: number[]): Window[] {
  const all = activeWindows(values);
  if (all.length === 0) return [];
  const total = all.reduce((s, w) => s + w.energy, 0);
  const picked = all.slice(0, 2).filter((w, i) => i === 0 || w.energy >= SECOND_WINDOW_SHARE * total);
  return picked.sort((a, b) => a.start - b.start);
}

export function hourRange(w: Window): string {
  const from = Math.floor(w.start / SLOTS_PER_HOUR);
  const to = Math.ceil((w.end + 1) / SLOTS_PER_HOUR);
  return `${from}–${to}`;
}

export function windowsText(windows: Window[]): string {
  return `kl. ${windows.map(hourRange).join(" og ")}`;
}

export function priceText(v: number): string {
  return `${v.toLocaleString("da-DK", { minimumFractionDigits: 2, maximumFractionDigits: 2 })} kr./kWh`;
}

function sum(values: number[]): number {
  return values.reduce((s, v) => s + v, 0);
}

/** Energy-weighted average price over the given windows. */
export function weightedPrice(energy: number[], price: number[], windows: Window[]): number {
  let e = 0;
  let cost = 0;
  for (const w of windows) {
    for (let i = w.start; i <= w.end; i++) {
      e += energy[i];
      cost += energy[i] * price[i];
    }
  }
  return e > 0 ? cost / e : 0;
}

/** Share (0-1) of the day's charging that is covered by PV surplus in the same quarter. */
export function pvChargeShare(day: SampleDay, s: StrategyDaySeries): number {
  const total = sum(s.charge_kwh);
  if (total <= 0) return 0;
  let fromPv = 0;
  s.charge_kwh.forEach((c, i) => {
    fromPv += Math.min(c, Math.max(day.pv_kwh[i] - day.load_kwh[i], 0));
  });
  return fromPv / total;
}

export function dayCaption(day: SampleDay, strategy: string): string {
  const s = day.strategies[strategy];
  if (!s) return "";
  const charged = sum(s.charge_kwh);
  const discharged = sum(s.discharge_kwh);
  const surplus = day.pv_kwh.reduce((acc, pv, i) => acc + Math.max(pv - day.load_kwh[i], 0), 0);

  if (charged < IDLE_DAY_KWH && discharged < IDLE_DAY_KWH) {
    return surplus < IDLE_DAY_KWH
      ? "Batteriet står stille denne dag: der er intet solcelleoverskud at gemme, og " +
          "prisforskellen er for lille til, at det betaler sig at lade fra nettet."
      : "Batteriet står stille denne dag, fordi det allerede er fuldt eller styringen " +
          "vurderer, at det ikke betaler sig.";
  }

  const parts: string[] = [];
  const chargeWindows = mainWindows(s.charge_kwh);
  if (charged >= IDLE_DAY_KWH && chargeWindows.length > 0) {
    const share = pvChargeShare(day, s);
    if (share >= 0.8) {
      parts.push(`Batteriet lader fra solcellerne ${windowsText(chargeWindows)}`);
    } else if (share <= 0.2) {
      const p = weightedPrice(s.charge_kwh, day.price_dkk_kwh, chargeWindows);
      parts.push(
        `Batteriet lader fra nettet ${windowsText(chargeWindows)}, hvor strømmen koster ${priceText(p)},`,
      );
    } else {
      parts.push(`Batteriet lader fra solcellerne og nettet ${windowsText(chargeWindows)}`);
    }
  } else {
    parts.push("Batteriet lader næsten ikke denne dag,");
  }
  const charging = charged >= IDLE_DAY_KWH && chargeWindows.length > 0;

  const dischargeWindows = mainWindows(s.discharge_kwh);
  if (discharged >= IDLE_DAY_KWH && dischargeWindows.length > 0) {
    const p = weightedPrice(s.discharge_kwh, day.price_dkk_kwh, dischargeWindows);
    const verb = charging ? "og bruger strømmen" : "men bruger den gemte strøm";
    parts.push(`${verb} ${windowsText(dischargeWindows)}, hvor prisen er ${priceText(p)}.`);
  } else {
    parts.push("og gemmer strømmen til senere.");
  }
  return parts.join(" ");
}
