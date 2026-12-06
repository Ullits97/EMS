import type { PriceUncertaintyInterval } from "../types";
import { dkk, years } from "../format";
import "../insights.css";

/** Payback span across the price/tariff/tax cases ("Med prisusikkerhed: X–Y år"). */
export function paybackUncertaintyText(pu: PriceUncertaintyInterval, lifetime: number): string {
  const { payback_years_low: low, payback_years_high: high } = pu;
  if (low == null) return `tjener sig ikke hjem inden for ${lifetime} år`;
  if (high == null) return `${years(low)} år til mere end ${lifetime} år`;
  if (Math.abs(high - low) < 0.3) return `ca. ${years(low)} år`;
  return `${years(low)}–${years(high)} år`;
}

export function npvUncertaintyText(pu: PriceUncertaintyInterval): string {
  return `${dkk(pu.npv_dkk_low)} til ${dkk(pu.npv_dkk_high)}`;
}

interface Props {
  interval: PriceUncertaintyInterval | null | undefined;
  kind: "payback" | "npv";
  lifetime: number;
}

/** Small line under a headline figure; renders nothing without a sensitivity block. */
export function PriceUncertaintyNote({ interval, kind, lifetime }: Props) {
  if (!interval) return null;
  const text =
    kind === "payback" ? paybackUncertaintyText(interval, lifetime) : npvUncertaintyText(interval);
  return (
    <span className="bc-stat-note">
      Med prisusikkerhed: <strong>{text}</strong>{" "}
      <a
        className="bc-stat-note-link"
        href="#bc-foelsomhed"
        onClick={() => {
          const el = document.getElementById("bc-foelsomhed");
          if (el instanceof HTMLDetailsElement) el.open = true;
        }}
      >
        Hvorfor?
      </a>
    </span>
  );
}
