// Optional "Brug dit eget forbrug fra Eloverblik" upload in Overblik. The file is
// parsed entirely in the browser (eloverblik/*.ts); only the aligned hourly or
// quarter-hourly values (no metering point id, no address) go into the request.

import { useEffect, useState } from "react";
import { num } from "../format";
import {
  type CustomLoad,
  type PointInfo,
  type PointRole,
  buildCustomLoad,
  defaultRoles,
  describePoints,
} from "../eloverblik/align";
import { fmtDate } from "../eloverblik/calendar";
import { EloverblikError, type MeterPoint, parseMeterFile } from "../eloverblik/parse";
import { type CustomLoadFields, customLoadFields, pvHandling } from "../eloverblik/request";
import type { PvChoice } from "./PvOwnershipRadios";
import "../eloverblik/eloverblik.css";

const MAX_FILE_BYTES = 30 * 1024 * 1024;

interface Props {
  pvChoice: PvChoice;
  onChange: (fields: CustomLoadFields | null, annualKwh: number | null) => void;
}

interface Loaded {
  fileName: string;
  points: MeterPoint[];
  infos: PointInfo[];
  roles: Record<string, PointRole>;
  load: CustomLoad | null;
  error: string | null;
}

const ROLE_LABELS: Record<PointRole, string> = {
  consumption: "Forbrug (købt fra nettet)",
  export: "Solgt til nettet (overskud fra solceller)",
  ignore: "Brug ikke",
};

const kwh = (v: number) => `${Math.round(v).toLocaleString("da-DK")} kWh`;

function errorText(err: unknown): string {
  if (err instanceof EloverblikError) return err.message;
  return "Filen kunne ikke læses. Vælg CSV- eller Excel-filen med måledata fra Eloverblik.";
}

function build(points: MeterPoint[], roles: Record<string, PointRole>): Pick<Loaded, "load" | "error"> {
  try {
    return { load: buildCustomLoad(points, roles), error: null };
  } catch (err) {
    return { load: null, error: errorText(err) };
  }
}

export function EloverblikUpload({ pvChoice, onChange }: Props) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [fileError, setFileError] = useState<string | null>(null);
  const [loaded, setLoaded] = useState<Loaded | null>(null);
  const [drag, setDrag] = useState(false);
  const [pvAllPeriod, setPvAllPeriod] = useState(true);

  const load = loaded?.load ?? null;
  const handling = load ? pvHandling(load, pvChoice, pvAllPeriod) : null;

  useEffect(() => {
    if (load && handling) onChange(customLoadFields(load, handling), load.summary.annualKwh);
    else onChange(null, null);
  }, [load, handling, onChange]);

  async function readFile(file: File): Promise<void> {
    setFileError(null);
    setLoaded(null);
    if (file.size > MAX_FILE_BYTES) {
      setFileError("Filen er for stor. Hent højst 12 måneder for ét eller to målepunkter.");
      return;
    }
    setBusy(true);
    try {
      const { points } = await parseMeterFile(new Uint8Array(await file.arrayBuffer()));
      const infos = describePoints(points);
      const roles = defaultRoles(infos);
      setLoaded({ fileName: file.name, points, infos, roles, ...build(points, roles) });
    } catch (err) {
      setFileError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  function setRole(id: string, role: PointRole): void {
    if (!loaded) return;
    const roles = { ...loaded.roles, [id]: role };
    setLoaded({ ...loaded, roles, ...build(loaded.points, roles) });
  }

  function clear(): void {
    setLoaded(null);
    setFileError(null);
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
    <section className="bc-field bc-elo" aria-labelledby="bc-elo-title">
      <div className="bc-elo-head">
        <span id="bc-elo-title" className="bc-label">
          Brug dit eget forbrug fra Eloverblik
        </span>
        <button
          type="button"
          className="bc-disclosure"
          onClick={() => {
            clear();
            setOpen(false);
          }}
        >
          Brug standardforbrug
        </button>
      </div>
      <p className="bc-hint">
        Beregningen kan bruge dit faktiske forbrug time for time i stedet for et standardforbrug.
      </p>

      <details className="bc-elo-steps" open={!loaded}>
        <summary>Sådan henter du filen</summary>
        <ol>
          <li>
            Gå til <strong>eloverblik.dk</strong> og log ind med MitID.
          </li>
          <li>
            Sæt flueben i boksen længst til højre ved din adresse (målepunktet). Har du solceller,
            så sæt også flueben ved <strong>produktionsmålepunktet</strong> (det måler strøm, du
            sælger til nettet).
          </li>
          <li>
            Klik <strong>Hent data</strong> og vælg <strong>Måledata = forbrug</strong>.
          </li>
          <li>
            Vælg perioden for de seneste 12 måneder og tidsopløsning <strong>Time</strong> (eller
            Kvarter).
          </li>
          <li>
            Vælg filformat <strong>CSV</strong> og klik <strong>Download</strong>. Excel-filen
            (Meterdata.xlsx) kan også bruges.
          </li>
          <li>Træk filen herind, eller klik “Vælg fil”.</li>
        </ol>
      </details>

      <div
        className={`bc-elo-drop${drag ? " is-drag" : ""}`}
        onDragOver={(e) => {
          e.preventDefault();
          setDrag(true);
        }}
        onDragLeave={() => setDrag(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDrag(false);
          const file = e.dataTransfer.files?.[0];
          if (file) void readFile(file);
        }}
      >
        <input
          id="bc-elo-file"
          className="bc-elo-input"
          type="file"
          accept=".csv,.xlsx,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
          onChange={(e) => {
            const file = e.target.files?.[0];
            if (file) void readFile(file);
            e.target.value = "";
          }}
        />
        <label htmlFor="bc-elo-file" className="bc-elo-pick">
          Vælg fil
        </label>
        <span className="bc-elo-drop-text">eller træk filen herind (CSV eller Excel)</span>
      </div>
      <p className="bc-hint">
        Filen læses kun i din browser. Kun de målte værdier – uden målepunktsnummer og adresse –
        bruges i beregningen, og de gemmes ikke.
      </p>

      {busy ? (
        <p className="bc-hint" role="status">
          Læser filen…
        </p>
      ) : null}
      {fileError ? (
        <p className="bc-error" role="alert">
          {fileError}
        </p>
      ) : null}

      {loaded ? (
        <div className="bc-elo-result">
          <div className="bc-elo-file">
            <span>
              Fil: <strong>{loaded.fileName}</strong>
            </span>
            <button type="button" className="bc-disclosure" onClick={clear}>
              Fjern fil
            </button>
          </div>

          {loaded.infos.length > 1 ? (
            <div className="bc-elo-points">
              <p className="bc-hint">
                Filen har {loaded.infos.length} målepunkter. Vælg, hvad hvert målepunkt måler:
              </p>
              {loaded.infos.map((info) => (
                <div key={info.id} className="bc-elo-point">
                  <label className="bc-label" htmlFor={`bc-elo-role-${info.id}`}>
                    Målepunkt {info.label} · {kwh(info.totalKwh)} i filen
                  </label>
                  <select
                    id={`bc-elo-role-${info.id}`}
                    className="bc-input"
                    value={loaded.roles[info.id]}
                    onChange={(e) => setRole(info.id, e.target.value as PointRole)}
                  >
                    {(Object.keys(ROLE_LABELS) as PointRole[]).map((r) => (
                      <option key={r} value={r}>
                        {ROLE_LABELS[r]}
                      </option>
                    ))}
                  </select>
                </div>
              ))}
            </div>
          ) : null}

          {loaded.error ? (
            <p className="bc-error" role="alert">
              {loaded.error}
            </p>
          ) : null}

          {load && handling ? (
            <>
              <LoadSummaryView load={load} />
              <PvNotes
                handling={handling}
                netLikely={load.summary.netLikely}
                pvChoice={pvChoice}
                pvAllPeriod={pvAllPeriod}
                onPvAllPeriod={setPvAllPeriod}
              />
            </>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}

function LoadSummaryView({ load }: { load: CustomLoad }) {
  const s = load.summary;
  const gaps =
    s.filledHours === 0
      ? "Ingen"
      : `${num(s.filledHours, 0)} timer udfyldt` +
        (s.missingDays ? ` (heraf ${s.missingDays} ${s.missingDays === 1 ? "dag" : "dage"} uden data)` : "");
  return (
    <div className="bc-elo-summary" data-testid="bc-elo-summary">
      <dl className="bc-elo-facts">
        <dt>Periode</dt>
        <dd>
          {fmtDate(s.periodFrom)}–{fmtDate(s.periodTo)} ({s.days} dage)
        </dd>
        <dt>Årsforbrug</dt>
        <dd data-testid="bc-elo-annual">{kwh(s.annualKwh)} købt fra nettet</dd>
        {s.annualExportKwh !== null ? (
          <>
            <dt>Solgt til nettet</dt>
            <dd>{kwh(s.annualExportKwh)}</dd>
          </>
        ) : null}
        <dt>Højeste forbrug</dt>
        <dd>
          {num(s.peakKw, 1)} kW ({load.resolutionMinutes === 60 ? "timeværdi" : "kvartersværdi"})
        </dd>
        <dt>Opløsning</dt>
        <dd>{load.resolutionMinutes === 60 ? "Time" : "Kvarter"}</dd>
        <dt>Huller</dt>
        <dd>{gaps}</dd>
        {s.estimatedHours > 0 ? (
          <>
            <dt>Estimerede værdier</dt>
            <dd>{num(s.estimatedHours, 0)} timer (fra netselskabet)</dd>
          </>
        ) : null}
      </dl>
      <DailyProfile avgByHour={s.avgByHour} />
      <p className="bc-hint">
        Data er lagt på beregningens referenceår med samme ugedage (mandag på mandag), og huller er
        udfyldt med samme tidspunkt i en nærliggende uge.
      </p>
    </div>
  );
}

function PvNotes(props: {
  handling: ReturnType<typeof pvHandling>;
  netLikely: boolean;
  pvChoice: PvChoice;
  pvAllPeriod: boolean;
  onPvAllPeriod: (v: boolean) => void;
}) {
  const { handling, netLikely, pvChoice, pvAllPeriod, onPvAllPeriod } = props;
  if (handling === "export_ignored" || (pvChoice !== "existing" && netLikely)) {
    return (
      <p className="bc-elo-warning" role="note">
        Dit forbrug ser ud til at være målt efter egne solceller (næsten intet køb midt på dagen
        om sommeren
        {handling === "export_ignored" ? ", og filen har et målepunkt for salg til nettet" : ""}).
        Har du solceller, så vælg “Ja, jeg har solceller” under Solceller herunder.
        {handling === "export_ignored" ? " Indtil da bruges salget til nettet ikke." : ""}
      </p>
    );
  }
  if (handling === "net_with_export") {
    return (
      <p className="bc-note">
        Med solceller måler elmåleren kun det, du køber og sælger. Beregningen genskaber dit samlede
        forbrug som købt strøm + solcelleproduktion − solgt strøm, så uden batteri svarer køb og salg
        til dine målinger.
      </p>
    );
  }
  if (pvChoice === "existing") {
    return (
      <div className="bc-elo-warning" role="note">
        <p>
          Filen har kun det, du køber fra nettet. Med solceller er dit eget forbrug af solstrøm
          allerede trukket fra, og beregningen kender ikke dit overskud. Den regner derfor uden
          solcelleoverskud i batteriet, så besparelsen ved egetforbrug bliver{" "}
          <strong>undervurderet</strong>. Hent også produktionsmålepunktet i Eloverblik (i samme
          fil) for et bedre resultat.
        </p>
        <label className="bc-radio">
          <input
            type="checkbox"
            checked={pvAllPeriod}
            onChange={(e) => onPvAllPeriod(e.target.checked)}
          />
          <span>Solcellerne var i drift i hele perioden</span>
        </label>
        {!pvAllPeriod ? (
          <p className="bc-hint">
            Forbruget bruges som forbrug uden solceller, og solcellerne regnes oveni.
          </p>
        ) : null}
      </div>
    );
  }
  return null;
}

function DailyProfile({ avgByHour }: { avgByHour: number[] }) {
  const max = Math.max(...avgByHour, 1e-9);
  const peak = avgByHour.indexOf(Math.max(...avgByHour));
  const low = avgByHour.indexOf(Math.min(...avgByHour));
  const [active, setActive] = useState<number | null>(null);
  const shown = active ?? peak;
  const fmt = (v: number) => `${num(v, 2)} kWh`;
  const span = (h: number) => `kl. ${h}–${h + 1}`;
  const W = 240;
  const H = 56;
  const bw = W / 24;
  return (
    <figure className="bc-elo-chart">
      <figcaption className="bc-label">Dit gennemsnitlige døgn (kWh pr. time)</figcaption>
      <svg
        viewBox={`0 0 ${W} ${H + 14}`}
        role="img"
        aria-label={
          `Gennemsnitligt forbrug pr. time: højest ${span(peak)} (${fmt(avgByHour[peak])}), ` +
          `lavest ${span(low)} (${fmt(avgByHour[low])}).`
        }
        onMouseLeave={() => setActive(null)}
      >
        <line x1="0" x2={W} y1={H} y2={H} className="bc-elo-axis" />
        {avgByHour.map((v, h) => {
          const bh = Math.max((v / max) * (H - 4), 1);
          const x = h * bw + 1;
          const w = bw - 2;
          const y = H - bh;
          const r = Math.min(2, w / 2, bh);
          return (
            <g key={h} onMouseEnter={() => setActive(h)}>
              <rect x={h * bw} y={0} width={bw} height={H} fill="transparent" />
              <path
                className={`bc-elo-bar${active === h ? " is-active" : ""}`}
                d={`M${x},${H} V${y + r} Q${x},${y} ${x + r},${y} H${x + w - r} Q${x + w},${y} ${x + w},${y + r} V${H} Z`}
              >
                <title>{`${span(h)}: ${fmt(v)}`}</title>
              </path>
            </g>
          );
        })}
        {[0, 6, 12, 18].map((h) => (
          <text key={h} x={h * bw + 1} y={H + 11} className="bc-elo-tick">
            {String(h).padStart(2, "0")}
          </text>
        ))}
      </svg>
      <p className="bc-hint" aria-live="polite">
        {span(shown)}: {fmt(avgByHour[shown])}
        {active === null ? " (højest)" : ""}
      </p>
    </figure>
  );
}
