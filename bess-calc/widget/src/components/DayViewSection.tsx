import { useId, useState, type KeyboardEvent } from "react";
import { dayCaption } from "../dayView/caption";
import type { DaySamples, SampleDay } from "../dayView/types";
import { DayChart, slotTime } from "./DayChart";

// Collapsible "Se et døgn med batteriet" section (tenant opt-in `day_view`).
// Shows only when the result carries day samples.

interface Props {
  samples: DaySamples;
  /** strategy name -> Danish label, in display order */
  strategyLabels: [string, string][];
}

const DEFAULT_STRATEGY = "price_optimized";

function dateText(iso: string): string {
  const d = new Date(`${iso}T12:00:00`);
  return d.toLocaleDateString("da-DK", { weekday: "long", day: "numeric", month: "long" });
}

const n = (v: number, digits: number): string =>
  v.toLocaleString("da-DK", { minimumFractionDigits: digits, maximumFractionDigits: digits });

function hourlyRows(day: SampleDay, strategy: string) {
  const s = day.strategies[strategy];
  return Array.from({ length: 24 }, (_, h) => {
    const sl = (a: number[]) => a.slice(h * 4, h * 4 + 4);
    const sum = (a: number[]) => sl(a).reduce((x, y) => x + y, 0);
    return {
      hour: `${slotTime(h * 4)}–${h === 23 ? "24:00" : slotTime(h * 4 + 4)}`,
      price: sum(day.price_dkk_kwh) / 4,
      load: sum(day.load_kwh),
      pv: sum(day.pv_kwh),
      charge: sum(s.charge_kwh),
      discharge: sum(s.discharge_kwh),
      soc: s.soc_pct[h * 4 + 3],
    };
  });
}

export function DayViewSection({ samples, strategyLabels }: Props) {
  const uid = useId();
  const [dayIdx, setDayIdx] = useState(0);
  const available = strategyLabels.filter(([name]) => samples.days[0]?.strategies[name]);
  const [strategy, setStrategy] = useState(
    available.some(([name]) => name === DEFAULT_STRATEGY) ? DEFAULT_STRATEGY : available[0]?.[0],
  );
  const day = samples.days[Math.min(dayIdx, samples.days.length - 1)];
  if (!day || !strategy) return null;
  const hasPv = day.pv_kwh.some((v) => v > 0);
  const captionId = `${uid}-caption`;

  function onTabKey(e: KeyboardEvent<HTMLButtonElement>) {
    const last = samples.days.length - 1;
    let next = dayIdx;
    if (e.key === "ArrowRight") next = dayIdx === last ? 0 : dayIdx + 1;
    else if (e.key === "ArrowLeft") next = dayIdx === 0 ? last : dayIdx - 1;
    else if (e.key === "Home") next = 0;
    else if (e.key === "End") next = last;
    else return;
    e.preventDefault();
    setDayIdx(next);
    document.getElementById(`${uid}-tab-${next}`)?.focus();
  }

  return (
    <details className="bc-details bc-dayview">
      <summary>Se et døgn med batteriet</summary>
      <p className="bc-hint">
        Sådan arbejder batteriet kvarter for kvarter på udvalgte dage fra beregningen.
      </p>

      <div className="bc-dayview-tabs" role="tablist" aria-label="Vælg dag">
        {samples.days.map((d, i) => (
          <button
            key={d.kind}
            id={`${uid}-tab-${i}`}
            type="button"
            role="tab"
            aria-selected={i === dayIdx}
            aria-controls={`${uid}-panel`}
            tabIndex={i === dayIdx ? 0 : -1}
            className="bc-dayview-tab"
            onClick={() => setDayIdx(i)}
            onKeyDown={onTabKey}
          >
            {d.label_da}
          </button>
        ))}
      </div>

      <div
        id={`${uid}-panel`}
        role="tabpanel"
        aria-labelledby={`${uid}-tab-${dayIdx}`}
        className="bc-dayview-panel"
      >
        <div className="bc-dayview-toolbar">
          <span className="bc-dayview-date">{dateText(day.date)}</span>
          {available.length > 1 ? (
            <div className="bc-dayview-toggle" role="group" aria-label="Styring">
              {available.map(([name, label]) => (
                <button
                  key={name}
                  type="button"
                  aria-pressed={name === strategy}
                  className="bc-dayview-toggle-btn"
                  onClick={() => setStrategy(name)}
                >
                  {label}
                </button>
              ))}
            </div>
          ) : null}
        </div>

        <p className="bc-dayview-caption" id={captionId}>
          {dayCaption(day, strategy)}
        </p>

        <DayChart day={day} strategy={strategy} describedBy={captionId} />

        <details className="bc-dayview-table">
          <summary>Vis tallene som tabel</summary>
          <div className="bc-table-wrap">
            <table className="bc-table">
              <caption className="bc-sr-only">
                {day.label_da}, time for time ({available.find(([nm]) => nm === strategy)?.[1]})
              </caption>
              <thead>
                <tr>
                  <th scope="col">Tid</th>
                  <th scope="col">Pris (kr./kWh)</th>
                  <th scope="col">Forbrug (kWh)</th>
                  {hasPv ? <th scope="col">Sol (kWh)</th> : null}
                  <th scope="col">Lader (kWh)</th>
                  <th scope="col">Aflader (kWh)</th>
                  <th scope="col">Ladetilstand</th>
                </tr>
              </thead>
              <tbody>
                {hourlyRows(day, strategy).map((r) => (
                  <tr key={r.hour}>
                    <th scope="row">{r.hour}</th>
                    <td>{n(r.price, 2)}</td>
                    <td>{n(r.load, 2)}</td>
                    {hasPv ? <td>{n(r.pv, 2)}</td> : null}
                    <td>{n(r.charge, 2)}</td>
                    <td>{n(r.discharge, 2)}</td>
                    <td>{n(r.soc, 0)} %</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
        <p className="bc-hint">
          {samples.note_da} Pris er den samlede købspris inkl. nettarif, afgifter og moms.
          Ladetilstand er i procent af batteriets brugbare kapacitet.
        </p>
      </div>
    </details>
  );
}
