import { useState } from "react";
import { MONTH_LABELS, MeterDataError, parseMeterCsv, type MeterSummary } from "../meterData";
import "../meterData.css";

interface Props {
  referenceYear: number;
  hasPv: boolean;
  value: MeterSummary | null;
  onChange: (summary: MeterSummary | null) => void;
}

const MONTH_NAMES = [
  "januar", "februar", "marts", "april", "maj", "juni",
  "juli", "august", "september", "oktober", "november", "december",
];

function formatDate(iso: string): string {
  const [y, m, d] = iso.split("-").map(Number);
  return `${d}. ${MONTH_NAMES[m - 1].slice(0, 3)}. ${y}`;
}

function formatKwh(v: number): string {
  return Math.round(v).toLocaleString("da-DK");
}

/** Optional upload of the household's own Eloverblik meter data.
 * The file is read and parsed entirely in the browser. */
export function MeterDataUpload({ referenceYear, hasPv, value, onChange }: Props) {
  const [open, setOpen] = useState(value !== null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function onFile(file: File | undefined): Promise<void> {
    setError(null);
    if (!file) return;
    if (/\.xlsx?$/i.test(file.name)) {
      setError("Excel-filer kan ikke læses direkte. Gem filen som CSV og prøv igen.");
      return;
    }
    if (file.size > 20_000_000) {
      setError("Filen er for stor. Hent timedata for de seneste 12 måneder.");
      return;
    }
    setBusy(true);
    try {
      const text = await file.text();
      onChange(parseMeterCsv(text, referenceYear));
    } catch (err) {
      onChange(null);
      setError(
        err instanceof MeterDataError
          ? err.message
          : "Filen kunne ikke læses. Kontrollér, at det er en CSV-fil fra Eloverblik.",
      );
    } finally {
      setBusy(false);
    }
  }

  if (!open) {
    return (
      <div className="bc-field">
        <button type="button" className="bc-disclosure" onClick={() => setOpen(true)}>
          Brug dit eget forbrug fra Eloverblik (valgfrit) →
        </button>
      </div>
    );
  }

  return (
    <div className="bc-field bc-meter">
      <p className="bc-label">Brug dit eget forbrug fra Eloverblik</p>
      <ol className="bc-meter-howto">
        <li>
          Log ind på <strong>eloverblik.dk</strong> med MitID.
        </li>
        <li>
          Vælg <strong>Måledata</strong> og dit målepunkt.
        </li>
        <li>Vælg de seneste 12 måneder, opløsning “Time”, og download som CSV.</li>
        <li>Vælg filen herunder.</li>
      </ol>
      <p className="bc-hint">
        Filen læses kun i din browser. Kun selve forbruget pr. time sendes til beregningen
        — ikke målepunkt-id, navn eller adresse.
      </p>

      {value === null ? (
        <input
          className="bc-meter-file"
          type="file"
          accept=".csv,.txt,text/csv"
          aria-label="Vælg CSV-fil fra Eloverblik"
          disabled={busy}
          onChange={(e) => void onFile(e.target.files?.[0])}
        />
      ) : (
        <MeterSummaryView summary={value} onRemove={() => onChange(null)} />
      )}

      {busy ? <p className="bc-hint">Læser filen…</p> : null}
      {error ? <p className="bc-error">{error}</p> : null}
      {value && hasPv ? (
        <p className="bc-meter-note">
          Har du allerede solceller, viser Eloverblik kun det, du køber fra nettet. Så kan
          beregningen undervurdere dit egetforbrug og din besparelse.
        </p>
      ) : null}
    </div>
  );
}

function MeterSummaryView({ summary, onRemove }: { summary: MeterSummary; onRemove: () => void }) {
  return (
    <div className="bc-meter-summary">
      <dl className="bc-meter-facts">
        <div>
          <dt>Periode</dt>
          <dd>
            {formatDate(summary.periodStart)} – {formatDate(summary.periodEnd)}
          </dd>
        </div>
        <div>
          <dt>Forbrug</dt>
          <dd>{formatKwh(summary.totalKwh)} kWh/år</dd>
        </div>
        <div>
          <dt>Manglende timer</dt>
          <dd>{Math.round(summary.missingHours).toLocaleString("da-DK")}</dd>
        </div>
      </dl>
      <MonthlySparkline monthlyKwh={summary.monthlyKwh} />
      {summary.warnings.map((w) => (
        <p key={w} className="bc-meter-warning">
          {w}
        </p>
      ))}
      <p className="bc-hint">
        Dit eget forbrug erstatter husstandstype og årsforbrug i beregningen.
      </p>
      <button type="button" className="bc-disclosure" onClick={onRemove}>
        Fjern fil og brug standardprofil
      </button>
    </div>
  );
}

/** Tiny monthly bar chart (one series, brand color, native hover titles). */
function MonthlySparkline({ monthlyKwh }: { monthlyKwh: number[] }) {
  const max = Math.max(...monthlyKwh, 1);
  const barW = 14;
  const gap = 2;
  const h = 36;
  const width = monthlyKwh.length * (barW + gap) - gap;
  const label = monthlyKwh
    .map((v, i) => `${MONTH_NAMES[i]}: ${formatKwh(v)} kWh`)
    .join(", ");
  return (
    <figure className="bc-meter-spark">
      <svg
        width={width}
        height={h + 14}
        viewBox={`0 0 ${width} ${h + 14}`}
        role="img"
        aria-label={`Forbrug pr. måned: ${label}`}
      >
        {monthlyKwh.map((v, i) => {
          const bh = Math.max(2, (v / max) * h);
          const x = i * (barW + gap);
          return (
            <g key={i}>
              <title>{`${MONTH_NAMES[i]}: ${formatKwh(v)} kWh`}</title>
              <rect
                className="bc-meter-bar"
                x={x}
                y={h - bh}
                width={barW}
                height={bh}
                rx={3}
              />
              <text className="bc-meter-month" x={x + barW / 2} y={h + 11} textAnchor="middle">
                {MONTH_LABELS[i]}
              </text>
            </g>
          );
        })}
      </svg>
      <figcaption className="bc-hint">Forbrug pr. måned</figcaption>
    </figure>
  );
}
