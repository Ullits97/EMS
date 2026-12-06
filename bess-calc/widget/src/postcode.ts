// Postnummer -> (price area, grid company) lookup over the bundled dataset in
// data/postcodes.json. The dataset is UNVERIFIED (TODO verify against Green
// Power Denmark / Energinet DSO area data); regenerate it with
// scripts/build_postcodes.py.

import rawData from "./data/postcodes.json";

export type PriceArea = "DK1" | "DK2";
export type TariffDso = "n1" | "radius" | "cerius";

export interface DsoInfo {
  id: string;
  name: string;
  tariff: TariffDso | null;
}

export interface PostcodeInfo {
  postcode: number;
  town: string;
  price_area: PriceArea;
  dso: DsoInfo;
}

export interface SiteMapping {
  price_area: PriceArea;
  dso: TariffDso;
  dsoName: string;
  tariffName: string;
  approximated: boolean;
  label: string;
  note: string | null;
}

type Entry = [string, PriceArea, string];

interface PostcodeData {
  dsos: Record<string, { name: string; tariff: TariffDso | null }>;
  ranges: [number, number, string, PriceArea, string][];
  postcodes: Record<string, Entry>;
  _meta: { approximation_by_price_area: Record<PriceArea, TariffDso> };
}

const data = rawData as unknown as PostcodeData;

export const DSOS: DsoInfo[] = Object.entries(data.dsos)
  .map(([id, d]) => ({ id, name: d.name, tariff: d.tariff }))
  .sort((a, b) => a.name.localeCompare(b.name, "da"));

function dsoInfo(id: string): DsoInfo {
  const d = data.dsos[id];
  if (!d) throw new Error(`Unknown DSO id in postcode data: ${id}`);
  return { id, name: d.name, tariff: d.tariff };
}

export function lookupPostcode(postcode: number): PostcodeInfo | null {
  if (!Number.isInteger(postcode)) return null;
  const entry = data.postcodes[String(postcode)];
  if (entry) {
    const [town, price_area, dso] = entry;
    return { postcode, town, price_area, dso: dsoInfo(dso) };
  }
  for (const [lo, hi, town, price_area, dso] of data.ranges) {
    if (postcode >= lo && postcode <= hi) {
      return { postcode, town, price_area, dso: dsoInfo(dso) };
    }
  }
  return null;
}

export function approximationTariff(priceArea: PriceArea): TariffDso {
  return data._meta.approximation_by_price_area[priceArea];
}

export function resolveSite(postcode: number, dsoOverride?: string | null): SiteMapping | null {
  const info = lookupPostcode(postcode);
  if (!info) return null;
  const dso = dsoOverride && data.dsos[dsoOverride] ? dsoInfo(dsoOverride) : info.dso;
  const tariff = dso.tariff ?? approximationTariff(info.price_area);
  const tariffName = data.dsos[tariff].name;
  const approximated = dso.tariff === null;
  return {
    price_area: info.price_area,
    dso: tariff,
    dsoName: dso.name,
    tariffName,
    approximated,
    label: `${info.town} · ${info.price_area} · ${dso.name}`,
    note: approximated
      ? `Dit netselskab (${dso.name}) er ikke med i beregneren endnu – vi bruger ` +
        `tarifferne for ${tariffName} som tilnærmelse.`
      : null,
  };
}

export function mapPostcode(postcode: number): SiteMapping | null {
  return resolveSite(postcode);
}
