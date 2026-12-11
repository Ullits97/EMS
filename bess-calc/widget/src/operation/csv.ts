// Danish CSV of one strategy's 15-min series (client-side only): semicolon
// separator, decimal comma, CRLF, UTF-8 with BOM so Excel shows æ/ø/å.
import { localParts, type OperationData, type StrategyData } from "./data";

const pad = (v: number) => String(v).padStart(2, "0");

/** Decimal comma, fixed decimals, no thousands separator (machine-readable). */
export function csvNumber(v: number, decimals: number): string {
  const s = (Math.abs(v) < 0.5 * 10 ** -decimals ? 0 : v).toFixed(decimals);
  return s.replace(".", ",");
}

export const CSV_HEADER = [
  "Tidspunkt (dansk tid)",
  "UTC-forskydning",
  "Solceller (kWh)",
  "Forbrug (kWh)",
  "Opladning fra solceller (kWh)",
  "Opladning fra nettet (kWh)",
  "Afladning (kWh)",
  "Batteriindhold (kWh)",
  "Ladetilstand (%)",
  "Køb fra nettet (kWh)",
  "Salg til nettet (kWh)",
  "Købspris (kr./kWh)",
  "Salgspris (kr./kWh)",
];

export function buildCsv(data: OperationData, s: StrategyData): string {
  const stepMs = data.stepHours * 3_600_000;
  const pct = 100 / data.capacityKwh;
  const lines: string[] = [CSV_HEADER.join(";")];
  for (let t = 0; t < data.n; t++) {
    const l = localParts(data.startMs + t * stepMs);
    const time = `${l.year}-${pad(l.month + 1)}-${pad(l.date)} ${pad(l.hour)}:${pad(l.minute)}`;
    lines.push(
      [
        time,
        l.offset === 120 ? "+02:00" : "+01:00",
        csvNumber(data.pv[t], 3),
        csvNumber(data.load[t], 3),
        csvNumber(s.chargePv[t], 3),
        csvNumber(s.chargeGrid[t], 3),
        csvNumber(s.discharge[t], 3),
        csvNumber(s.soc[t], 3),
        csvNumber(s.soc[t] * pct, 1),
        csvNumber(s.imp[t], 3),
        csvNumber(s.exp[t], 3),
        csvNumber(data.buy[t], 4),
        csvNumber(data.sell[t], 4),
      ].join(";"),
    );
  }
  return "﻿" + lines.join("\r\n") + "\r\n";
}

export function csvFileName(s: StrategyData, year: number): string {
  const slug = { self_consumption: "selvforbrug", price_optimized: "prisoptimeret", optimal: "optimal" }[
    s.key
  ];
  return `batteridrift-${year}-${slug}.csv`;
}

/** Hands the CSV to the browser as a download (no server round trip). */
export function downloadCsv(text: string, fileName: string): void {
  const blob = new Blob([text], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = fileName;
  a.style.display = "none";
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
