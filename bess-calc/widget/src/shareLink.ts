// Shareable result links: the form INPUTS (never results, never contact
// details) are encoded in the URL hash, so reopening the link restores the
// inputs and recalculates against the current engine and catalog.
//
// Format (versioned, URLSearchParams inside the hash, every key "bc_"-prefixed
// so it is recognisable next to whatever the host page puts there):
//   #bc_v=1&bc_pc=8000&bc_kwh=4500&bc_prof=base&bc_bat=auto[&bc_batp=…]
//      [&bc_dso=…][&bc_ev=night][&bc_pv=1&bc_or=S&bc_kwp=6&bc_pvn=auto&bc_pvp=…]
// bc_dso (grid company override) and bc_ev (EV charging pattern, profiles
// with an EV only; absent = "evening") are optional, so links made before
// they existed still decode.
//
// Decoding is deliberately strict and silent: anything malformed, out of
// range, from another version, or not matching the tenant's catalog yields
// null and the widget simply starts with an empty form.

import type { InputValues } from "./components/InputStep";
import { DSOS, mapPostcode } from "./postcode";

export const SHARE_VERSION = "1";

const PROFILES = ["base", "base_ev", "base_hp", "base_ev_hp"] as const;
const ORIENTATIONS = ["S", "SE_SW", "E_W"] as const;
const EV_CHARGING = ["evening", "night"] as const;
const MAX_NAME_LEN = 120;
const MAX_PRICE = 10_000_000;

// The complete set of keys this module ever writes. Anything else in an
// encoded link would be a leak, which the tests pin down.
export const SHARE_KEYS = [
  "bc_v",
  "bc_pc",
  "bc_kwh",
  "bc_prof",
  "bc_bat",
  "bc_batp",
  "bc_dso",
  "bc_ev",
  "bc_pv",
  "bc_or",
  "bc_kwp",
  "bc_pvn",
  "bc_pvp",
] as const;

/** Builds the hash fragment (without leading "#") for the given inputs. */
export function encodeShareHash(values: InputValues): string {
  const p = new URLSearchParams();
  p.set("bc_v", SHARE_VERSION);
  p.set("bc_pc", String(values.postcode));
  p.set("bc_kwh", String(Math.round(values.annualKwh)));
  p.set("bc_prof", values.profile);
  p.set("bc_bat", values.batteryName);
  if (values.batteryName !== "auto" && values.batteryPriceDkk != null) {
    p.set("bc_batp", String(Math.round(values.batteryPriceDkk)));
  }
  if (values.dsoOverride) p.set("bc_dso", values.dsoOverride);
  if (values.profile.includes("ev") && values.evCharging !== "evening") {
    p.set("bc_ev", values.evCharging);
  }
  if (values.hasPv) {
    p.set("bc_pv", "1");
    p.set("bc_or", values.pvOrientation);
    if (values.pvName != null) {
      p.set("bc_pvn", values.pvName);
    } else {
      p.set("bc_kwp", String(values.pvKwp));
    }
    if (values.pvPriceDkk != null) p.set("bc_pvp", String(Math.round(values.pvPriceDkk)));
  }
  return p.toString();
}

/** Full shareable URL: current page without its old hash + our hash. */
export function buildShareUrl(values: InputValues, href: string): string {
  const base = href.split("#")[0];
  return `${base}#${encodeShareHash(values)}`;
}

function intIn(raw: string | null, min: number, max: number): number | null {
  if (raw == null || !/^\d{1,9}$/.test(raw)) return null;
  const n = parseInt(raw, 10);
  return n >= min && n <= max ? n : null;
}

function oneOf<T extends string>(raw: string | null, allowed: readonly T[]): T | null {
  return raw != null && (allowed as readonly string[]).includes(raw) ? (raw as T) : null;
}

function name(raw: string | null): string | null {
  if (raw == null || raw.length === 0 || raw.length > MAX_NAME_LEN) return null;
  return raw;
}

/**
 * Parses a location hash (with or without "#"). Returns null for anything
 * that isn't a complete, valid v1 share hash. Never throws.
 */
export function decodeShareHash(hash: string): InputValues | null {
  try {
    const raw = hash.startsWith("#") ? hash.slice(1) : hash;
    if (!raw.includes("bc_v=")) return null;
    const p = new URLSearchParams(raw);
    if (p.get("bc_v") !== SHARE_VERSION) return null;

    const postcode = intIn(p.get("bc_pc"), 1000, 9999);
    if (postcode == null || !mapPostcode(postcode)) return null;
    const annualKwh = intIn(p.get("bc_kwh"), 1, 99_999);
    const profile = oneOf(p.get("bc_prof"), PROFILES);
    const batteryName = name(p.get("bc_bat"));
    if (annualKwh == null || profile == null || batteryName == null) return null;

    let batteryPriceDkk: number | undefined;
    if (p.has("bc_batp")) {
      if (batteryName === "auto") return null;
      const v = intIn(p.get("bc_batp"), 1, MAX_PRICE);
      if (v == null) return null;
      batteryPriceDkk = v;
    }

    let dsoOverride: string | undefined;
    if (p.has("bc_dso")) {
      const id = p.get("bc_dso");
      if (!DSOS.some((d) => d.id === id)) return null;
      dsoOverride = id as string;
    }
    let evCharging: InputValues["evCharging"] = "evening";
    if (p.has("bc_ev")) {
      const ev = oneOf(p.get("bc_ev"), EV_CHARGING);
      if (ev == null || !profile.includes("ev")) return null;
      evCharging = ev;
    }

    const values: InputValues = {
      postcode,
      ...(dsoOverride ? { dsoOverride } : {}),
      annualKwh,
      profile,
      evCharging,
      hasPv: false,
      pvKwp: 6,
      pvOrientation: "S",
      batteryName,
      batteryPriceDkk,
    };

    const pvFlag = p.get("bc_pv");
    if (pvFlag == null) return values;
    if (pvFlag !== "1") return null;

    const orientation = oneOf(p.get("bc_or"), ORIENTATIONS);
    if (orientation == null) return null;
    values.hasPv = true;
    values.pvOrientation = orientation;

    if (p.has("bc_pvn")) {
      const pvName = name(p.get("bc_pvn"));
      if (pvName == null) return null;
      values.pvName = pvName;
    } else {
      const kwpRaw = p.get("bc_kwp");
      if (kwpRaw == null || !/^\d{1,2}(\.\d{1,2})?$/.test(kwpRaw)) return null;
      const kwp = parseFloat(kwpRaw);
      if (!(kwp > 0 && kwp <= 50)) return null;
      values.pvKwp = kwp;
    }

    if (p.has("bc_pvp")) {
      if (values.pvName === "auto") return null;
      const v = intIn(p.get("bc_pvp"), 1, MAX_PRICE);
      if (v == null) return null;
      values.pvPriceDkk = v;
    }
    return values;
  } catch {
    return null;
  }
}

/**
 * Checks decoded values against the tenant's current catalog (products may
 * have been renamed/removed since the link was made, or the tenant may have
 * switched between catalog and free-form PV). Returns null on mismatch.
 */
export function fitToCatalog(
  values: InputValues,
  catalog: { products: { name: string }[]; pv_products: { name: string }[] },
): InputValues | null {
  if (
    values.batteryName !== "auto" &&
    !catalog.products.some((p) => p.name === values.batteryName)
  ) {
    return null;
  }
  if (!values.hasPv) return values;
  const catalogPv = catalog.pv_products.length > 0;
  if (catalogPv) {
    if (values.pvName == null) return null;
    if (values.pvName !== "auto" && !catalog.pv_products.some((p) => p.name === values.pvName)) {
      return null;
    }
  } else if (values.pvName != null) {
    return null;
  }
  return values;
}
