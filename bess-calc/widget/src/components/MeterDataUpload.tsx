import { useState } from "react";
import { num } from "../format";
import { useT, type Dict } from "../i18n";
import { MeterDataError, parseMeterCsv, type MeterSummary } from "../meterData";
import "../meterData.css";

interface Props {
  referenceYear: number;
  hasPv: boolean;
  value: MeterSummary | null;
  onChange: (summary: MeterSummary | null) => void;
}

type MeterTexts = Dict["meter"];

function formatDate(tm: MeterTexts, iso: string): string {
  const [y, m, d] = iso.split("-").map(Number);
  return tm.date(d, tm.monthNames[m - 1], y);
}

function formatKwh(v: number): string {
  return num(Math.round(v));
}

/** Optional upload of the household's own Eloverblik meter data.
 * The file is read and parsed entirely in the browser. */
export function MeterDataUpload({ referenceYear, hasPv, value, onChange }: Props) {
  const t = useT();
  const tm = t.meter;
  const [open, setOpen] = useState(value !== null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function onFile(file: File | undefined): Promise<void> {
    setError(null);
    if (!file) return;
    if (/\.xlsx?$/i.test(file.name)) {
      setError(tm.excel);
      return;
    }
    if (file.size > 20_000_000) {
      setError(tm.tooLarge);
      return;
    }
    setBusy(true);
    try {
      const text = await file.text();
      onChange(parseMeterCsv(text, referenceYear, t));
    } catch (err) {
      onChange(null);
      setError(
        err instanceof MeterDataError ? err.message : tm.readError,
      );
    } finally {
      setBusy(false);
    }
  }

  if (!open) {
    return (
      <div className="bc-field">
        <button type="button" className="bc-disclosure" onClick={() => setOpen(true)}>
          {tm.open}
        </button>
      </div>
    );
  }

  return (
    <div className="bc-field bc-meter">
      <p className="bc-label">{tm.title}</p>
      <ol className="bc-meter-howto">
        {tm.steps.map(([before, strong, after]) => (
          <li key={before}>
            {before}
            {strong ? <strong>{strong}</strong> : null}
            {after}
          </li>
        ))}
      </ol>
      <p className="bc-hint">{tm.privacy}</p>

      {value === null ? (
        <input
          className="bc-meter-file"
          type="file"
          accept=".csv,.txt,text/csv"
          aria-label={tm.fileLabel}
          disabled={busy}
          onChange={(e) => void onFile(e.target.files?.[0])}
        />
      ) : (
        <MeterSummaryView tm={tm} summary={value} onRemove={() => onChange(null)} />
      )}

      {busy ? <p className="bc-hint">{tm.reading}</p> : null}
      {error ? <p className="bc-error">{error}</p> : null}
      {value && hasPv ? (
        <p className="bc-meter-note">{tm.pvNote}</p>
      ) : null}
    </div>
  );
}

function MeterSummaryView({
  tm,
  summary,
  onRemove,
}: {
  tm: MeterTexts;
  summary: MeterSummary;
  onRemove: () => void;
}) {
  return (
    <div className="bc-meter-summary">
      <dl className="bc-meter-facts">
        <div>
          <dt>{tm.period}</dt>
          <dd>
            {formatDate(tm, summary.periodStart)} – {formatDate(tm, summary.periodEnd)}
          </dd>
        </div>
        <div>
          <dt>{tm.consumption}</dt>
          <dd>{tm.kwhPerYear(formatKwh(summary.totalKwh))}</dd>
        </div>
        <div>
          <dt>{tm.missingHours}</dt>
          <dd>{num(Math.round(summary.missingHours))}</dd>
        </div>
      </dl>
      <MonthlySparkline tm={tm} monthlyKwh={summary.monthlyKwh} />
      {summary.warnings.map((w) => (
        <p key={w} className="bc-meter-warning">
          {w}
        </p>
      ))}
      <p className="bc-hint">{tm.replaces}</p>
      <button type="button" className="bc-disclosure" onClick={onRemove}>
        {tm.remove}
      </button>
    </div>
  );
}

/** Tiny monthly bar chart (one series, brand color, native hover titles). */
function MonthlySparkline({ tm, monthlyKwh }: { tm: MeterTexts; monthlyKwh: number[] }) {
  const max = Math.max(...monthlyKwh, 1);
  const barW = 14;
  const gap = 2;
  const h = 36;
  const width = monthlyKwh.length * (barW + gap) - gap;
  const label = monthlyKwh
    .map((v, i) => `${tm.monthNames[i]}: ${formatKwh(v)} kWh`)
    .join(", ");
  return (
    <figure className="bc-meter-spark">
      <svg
        width={width}
        height={h + 14}
        viewBox={`0 0 ${width} ${h + 14}`}
        role="img"
        aria-label={tm.monthlyAria(label)}
      >
        {monthlyKwh.map((v, i) => {
          const bh = Math.max(2, (v / max) * h);
          const x = i * (barW + gap);
          return (
            <g key={i}>
              <title>{`${tm.monthNames[i]}: ${formatKwh(v)} kWh`}</title>
              <rect
                className="bc-meter-bar"
                x={x}
                y={h - bh}
                width={barW}
                height={bh}
                rx={3}
              />
              <text className="bc-meter-month" x={x + barW / 2} y={h + 11} textAnchor="middle">
                {tm.monthLabels[i]}
              </text>
            </g>
          );
        })}
      </svg>
      <figcaption className="bc-hint">{tm.monthlyCaption}</figcaption>
    </figure>
  );
}
