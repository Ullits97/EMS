// "Drift over året": the battery's operation through year 1, loaded on demand
// (the section is collapsed by default; nothing is fetched until it opens).
// Year overview (carpet plot), zoomable time chart, monthly summary, a text
// summary and a client-side CSV export of the shown strategy.
import { useCallback, useEffect, useMemo, useRef, useState, type SyntheticEvent } from "react";
import type { SimulationRequest } from "../types";
import { num } from "../format";
import { timed, useWidth } from "./canvas";
import { LIGHT, readPalette, type Palette } from "./colors";
import { decodePayload, type OperationData, type StrategyKey, type TimeseriesPayload } from "./data";
import { monthly, summaryText, viewTitle, ZOOM_LEVELS, panView, type View, type ZoomLevel } from "./aggregate";
import { buildCsv, csvFileName, downloadCsv } from "./csv";
import { HEAT_METRICS, Heatmap, type HeatMetric } from "./Heatmap";
import { TimeChart, type Toggles } from "./TimeChart";
import { MonthlySummary } from "./MonthlySummary";
import "./operation.css";

export type LoadTimeseries = (request: SimulationRequest) => Promise<TimeseriesPayload>;

const STRATEGY_LABEL: Record<StrategyKey, string> = {
  self_consumption: "Selvforbrug",
  price_optimized: "Prisoptimeret",
  optimal: "Optimal (beta)",
};
const ORDER: StrategyKey[] = ["self_consumption", "price_optimized", "optimal"];
const ZOOM_LABEL: Record<ZoomLevel, string> = { year: "År", month: "Måned", week: "Uge", day: "Døgn" };

const TOGGLES: { key: keyof Toggles; label: string; color: keyof Palette; kind: "area" | "line" | "dash" }[] = [
  { key: "pv", label: "Solceller", color: "pv", kind: "area" },
  { key: "battery", label: "Batteri", color: "battery", kind: "area" },
  { key: "net", label: "Elnet", color: "net", kind: "area" },
  { key: "load", label: "Forbrug", color: "load", kind: "area" },
  { key: "soc", label: "Ladetilstand", color: "battery", kind: "line" },
  { key: "price", label: "Elpris", color: "price", kind: "line" },
];

interface Props {
  request: SimulationRequest;
  load: LoadTimeseries;
  yearLabel: string; // "2026 (år 1)"
}

type State =
  | { status: "idle" }
  | { status: "loading" }
  | { status: "error"; message: string }
  | { status: "ready"; data: OperationData };

export function OperationSection({ request, load, yearLabel }: Props) {
  const [state, setState] = useState<State>({ status: "idle" });
  const requestKey = JSON.stringify(request);
  const loadedKey = useRef<string | null>(null);
  const openRef = useRef(false);

  const fetchData = useCallback(() => {
    loadedKey.current = requestKey;
    setState({ status: "loading" });
    const t0 = performance.now();
    load(request)
      .then((payload) => {
        if (loadedKey.current !== requestKey) return;
        try {
          performance.measure("bc-op-fetch", { start: t0, end: performance.now() });
        } catch {
          /* ignore */
        }
        const data = timed("bc-op-decode", () => decodePayload(payload));
        setState({ status: "ready", data });
      })
      .catch((err: unknown) => {
        if (loadedKey.current !== requestKey) return;
        setState({ status: "error", message: err instanceof Error ? err.message : String(err) });
      });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [requestKey, load]);

  // A new result while open: reload; while closed: load on the next open.
  useEffect(() => {
    if (loadedKey.current !== null && loadedKey.current !== requestKey) {
      loadedKey.current = null;
      if (openRef.current) fetchData();
      else setState({ status: "idle" });
    }
  }, [requestKey, fetchData]);

  const onToggle = (e: SyntheticEvent<HTMLDetailsElement>) => {
    openRef.current = e.currentTarget.open;
    if (e.currentTarget.open && loadedKey.current !== requestKey) fetchData();
  };

  return (
    <details className="bc-details bc-op" onToggle={onToggle}>
      <summary>Drift over året – se batteriet kvarter for kvarter</summary>
      <p className="bc-op-intro">
        Sådan kører batteriet gennem {yearLabel}: hvornår det lader op fra solceller eller nettet,
        hvornår det aflader, og hvordan det følger elprisen.
      </p>
      {state.status === "loading" ? (
        <p className="bc-op-status" role="status">
          <span className="bc-op-spinner" aria-hidden="true" /> Henter årets drift…
        </p>
      ) : null}
      {state.status === "error" ? (
        <p className="bc-op-status bc-op-status--error" role="alert">
          Driften kunne ikke hentes ({state.message}).{" "}
          <button type="button" className="bc-op-link" onClick={fetchData}>
            Prøv igen
          </button>
        </p>
      ) : null}
      {state.status === "ready" ? <OperationView data={state.data} yearLabel={yearLabel} /> : null}
    </details>
  );
}

function OperationView({ data, yearLabel }: { data: OperationData; yearLabel: string }) {
  const rootRef = useRef<HTMLDivElement>(null);
  const width = useWidth(rootRef);
  const narrow = width < 480;
  const keys = ORDER.filter((k) => data.strategies[k]);
  const [strategyKey, setStrategyKey] = useState<StrategyKey>(
    keys.includes("price_optimized") ? "price_optimized" : keys[0],
  );
  const strategy = data.strategies[strategyKey] ?? data.strategies[keys[0]]!;
  const [metric, setMetric] = useState<HeatMetric>("soc");
  const [view, setView] = useState<View>({ level: "year", day: 0 });
  const [toggles, setToggles] = useState<Toggles>({
    pv: true, load: true, net: true, battery: true, soc: true, price: true,
  });
  const [palette, setPalette] = useState<Palette>(LIGHT);
  const timeRef = useRef<HTMLHeadingElement>(null);
  useEffect(() => setPalette(readPalette(rootRef.current)), []);
  const rows = useMemo(
    () => monthly(data, strategy, data.roundtripEfficiency),
    [data, strategy],
  );
  const summary = useMemo(() => summaryText(data, strategy, rows, yearLabel), [data, strategy, rows, yearLabel]);
  const title = viewTitle(data, view);
  const prev = panView(data, view, -1);
  const next = panView(data, view, 1);

  const exportCsv = () => {
    const text = timed("bc-op-csv", () => buildCsv(data, strategy));
    downloadCsv(text, csvFileName(strategy, data.year));
  };

  return (
    <div className="bc-op-body" ref={rootRef}>
      <div className="bc-op-controls" role="radiogroup" aria-label="Styring">
        <span className="bc-op-control-label">Styring</span>
        <div className="bc-op-seg">
          {keys.map((k) => (
            <button
              key={k}
              type="button"
              role="radio"
              aria-checked={k === strategyKey}
              className={k === strategyKey ? "is-active" : undefined}
              onClick={() => setStrategyKey(k)}
            >
              {STRATEGY_LABEL[k]}
            </button>
          ))}
        </div>
      </div>
      <p className="bc-op-note">
        Kalender, sol og forbrug følger referenceåret {data.referenceYear}; elpriser, tariffer og
        afgifter er for {yearLabel}. Viser den simulerede drift med fuld batterikapacitet.
      </p>
      {data.ancillary ? ( // ancillary hook
        <p className="bc-op-note">
          Med systemydelser: driften er vist med reservationen på {num(data.ancillary.reservedKw)} kW
          ({num(data.ancillary.reservedHours, 0)} timer/år). Den energi, aggregatoren aktiverer, er
          et forventet gennemsnit og indgår i økonomien, ikke i kurverne.
        </p>
      ) : null}

      <h4 className="bc-op-title">Året på én gang</h4>
      {narrow ? (
        <div className="bc-op-controls">
          <label className="bc-op-control-label" htmlFor="bc-op-metric">
            Vis
          </label>
          <select
            id="bc-op-metric"
            className="bc-op-select"
            value={metric}
            onChange={(e) => setMetric(e.target.value as HeatMetric)}
          >
            {HEAT_METRICS.map((m) => (
              <option key={m.key} value={m.key}>
                {m.label}
              </option>
            ))}
          </select>
        </div>
      ) : (
        <div className="bc-op-controls" role="radiogroup" aria-label="Vis i kalenderkortet">
          <div className="bc-op-seg bc-op-seg--small">
            {HEAT_METRICS.map((m) => (
              <button
                key={m.key}
                type="button"
                role="radio"
                aria-checked={m.key === metric}
                className={m.key === metric ? "is-active" : undefined}
                onClick={() => setMetric(m.key)}
              >
                {m.label}
              </button>
            ))}
          </div>
        </div>
      )}
      <Heatmap
        data={data}
        strategy={strategy}
        metric={metric}
        onPickDay={(day) => {
          setView({ level: "day", day });
          timeRef.current?.scrollIntoView?.({ block: "start", behavior: "smooth" });
        }}
      />

      <h4 className="bc-op-title" ref={timeRef}>
        Zoom ind på driften
      </h4>
      <div className="bc-op-controls bc-op-zoom">
        <div className="bc-op-seg" role="radiogroup" aria-label="Zoom">
          {ZOOM_LEVELS.map((z) => (
            <button
              key={z}
              type="button"
              role="radio"
              aria-checked={view.level === z}
              className={view.level === z ? "is-active" : undefined}
              onClick={() =>
                setView({ level: z, day: view.level === "year" && z !== "year" ? defaultZoomDay(data, z) : view.day })
              }
            >
              {ZOOM_LABEL[z]}
            </button>
          ))}
        </div>
        <div className="bc-op-pan">
          <button
            type="button"
            className="bc-op-icon"
            aria-label="Forrige periode"
            disabled={!prev}
            onClick={() => prev && setView(prev)}
          >
            ‹
          </button>
          <span className="bc-op-view-title" aria-live="polite">
            {title}
          </span>
          <button
            type="button"
            className="bc-op-icon"
            aria-label="Næste periode"
            disabled={!next}
            onClick={() => next && setView(next)}
          >
            ›
          </button>
        </div>
      </div>
      <div className="bc-op-legend" role="group" aria-label="Vis serier">
        {TOGGLES.map((t) => (
          <label key={t.key} className="bc-op-toggle">
            <input
              type="checkbox"
              checked={toggles[t.key]}
              onChange={(e) => setToggles({ ...toggles, [t.key]: e.target.checked })}
            />
            <span
              className={`bc-op-swatch bc-op-swatch--${t.kind}`}
              style={{ color: palette[t.color] }}
              aria-hidden="true"
            />
            {t.label}
          </label>
        ))}
      </div>
      <TimeChart data={data} strategy={strategy} view={view} onView={setView} toggles={toggles} />
      <p className="bc-op-hint">
        {narrow
          ? "Stryg til siden for at bladre, tryk for at aflæse."
          : "Klik i grafen for at zoome ind, eller brug piletasterne (Skift+pil bladrer, Enter zoomer ind, Esc zoomer ud)."}{" "}
        Skraveret: opladning fra nettet.
      </p>

      <h4 className="bc-op-title">Måned for måned</h4>
      <MonthlySummary rows={rows} narrow={narrow} palette={palette} />

      <h4 className="bc-op-title">Kort fortalt</h4>
      <p className="bc-op-summary">{summary}</p>

      <div className="bc-op-export">
        <button type="button" className="bc-op-button" onClick={exportCsv}>
          Hent data som CSV ({STRATEGY_LABEL[strategy.key]})
        </button>
        <span className="bc-op-hint">
          Kvartersværdier for hele året, semikolon-separeret med decimalkomma (åbner i Excel).
        </span>
      </div>
    </div>
  );
}

/** Day shown when zooming in from the year with the buttons: January for the
 * month view, mid-May (PV and price effects both visible) for week and day. */
function defaultZoomDay(data: OperationData, level: ZoomLevel): number {
  if (level === "month") return 0;
  return Math.min(data.dayStarts.length - 2, 134);
}
