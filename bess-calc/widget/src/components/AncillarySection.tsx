// Avanceret: "Systemydelser via aggregator" section (ancillary hook).
import {
  type AncillaryForm,
  HOUR_PRESETS,
  type HourPreset,
  type PriceArea,
  ancillaryFormErrors,
  effectiveMarket,
  marketsFor,
} from "../ancillary";

interface Props {
  form: AncillaryForm;
  onChange: (form: AncillaryForm) => void;
  priceArea: PriceArea;
}

export function AncillarySection({ form, onChange, priceArea }: Props) {
  const errors = ancillaryFormErrors(form, priceArea);
  const markets = marketsFor(priceArea);
  const unavailable = markets.filter((m) => !m.available);
  const set = (patch: Partial<AncillaryForm>) => onChange({ ...form, ...patch });
  const errorCount = Object.keys(errors).length;

  return (
    <details className="bc-adv-section" id="bc-adv-ancillary" open={form.enabled || errorCount > 0}>
      <summary>
        <span>Systemydelser via aggregator</span>
        {form.enabled ? <span className="bc-adv-badge">til</span> : null}
        {errorCount ? <span className="bc-adv-badge bc-adv-badge--error">{errorCount} fejl</span> : null}
      </summary>
      <div className="bc-adv-grid">
        <div className="bc-adv-field bc-adv-field--bool">
          <label className="bc-check" htmlFor="bc-anc-enabled">
            <input
              id="bc-anc-enabled"
              type="checkbox"
              checked={form.enabled}
              onChange={(e) => set({ enabled: e.target.checked })}
            />{" "}
            Medregn systemydelser via en aggregator
          </label>
        </div>
        <p className="bc-adv-hint bc-anc-wide">
          En husstand kan ikke selv byde ind hos Energinet; det sker gennem en aggregator, der samler
          mange batterier. I de reserverede timer må husstandens styring bruge mindre effekt, og
          batteriet holder energi og fri plads klar (Energinets krav). Kapacitetspriserne er faldet
          kraftigt siden 2024.
        </p>
        {form.enabled ? (
          <>
            <div className="bc-field">
              <label className="bc-label" htmlFor="bc-anc-market">
                Marked ({priceArea})
              </label>
              <select
                id="bc-anc-market"
                className="bc-input"
                value={effectiveMarket(form, priceArea)}
                onChange={(e) => set({ market: e.target.value })}
              >
                {markets.map((m) => (
                  <option key={m.id} value={m.id} disabled={!m.available}>
                    {m.label}
                    {m.available ? "" : " – ikke muligt for private"}
                  </option>
                ))}
              </select>
              {errors.market ? <p className="bc-error">{errors.market}</p> : null}
            </div>
            <div className="bc-field">
              <label className="bc-label" htmlFor="bc-anc-kw">
                Reserveret effekt (kW)
              </label>
              <input
                id="bc-anc-kw"
                className="bc-input"
                inputMode="decimal"
                placeholder="Standard: halvdelen af batteriets effekt"
                value={form.reservedKw}
                onChange={(e) => set({ reservedKw: e.target.value.replace(/[^0-9.,]/g, "") })}
              />
              {errors.reservedKw ? <p className="bc-error">{errors.reservedKw}</p> : null}
            </div>
            <div className="bc-field">
              <label className="bc-label" htmlFor="bc-anc-share">
                Aggregatorens andel af betalingen (%)
              </label>
              <input
                id="bc-anc-share"
                className="bc-input"
                inputMode="decimal"
                value={form.sharePct}
                onChange={(e) => set({ sharePct: e.target.value.replace(/[^0-9.,]/g, "") })}
              />
              {errors.sharePct ? <p className="bc-error">{errors.sharePct}</p> : null}
            </div>
            <div className="bc-field">
              <label className="bc-label" htmlFor="bc-anc-fee">
                Fast gebyr (kr./år)
              </label>
              <input
                id="bc-anc-fee"
                className="bc-input"
                inputMode="numeric"
                value={form.feeDkk}
                onChange={(e) => set({ feeDkk: e.target.value.replace(/\D/g, "") })}
              />
              {errors.feeDkk ? <p className="bc-error">{errors.feeDkk}</p> : null}
            </div>
            <div className="bc-field">
              <label className="bc-label" htmlFor="bc-anc-hours">
                Reserverede timer
              </label>
              <select
                id="bc-anc-hours"
                className="bc-input"
                value={form.hours}
                onChange={(e) => set({ hours: e.target.value as HourPreset })}
              >
                {(Object.keys(HOUR_PRESETS) as HourPreset[]).map((k) => (
                  <option key={k} value={k}>
                    {HOUR_PRESETS[k].label}
                  </option>
                ))}
              </select>
            </div>
            <div className="bc-field">
              <label className="bc-label" htmlFor="bc-anc-days">
                Dage
              </label>
              <select
                id="bc-anc-days"
                className="bc-input"
                value={form.days}
                onChange={(e) => set({ days: e.target.value as AncillaryForm["days"] })}
              >
                <option value="all">Alle dage</option>
                <option value="weekdays">Hverdage</option>
                <option value="weekends">Weekend</option>
              </select>
            </div>
            {unavailable.length ? (
              <ul className="bc-adv-hint bc-anc-wide bc-anc-unavailable">
                {unavailable.map((m) => (
                  <li key={m.id}>
                    <strong>{m.label}:</strong> {m.reason}
                  </li>
                ))}
              </ul>
            ) : null}
          </>
        ) : null}
      </div>
    </details>
  );
}
