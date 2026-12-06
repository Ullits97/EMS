import type { PriceUncertaintyInterval } from "../types";
import { dkk, years } from "../format";
import { useT, type Dict } from "../i18n";
import "../insights.css";

/** Payback span across the price/tariff/tax cases ("Med prisusikkerhed: X–Y år"). */
export function paybackUncertaintyText(
  pu: PriceUncertaintyInterval,
  lifetime: number,
  t: Dict,
): string {
  const { payback_years_low: low, payback_years_high: high } = pu;
  if (low == null) return t.puNeverWithin(lifetime);
  if (high == null) return t.puToMoreThan(years(low), lifetime);
  if (Math.abs(high - low) < 0.3) return `${t.approx} ${years(low)} ${t.yearsUnit}`;
  return `${years(low)}–${years(high)} ${t.yearsUnit}`;
}

export function npvUncertaintyText(pu: PriceUncertaintyInterval, t: Dict): string {
  return t.puNpvRange(dkk(pu.npv_dkk_low), dkk(pu.npv_dkk_high));
}

interface Props {
  interval: PriceUncertaintyInterval | null | undefined;
  kind: "payback" | "npv";
  lifetime: number;
}

/** Small line under a headline figure; renders nothing without a sensitivity block. */
export function PriceUncertaintyNote({ interval, kind, lifetime }: Props) {
  const t = useT();
  if (!interval) return null;
  const text =
    kind === "payback"
      ? paybackUncertaintyText(interval, lifetime, t)
      : npvUncertaintyText(interval, t);
  return (
    <span className="bc-stat-note">
      {t.puWith} <strong>{text}</strong>{" "}
      <a
        className="bc-stat-note-link"
        href="#bc-foelsomhed"
        onClick={() => {
          const el = document.getElementById("bc-foelsomhed");
          if (el instanceof HTMLDetailsElement) el.open = true;
        }}
      >
        {t.puWhy}
      </a>
    </span>
  );
}
