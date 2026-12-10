// "Din elaftale" in Overblik: optional, collapsed by default. Nothing entered
// sends nothing (the engine's standard contract applies). See ../contract.ts.

import { useState } from "react";
import {
  contractErrors,
  contractStated,
  type ContractDraft,
  DEFAULT_MARKUP_ORE_INCL_VAT,
  FIXED_PRICE_NOTE,
  MARKUP_HINT,
  SELL_FEE_HINT,
  SUBSCRIPTION_NOTE,
} from "../contract";
import { InfoTooltip } from "./InfoTooltip";
import "./contract.css";

interface Props {
  value: ContractDraft;
  onChange: (value: ContractDraft) => void;
  hasPv: boolean;
}

const decimal = (text: string): string => text.replace(/[^0-9.,]/g, "").replace(".", ",");

export function ContractFieldset({ value, onChange, hasPv }: Props) {
  const stated = contractStated(value, hasPv);
  const [open, setOpen] = useState(false);
  const errors = contractErrors(value, hasPv);
  const set = (patch: Partial<ContractDraft>) => onChange({ ...value, ...patch });
  const show = open || stated || Object.keys(errors).length > 0;

  return (
    <fieldset className="bc-fieldset bc-contract">
      <legend className="bc-legend">Din elaftale (valgfrit)</legend>
      {!show ? (
        <button type="button" className="bc-disclosure" onClick={() => setOpen(true)}>
          Kender du din elaftale? Angiv tillæg, fastpris eller salgspris her →
        </button>
      ) : (
        <>
          <div className="bc-field">
            <span className="bc-label" id="bc-contract-type-label">
              Elpris
              <InfoTooltip id="bc-tip-contract" label="Forklaring: elaftale">
                Elselskabets tillæg og din aftaletype ændrer, hvad batteriet kan spare. Nettarif,
                Energinets tariffer og elafgift er de samme for alle og regnes altid med.
              </InfoTooltip>
            </span>
            <div className="bc-radio-group" role="radiogroup" aria-labelledby="bc-contract-type-label">
              <label className="bc-radio">
                <input
                  type="radio"
                  name="bc-contract-type"
                  checked={value.type === "spot"}
                  onChange={() => set({ type: "spot" })}
                />
                <span>Timepris (spotpris + tillæg)</span>
              </label>
              <label className="bc-radio">
                <input
                  type="radio"
                  name="bc-contract-type"
                  checked={value.type === "fixed"}
                  onChange={() => set({ type: "fixed" })}
                />
                <span>Fastpris</span>
              </label>
            </div>
          </div>

          <div className="bc-row">
            {value.type === "spot" ? (
              <div className="bc-field">
                <label className="bc-label" htmlFor="bc-contract-markup">
                  Tillæg til spotprisen (øre/kWh inkl. moms)
                </label>
                <input
                  id="bc-contract-markup"
                  className="bc-input"
                  inputMode="decimal"
                  placeholder={`fx ${DEFAULT_MARKUP_ORE_INCL_VAT}`}
                  value={value.markupOre}
                  onChange={(e) => set({ markupOre: decimal(e.target.value) })}
                  aria-describedby="bc-contract-markup-hint"
                />
                {errors.markupOre ? <p className="bc-error">{errors.markupOre}</p> : null}
              </div>
            ) : (
              <div className="bc-field">
                <label className="bc-label" htmlFor="bc-contract-fixed">
                  Fastpris for selve elen (øre/kWh inkl. moms)
                </label>
                <input
                  id="bc-contract-fixed"
                  className="bc-input"
                  inputMode="decimal"
                  placeholder="fx 135"
                  value={value.fixedOre}
                  onChange={(e) => set({ fixedOre: decimal(e.target.value) })}
                />
                {errors.fixedOre ? <p className="bc-error">{errors.fixedOre}</p> : null}
              </div>
            )}
            <div className="bc-field">
              <label className="bc-label" htmlFor="bc-contract-sub">
                Abonnement (kr./md.)
              </label>
              <input
                id="bc-contract-sub"
                className="bc-input"
                inputMode="decimal"
                placeholder="fx 29"
                value={value.subscriptionKr}
                onChange={(e) => set({ subscriptionKr: decimal(e.target.value) })}
                aria-describedby="bc-contract-sub-hint"
              />
              {errors.subscriptionKr ? <p className="bc-error">{errors.subscriptionKr}</p> : null}
            </div>
          </div>
          {value.type === "spot" ? (
            <p className="bc-hint" id="bc-contract-markup-hint">
              {MARKUP_HINT}
            </p>
          ) : (
            <p className="bc-contract-note" role="note">
              {FIXED_PRICE_NOTE}
            </p>
          )}
          {value.subscriptionKr.trim() !== "" ? (
            <p className="bc-hint" id="bc-contract-sub-hint">
              {SUBSCRIPTION_NOTE}
            </p>
          ) : null}

          {hasPv ? (
            <div className="bc-field">
              <span className="bc-label" id="bc-contract-sell-label">
                Betaling for solgt strøm
              </span>
              <div className="bc-radio-group" role="radiogroup" aria-labelledby="bc-contract-sell-label">
                <label className="bc-radio">
                  <input
                    type="radio"
                    name="bc-contract-sell"
                    checked={value.sellMode === "spot"}
                    onChange={() => set({ sellMode: "spot" })}
                  />
                  <span>Spotpris minus gebyr</span>
                </label>
                <label className="bc-radio">
                  <input
                    type="radio"
                    name="bc-contract-sell"
                    checked={value.sellMode === "fixed"}
                    onChange={() => set({ sellMode: "fixed" })}
                  />
                  <span>Fast pris</span>
                </label>
              </div>
              {value.sellMode === "spot" ? (
                <>
                  <label className="bc-label bc-contract-sublabel" htmlFor="bc-contract-sellfee">
                    Gebyr (øre/kWh)
                  </label>
                  <input
                    id="bc-contract-sellfee"
                    className="bc-input bc-contract-short"
                    inputMode="decimal"
                    placeholder="fx 2"
                    value={value.sellFeeOre}
                    onChange={(e) => set({ sellFeeOre: decimal(e.target.value) })}
                  />
                  {errors.sellFeeOre ? <p className="bc-error">{errors.sellFeeOre}</p> : null}
                  <p className="bc-hint">{SELL_FEE_HINT}</p>
                </>
              ) : (
                <>
                  <label className="bc-label bc-contract-sublabel" htmlFor="bc-contract-sellfixed">
                    Fast pris (øre/kWh)
                  </label>
                  <input
                    id="bc-contract-sellfixed"
                    className="bc-input bc-contract-short"
                    inputMode="decimal"
                    placeholder="fx 40"
                    value={value.sellFixedOre}
                    onChange={(e) => set({ sellFixedOre: decimal(e.target.value) })}
                  />
                  {errors.sellFixedOre ? <p className="bc-error">{errors.sellFixedOre}</p> : null}
                  <p className="bc-hint">
                    Netselskabets og Energinets indfødningstarif trækkes stadig fra.
                  </p>
                </>
              )}
            </div>
          ) : null}
        </>
      )}
    </fieldset>
  );
}
