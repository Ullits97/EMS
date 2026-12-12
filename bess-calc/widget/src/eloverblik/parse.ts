// Parses the Eloverblik "Måledata" export (CSV or Meterdata.xlsx) into readings
// per metering point. Format (docs/eloverblik.md): columns MålepunktsID;Fra_dato;
// Til_dato;Mængde;Måleenhed;Kvalitet;Type, semicolon separated, decimal comma,
// Danish wall-clock time "DD-MM-YYYY HH:MM:SS" (the 02:00 hour is repeated on the
// autumn DST day). The English UI's headers (Metering_point_ID;From_date;…) and
// common variations (comma/tab separator, decimal point, ISO dates) are accepted.

import { fromWallClock, type WallClock } from "./calendar";
import { type Cell, isZip, readXlsxRows } from "./xlsx";

export interface Reading {
  startMs: number; // UTC
  kwh: number | null; // null: missing (empty amount or quality "Mangler")
  estimated: boolean;
}

export interface MeterPoint {
  id: string;
  readings: Reading[]; // ascending start
}

export interface ParsedFile {
  points: MeterPoint[];
  format: "csv" | "xlsx";
}

export class EloverblikError extends Error {}

type Column = "id" | "from" | "to" | "amount" | "unit" | "quality";

function normalizeHeader(h: string): string {
  return h
    .toLowerCase()
    .replace(/æ/g, "ae")
    .replace(/ø/g, "o")
    .normalize("NFD")
    .replace(/[̀-ͯ]/g, "")
    .replace(/[^a-z]/g, "");
}

const HEADER_NAMES: Record<string, Column> = {
  malepunktsid: "id",
  malepunktid: "id",
  meteringpointid: "id",
  meteringpoint: "id",
  fradato: "from",
  fromdate: "from",
  tildato: "to",
  todate: "to",
  maengde: "amount",
  volume: "amount",
  quantity: "amount",
  forbrug: "amount",
  maleenhed: "unit",
  measuringunit: "unit",
  unit: "unit",
  kvalitet: "quality",
  quality: "quality",
};

function mapHeader(cells: Cell[]): Partial<Record<Column, number>> | null {
  const map: Partial<Record<Column, number>> = {};
  cells.forEach((c, i) => {
    const key = HEADER_NAMES[normalizeHeader(String(c ?? ""))];
    if (key && map[key] === undefined) map[key] = i;
  });
  return map.from !== undefined && map.amount !== undefined ? map : null;
}

/** "1.234,5" / "0,42" / "0.42" / 0.42 -> number; "" -> null. */
export function parseAmount(v: Cell): number | null {
  if (typeof v === "number") return Number.isFinite(v) ? v : null;
  if (v === null) return null;
  let s = v.replace(/[\s ']/g, "");
  if (!s) return null;
  if (s.includes(",") && s.includes(".")) s = s.replace(/\./g, "").replace(",", ".");
  else s = s.replace(",", ".");
  const n = Number(s);
  return Number.isFinite(n) ? n : null;
}

type ParsedTime = { wall: WallClock } | { utc: number };

/** "DD-MM-YYYY HH:MM[:SS]", "DD.MM.YYYY …", ISO, or an Excel serial number. */
export function parseTime(v: Cell): ParsedTime | null {
  if (typeof v === "number") {
    // Excel serial: days since 1899-12-30, wall-clock time without a zone.
    const ms = Math.round((v * 86_400_000) / 60_000) * 60_000 + Date.UTC(1899, 11, 30);
    const t = new Date(ms);
    return {
      wall: { y: t.getUTCFullYear(), m: t.getUTCMonth() + 1, d: t.getUTCDate(), h: t.getUTCHours(), mi: t.getUTCMinutes() },
    };
  }
  if (v === null) return null;
  const s = v.trim().replace(/^"|"$/g, "");
  let m = /^(\d{1,2})[-./](\d{1,2})[-./](\d{4})(?:[ T]+(\d{1,2})[:.](\d{2})(?:[:.]\d{2})?)?$/.exec(s);
  if (m) {
    return { wall: { y: +m[3], m: +m[2], d: +m[1], h: m[4] ? +m[4] : 0, mi: m[5] ? +m[5] : 0 } };
  }
  m = /^(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{2}):(\d{2})(?::\d{2}(?:\.\d+)?)?)?(Z|[+-]\d{2}:?\d{2})?$/.exec(s);
  if (m) {
    const wall = { y: +m[1], m: +m[2], d: +m[3], h: m[4] ? +m[4] : 0, mi: m[5] ? +m[5] : 0 };
    if (!m[6]) return { wall };
    const naive = Date.UTC(wall.y, wall.m - 1, wall.d, wall.h, wall.mi);
    if (m[6] === "Z") return { utc: naive };
    const sign = m[6][0] === "-" ? -1 : 1;
    const off = m[6].slice(1).replace(":", "");
    return { utc: naive - sign * (+off.slice(0, 2) * 60 + +off.slice(2)) * 60_000 };
  }
  return null;
}

function splitCsvLine(line: string, sep: string): string[] {
  const out: string[] = [];
  let cur = "";
  let quoted = false;
  for (let i = 0; i < line.length; i++) {
    const ch = line[i];
    if (quoted) {
      if (ch === '"' && line[i + 1] === '"') {
        cur += '"';
        i++;
      } else if (ch === '"') quoted = false;
      else cur += ch;
    } else if (ch === '"') quoted = true;
    else if (ch === sep) {
      out.push(cur);
      cur = "";
    } else cur += ch;
  }
  out.push(cur);
  return out;
}

/** UTF-8 (with or without BOM); falls back to Windows-1252 for older exports. */
export function decodeText(bytes: Uint8Array): string {
  const utf8 = new TextDecoder("utf-8").decode(bytes);
  const text = utf8.includes("�") ? new TextDecoder("windows-1252").decode(bytes) : utf8;
  return text.replace(/^﻿/, "");
}

export function csvRows(text: string): Cell[][] {
  const lines = text.split(/\r?\n/).filter((l) => l.trim() !== "");
  if (!lines.length) return [];
  const head = lines[0];
  const counts = [";", "\t", ","].map((c) => [c, head.split(c).length - 1] as const);
  const sep = counts.reduce((a, b) => (b[1] > a[1] ? b : a))[0];
  return lines.map((l) => splitCsvLine(l, sep));
}

const MISSING_QUALITY = /mangler|not available|missing|ufuldst|incomplete/i;
const ESTIMATED_QUALITY = /estim/i;

/** Readings per metering point from table rows (header row first). */
export function rowsToPoints(rows: Cell[][]): MeterPoint[] {
  const headerAt = rows.findIndex((r) => mapHeader(r) !== null);
  if (headerAt < 0) {
    throw new EloverblikError(
      "Filen ligner ikke en måledata-fil fra Eloverblik (kolonnerne “Fra_dato” og “Mængde” mangler).",
    );
  }
  const col = mapHeader(rows[headerAt])!;
  const byPoint = new Map<string, { readings: Reading[]; seen: Map<string, number> }>();
  let units = new Set<string>();
  for (const row of rows.slice(headerAt + 1)) {
    const t = parseTime(row[col.from!] ?? null);
    if (!t) continue; // repeated header on a new sheet, blank or summary line
    const id = col.id === undefined ? "Målepunkt" : String(row[col.id] ?? "").replace(/[\s'"]/g, "") || "Målepunkt";
    let entry = byPoint.get(id);
    if (!entry) byPoint.set(id, (entry = { readings: [], seen: new Map() }));
    let startMs: number;
    if ("utc" in t) startMs = t.utc;
    else {
      // The repeated autumn hour: the second occurrence is the CET one.
      const key = `${t.wall.y}-${t.wall.m}-${t.wall.d} ${t.wall.h}:${t.wall.mi}`;
      const n = entry.seen.get(key) ?? 0;
      entry.seen.set(key, n + 1);
      startMs = fromWallClock(t.wall, n > 0);
    }
    const quality = col.quality === undefined ? "" : String(row[col.quality] ?? "");
    const unit = col.unit === undefined ? "" : String(row[col.unit] ?? "").trim();
    if (unit) units.add(unit.toUpperCase());
    const amount = parseAmount(row[col.amount!] ?? null);
    entry.readings.push({
      startMs,
      kwh: MISSING_QUALITY.test(quality) ? null : amount,
      estimated: ESTIMATED_QUALITY.test(quality),
    });
  }
  units = new Set([...units].map((u) => u.replace(/[^A-Z]/g, "")));
  const bad = [...units].filter((u) => u !== "KWH");
  if (bad.length) {
    throw new EloverblikError(
      `Filen har enheden ${bad.join(", ")} — beregneren kan kun bruge kWh. Hent måledata (forbrug) i kWh.`,
    );
  }
  const points = [...byPoint].map(([id, e]) => ({
    id,
    readings: e.readings.sort((a, b) => a.startMs - b.startMs),
  }));
  if (!points.some((p) => p.readings.length)) {
    throw new EloverblikError("Filen indeholder ingen måleværdier.");
  }
  return points;
}

export async function parseMeterFile(bytes: Uint8Array): Promise<ParsedFile> {
  if (isZip(bytes)) return { points: rowsToPoints(await readXlsxRows(bytes)), format: "xlsx" };
  return { points: rowsToPoints(csvRows(decodeText(bytes))), format: "csv" };
}
