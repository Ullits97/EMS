import { useId, useState, type KeyboardEvent } from "react";
import { useT } from "../i18n";
import { dayCaption } from "../dayView/caption";
import type { DaySamples, SampleDay } from "../dayView/types";
import { DayChart, slotTime } from "./DayChart";

// Collapsible "Se et døgn med batteriet" section (tenant opt-in `day_view`).
// Shows only when the result carries day samples.

interface Props {
  samples: DaySamples;
  /** strategy name -> label in the UI language, in display order */
  strategyLabels: [string, string][];
}

const DEFAULT_STRATEGY = "price_optimized";

function dateText(iso: string, locale: string): string {
  const d = new Date(`${iso}T12:00:00`);
  return d.toLocaleDateString(locale, { weekday: "long", day: "numeric", month: "long" });
}

const numIn =
  (locale: string) =>
  (v: number, digits: number): string =>
    v.toLocaleString(locale, { minimumFractionDigits: digits, maximumFractionDigits: digits });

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
  const t = useT();
  const dv = t.dayView;
  const n = numIn(dv.locale);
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
      <summary>{dv.summary}</summary>
      <p className="bc-hint">{dv.intro}</p>

      <div className="bc-dayview-tabs" role="tablist" aria-label={dv.tabsLabel}>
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
            {d.label || d.label_da}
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
          <span className="bc-dayview-date">{dateText(day.date, dv.locale)}</span>
          {available.length > 1 ? (
            <div className="bc-dayview-toggle" role="group" aria-label={dv.strategyGroup}>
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
          {dayCaption(day, strategy, t)}
        </p>

        <DayChart day={day} strategy={strategy} describedBy={captionId} />

        <details className="bc-dayview-table">
          <summary>{dv.tableToggle}</summary>
          <div className="bc-table-wrap">
            <table className="bc-table">
              <caption className="bc-sr-only">
                {dv.tableCaption(
                  day.label || day.label_da,
                  available.find(([nm]) => nm === strategy)?.[1] ?? "",
                )}
              </caption>
              <thead>
                <tr>
                  <th scope="col">{dv.colTime}</th>
                  <th scope="col">{dv.colPrice}</th>
                  <th scope="col">{dv.colLoad}</th>
                  {hasPv ? <th scope="col">{dv.colPv}</th> : null}
                  <th scope="col">{dv.colCharge}</th>
                  <th scope="col">{dv.colDischarge}</th>
                  <th scope="col">{dv.colSoc}</th>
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
          {samples.note || samples.note_da} {dv.noteSuffix}
        </p>
      </div>
    </details>
  );
}
