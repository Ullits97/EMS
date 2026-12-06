import { useState } from "react";
import { dkk } from "../format";
import { useT } from "../i18n";
import { mapPostcode } from "../postcode";
import type { BatterySpec, PVProduct } from "../types";
import { InfoTooltip } from "./InfoTooltip";

export interface InputValues {
  postcode: number;
  annualKwh: number;
  profile: string;
  hasPv: boolean;
  pvKwp: number;
  pvOrientation: "S" | "SE_SW" | "E_W";
  pvPriceDkk?: number;
  pvName?: string; // product name or "auto"; undefined in free-form fallback mode
  batteryName: string; // product name or "auto"
  batteryPriceDkk?: number; // override; only meaningful when batteryName !== "auto"
}

interface Props {
  products: BatterySpec[];
  pvProducts: PVProduct[];
  onSubmit: (values: InputValues) => void;
}

// `label` is a key into the i18n `households` dictionary.
const HOUSEHOLD_PRESETS = [
  { label: "apartment", kwh: 2000, profile: "base" },
  { label: "house", kwh: 4500, profile: "base" },
  { label: "house_ev", kwh: 8000, profile: "base_ev" },
  { label: "house_hp", kwh: 9000, profile: "base_hp" },
  { label: "house_ev_hp", kwh: 12500, profile: "base_ev_hp" },
] as const;

export function InputStep({ products, pvProducts, onSubmit }: Props) {
  const t = useT();
  const catalogPv = pvProducts.length > 0;

  const [postcodeText, setPostcodeText] = useState("");
  const [presetIndex, setPresetIndex] = useState(1);
  const [customKwh, setCustomKwh] = useState<string>("");
  const [showCustomKwh, setShowCustomKwh] = useState(false);
  const [hasPv, setHasPv] = useState(false);
  const [pvKwp, setPvKwp] = useState("6");
  const [pvOrientation, setPvOrientation] = useState<"S" | "SE_SW" | "E_W">("S");
  const [pvPrice, setPvPrice] = useState("");
  const [pvName, setPvName] = useState(catalogPv ? "auto" : "");
  const [batteryName, setBatteryName] = useState("auto");
  const [batteryPrice, setBatteryPrice] = useState("");

  const postcode = parseInt(postcodeText, 10);
  const site = Number.isFinite(postcode) ? mapPostcode(postcode) : null;
  const postcodeInvalid = postcodeText.length === 4 && !site;

  const preset = HOUSEHOLD_PRESETS[presetIndex];
  const annualKwh = customKwh ? parseFloat(customKwh) : preset.kwh;
  const kwp = parseFloat(pvKwp);

  const valid =
    site !== null &&
    annualKwh > 0 &&
    annualKwh < 100000 &&
    (!hasPv || !catalogPv || pvName === "auto" || !pvPrice || parseFloat(pvPrice) > 0) &&
    (!hasPv || catalogPv || (kwp > 0 && kwp <= 50)) &&
    (batteryName === "auto" || !batteryPrice || parseFloat(batteryPrice) > 0);

  function selectBattery(name: string): void {
    setBatteryName(name);
    const product = products.find((p) => p.name === name);
    setBatteryPrice(product ? String(product.price_dkk_installed) : "");
  }

  function selectPv(name: string): void {
    setPvName(name);
    const product = pvProducts.find((p) => p.name === name);
    setPvPrice(product ? String(product.price_dkk_installed) : "");
  }

  function submit(e: React.FormEvent): void {
    e.preventDefault();
    if (!valid) return;
    const pvPriceValue = pvPrice ? parseFloat(pvPrice) : undefined;
    const batteryPriceValue =
      batteryName !== "auto" && batteryPrice ? parseFloat(batteryPrice) : undefined;
    onSubmit({
      postcode,
      annualKwh,
      profile: preset.profile,
      hasPv,
      pvKwp: kwp,
      pvOrientation,
      pvPriceDkk: hasPv ? pvPriceValue : undefined,
      pvName: hasPv && catalogPv ? pvName : undefined,
      batteryName,
      batteryPriceDkk: batteryPriceValue,
    });
  }

  return (
    <form className="bc-form" onSubmit={submit}>
      <fieldset className="bc-fieldset">
        <legend className="bc-legend">{t.legendHome}</legend>

        <div className="bc-field">
          <label className="bc-label" htmlFor="bc-postcode">
            {t.postcode}
            <InfoTooltip id="bc-tip-postcode" label={t.postcodeTipLabel}>
              {t.postcodeTip}
            </InfoTooltip>
          </label>
          <input
            id="bc-postcode"
            className="bc-input"
            inputMode="numeric"
            maxLength={4}
            placeholder={t.postcodePlaceholder}
            value={postcodeText}
            onChange={(e) => setPostcodeText(e.target.value.replace(/\D/g, ""))}
          />
          {site ? <p className="bc-hint">{t.gridArea(t.regions[site.region])}</p> : null}
          {postcodeInvalid ? <p className="bc-error">{t.unknownPostcode}</p> : null}
        </div>

        <div className="bc-field">
          <label className="bc-label" htmlFor="bc-household">
            {t.household}
          </label>
          <select
            id="bc-household"
            className="bc-input"
            value={presetIndex}
            onChange={(e) => {
              setPresetIndex(parseInt(e.target.value, 10));
              setCustomKwh("");
            }}
          >
            {HOUSEHOLD_PRESETS.map((p, i) => (
              <option key={p.label} value={i}>
                {t.households[p.label]}
              </option>
            ))}
          </select>
        </div>

        <div className="bc-field">
          {showCustomKwh ? (
            <>
              <label className="bc-label" htmlFor="bc-kwh">
                {t.customKwh}
              </label>
              <input
                id="bc-kwh"
                className="bc-input"
                inputMode="numeric"
                placeholder={String(preset.kwh)}
                value={customKwh}
                onChange={(e) => setCustomKwh(e.target.value.replace(/\D/g, ""))}
              />
            </>
          ) : (
            <button
              type="button"
              className="bc-disclosure"
              onClick={() => setShowCustomKwh(true)}
            >
              {t.customKwhToggle}
            </button>
          )}
        </div>
      </fieldset>

      <fieldset className="bc-fieldset">
        <legend className="bc-legend">{t.legendPv}</legend>

        <div className="bc-field">
          <label className="bc-check">
            <input
              type="checkbox"
              checked={hasPv}
              onChange={(e) => setHasPv(e.target.checked)}
            />{" "}
            {t.hasPv}
          </label>
        </div>

        {hasPv && catalogPv ? (
          <>
            <div className="bc-row">
              <div className="bc-field">
                <label className="bc-label" htmlFor="bc-pv">
                  {t.pvSystem}
                  <InfoTooltip id="bc-tip-pv" label={t.recommendTipLabel}>
                    {t.pvRecommendTip}
                  </InfoTooltip>
                </label>
                <select
                  id="bc-pv"
                  className="bc-input"
                  value={pvName}
                  onChange={(e) => selectPv(e.target.value)}
                >
                  <option value="auto">{t.recommend}</option>
                  {pvProducts.map((p) => (
                    <option key={p.name} value={p.name}>
                      {p.name} — {p.kwp} kWp ·{" "}
                      {t.installed(dkk(p.price_dkk_installed))}
                    </option>
                  ))}
                </select>
              </div>
              <div className="bc-field">
                <label className="bc-label" htmlFor="bc-orient">
                  {t.orientation}
                </label>
                <select
                  id="bc-orient"
                  className="bc-input"
                  value={pvOrientation}
                  onChange={(e) => setPvOrientation(e.target.value as "S" | "SE_SW" | "E_W")}
                >
                  <option value="S">{t.orientations.S}</option>
                  <option value="SE_SW">{t.orientations.SE_SW}</option>
                  <option value="E_W">{t.orientations.E_W}</option>
                </select>
              </div>
            </div>

            {pvName !== "auto" ? (
              <div className="bc-field">
                <label className="bc-label" htmlFor="bc-pv-price">
                  {t.installedPrice}
                  <InfoTooltip id="bc-tip-pv-price" label={t.pvPriceTipLabel}>
                    {t.catalogPriceTip}
                  </InfoTooltip>
                </label>
                <input
                  id="bc-pv-price"
                  className="bc-input"
                  inputMode="numeric"
                  value={pvPrice}
                  onChange={(e) => setPvPrice(e.target.value.replace(/\D/g, ""))}
                />
              </div>
            ) : null}
          </>
        ) : null}

        {hasPv && !catalogPv ? (
          <>
            <div className="bc-row">
              <div className="bc-field">
                <label className="bc-label" htmlFor="bc-kwp">
                  {t.pvKwp}
                </label>
                <input
                  id="bc-kwp"
                  className="bc-input"
                  inputMode="decimal"
                  value={pvKwp}
                  onChange={(e) =>
                    setPvKwp(e.target.value.replace(/[^0-9.,]/g, "").replace(",", "."))
                  }
                />
              </div>
              <div className="bc-field">
                <label className="bc-label" htmlFor="bc-orient">
                  {t.orientation}
                </label>
                <select
                  id="bc-orient"
                  className="bc-input"
                  value={pvOrientation}
                  onChange={(e) => setPvOrientation(e.target.value as "S" | "SE_SW" | "E_W")}
                >
                  <option value="S">{t.orientations.S}</option>
                  <option value="SE_SW">{t.orientations.SE_SW}</option>
                  <option value="E_W">{t.orientations.E_W}</option>
                </select>
              </div>
            </div>

            <div className="bc-field">
              <label className="bc-label" htmlFor="bc-pv-price">
                {t.pvPriceOptional}
                <InfoTooltip id="bc-tip-pv-price-freeform" label={t.pvPriceTipLabel}>
                  {t.pvPriceFreeformTip}
                </InfoTooltip>
              </label>
              <input
                id="bc-pv-price"
                className="bc-input"
                inputMode="numeric"
                placeholder={t.pvPricePlaceholder}
                value={pvPrice}
                onChange={(e) => setPvPrice(e.target.value.replace(/\D/g, ""))}
              />
            </div>
          </>
        ) : null}
      </fieldset>

      <fieldset className="bc-fieldset">
        <legend className="bc-legend">{t.legendBattery}</legend>

        <div className="bc-field">
          <label className="bc-label" htmlFor="bc-battery">
            {t.battery}
            <InfoTooltip id="bc-tip-battery" label={t.recommendTipLabel}>
              {t.batteryRecommendTip}
            </InfoTooltip>
          </label>
          <select
            id="bc-battery"
            className="bc-input"
            value={batteryName}
            onChange={(e) => selectBattery(e.target.value)}
          >
            <option value="auto">{t.recommend}</option>
            {products.map((p) => (
              <option key={p.name} value={p.name}>
                {p.name} — {p.capacity_kwh} kWh ·{" "}
                {t.installed(dkk(p.price_dkk_installed))}
              </option>
            ))}
          </select>
        </div>

        {batteryName !== "auto" ? (
          <div className="bc-field">
            <label className="bc-label" htmlFor="bc-battery-price">
              {t.installedPrice}
              <InfoTooltip id="bc-tip-battery-price" label={t.batteryPriceTipLabel}>
                {t.catalogPriceTip}
              </InfoTooltip>
            </label>
            <input
              id="bc-battery-price"
              className="bc-input"
              inputMode="numeric"
              value={batteryPrice}
              onChange={(e) => setBatteryPrice(e.target.value.replace(/\D/g, ""))}
            />
          </div>
        ) : null}
      </fieldset>

      <button className="bc-button" type="submit" disabled={!valid}>
        {t.submit}
      </button>
    </form>
  );
}
