import { useRef, useState } from "react";
import { dkk, num } from "../format";
import { useT } from "../i18n";
import { DSOS, lookupPostcode, resolveSite } from "../postcode";
import type { BatterySpec, EvCharging, PVProduct } from "../types";
import { InfoTooltip } from "./InfoTooltip";
import { GridServicesOptIn } from "./GridServicesOptIn"; // grid-services hook
import { CapacityTariffCheckbox } from "./CapacityTariffCheckbox"; // capacity-tariff hook
import { MeterDataUpload } from "./MeterDataUpload"; // meter-data hook
import type { MeterSummary } from "../meterData"; // meter-data hook
import "../usability.css"; // usability hook: disabled look for replaced fields

export interface InputValues {
  postcode: number;
  dsoOverride?: string; // DSO id from the postcode dataset; undefined = postcode default
  annualKwh: number;
  profile: string;
  evCharging: EvCharging;
  hasPv: boolean;
  pvKwp: number;
  pvOrientation: "S" | "SE_SW" | "E_W";
  pvPriceDkk?: number;
  pvName?: string; // product name or "auto"; undefined in free-form fallback mode
  batteryName: string; // product name or "auto"
  batteryPriceDkk?: number; // override; only meaningful when batteryName !== "auto"
  gridServices?: boolean; // grid-services hook: opted in to the aggregator scenario
  capacityTariff?: boolean; // capacity-tariff hook: show the effektbetaling scenario
  meterSeries?: number[]; // meter-data hook: own meter data aligned to the reference year
  meterSummary?: MeterSummary; // meter-data hook: kept so "edit input" keeps the upload
}

interface Props {
  products: BatterySpec[];
  pvProducts: PVProduct[];
  onSubmit: (values: InputValues) => void;
  /** Prefill, e.g. restored from a shared link or a previous submit. */
  initialValues?: InputValues | null;
  gridServicesOffered?: boolean; // grid-services hook (tenant grid_services_offered)
  showCapacityTariff?: boolean; // capacity-tariff hook (tenant capacity_tariff_scenarios)
  meterDataReferenceYear?: number; // meter-data hook: set only when the tenant enables upload
}

type FieldId = "postcode" | "kwh" | "kwp" | "pvPrice" | "batteryPrice";

const FIELD_ORDER: FieldId[] = ["postcode", "kwh", "kwp", "pvPrice", "batteryPrice"];

const FIELD_INPUT_IDS: Record<FieldId, string> = {
  postcode: "bc-postcode",
  kwh: "bc-kwh",
  kwp: "bc-kwp",
  pvPrice: "bc-pv-price",
  batteryPrice: "bc-battery-price",
};

// `label` is a key into the i18n `households` dictionary.
const HOUSEHOLD_PRESETS = [
  { label: "apartment", kwh: 2000, profile: "base" },
  { label: "house", kwh: 4500, profile: "base" },
  { label: "house_ev", kwh: 8000, profile: "base_ev" },
  { label: "house_hp", kwh: 9000, profile: "base_hp" },
  { label: "house_ev_hp", kwh: 12500, profile: "base_ev_hp" },
] as const;

// Maps submitted values back onto the form's own state shape.
function presetFor(v: InputValues): { index: number; customKwh: string } {
  const exact = HOUSEHOLD_PRESETS.findIndex(
    (p) => p.kwh === v.annualKwh && p.profile === v.profile,
  );
  if (exact >= 0) return { index: exact, customKwh: "" };
  const sameProfile = HOUSEHOLD_PRESETS.findIndex((p) => p.profile === v.profile);
  return { index: sameProfile >= 0 ? sameProfile : 1, customKwh: String(v.annualKwh) };
}

export function InputStep({
  products,
  pvProducts,
  onSubmit,
  initialValues: init,
  gridServicesOffered, // grid-services hook
  showCapacityTariff, // capacity-tariff hook
  meterDataReferenceYear, // meter-data hook
}: Props) {
  const t = useT();
  const [gridServices, setGridServices] = useState(Boolean(init?.gridServices)); // grid-services hook
  const [capacityTariff, setCapacityTariff] = useState(Boolean(init?.capacityTariff)); // capacity-tariff hook
  const [meter, setMeter] = useState<MeterSummary | null>(init?.meterSummary ?? null); // meter-data hook
  const catalogPv = pvProducts.length > 0;
  // usability hook: own meter data replaces household type, kWh and EV charging
  const meterActive = Boolean(meterDataReferenceYear && meter);
  const initPreset = init ? presetFor(init) : { index: 1, customKwh: "" };
  const initBattery = init ? products.find((p) => p.name === init.batteryName) : undefined;

  const [postcodeText, setPostcodeText] = useState(init ? String(init.postcode) : "");
  const [dsoOverride, setDsoOverride] = useState(init?.dsoOverride ?? "");
  const [presetIndex, setPresetIndex] = useState(initPreset.index);
  const [customKwh, setCustomKwh] = useState<string>(initPreset.customKwh);
  const [showCustomKwh, setShowCustomKwh] = useState(initPreset.customKwh !== "");
  const [evCharging, setEvCharging] = useState<EvCharging>(init?.evCharging ?? "evening");
  const [hasPv, setHasPv] = useState(init?.hasPv ?? false);
  const [pvKwp, setPvKwp] = useState(init ? String(init.pvKwp) : "6");
  const [pvOrientation, setPvOrientation] = useState<"S" | "SE_SW" | "E_W">(
    init?.pvOrientation ?? "S",
  );
  const [pvPrice, setPvPrice] = useState(init?.pvPriceDkk != null ? String(init.pvPriceDkk) : "");
  const [pvName, setPvName] = useState(init?.pvName ?? (catalogPv ? "auto" : ""));
  const [batteryName, setBatteryName] = useState(initBattery ? initBattery.name : "auto");
  const [batteryPrice, setBatteryPrice] = useState(
    initBattery ? String(init?.batteryPriceDkk ?? initBattery.price_dkk_installed) : "",
  );

  const [attempted, setAttempted] = useState(false);
  const [touched, setTouched] = useState<Record<string, boolean>>({});
  const formRef = useRef<HTMLFormElement>(null);

  const postcode = parseInt(postcodeText, 10);
  const site = postcodeText.length === 4 ? resolveSite(postcode, dsoOverride || null) : null;
  const defaultDso = site ? lookupPostcode(postcode)?.dso : undefined;

  const preset = HOUSEHOLD_PRESETS[presetIndex];
  const presetHasEv = preset.profile.includes("ev");
  const annualKwh = customKwh ? parseFloat(customKwh) : preset.kwh;
  const kwp = parseFloat(pvKwp);

  const errors: Partial<Record<FieldId, string>> = {};
  if (postcodeText.length === 0) errors.postcode = t.errPostcodeMissing;
  else if (postcodeText.length < 4) errors.postcode = t.errPostcodeShort;
  else if (!site) errors.postcode = t.errPostcodeUnknown;
  if (!meterActive && customKwh && !(annualKwh > 0 && annualKwh < 100000)) errors.kwh = t.errKwh;
  if (hasPv && !catalogPv && !(kwp > 0 && kwp <= 50)) errors.kwp = t.errKwp;
  if (hasPv && pvPrice && !(parseFloat(pvPrice) > 0)) errors.pvPrice = t.errPrice;
  if (batteryName !== "auto" && batteryPrice && !(parseFloat(batteryPrice) > 0)) {
    errors.batteryPrice = t.errPrice;
  }

  const shown = (field: FieldId): string | undefined =>
    attempted || touched[field] || (field === "postcode" && postcodeText.length === 4)
      ? errors[field]
      : undefined;
  // Skip blur-validation when focus is heading to the submit button: the
  // error appearing would shift the button between mousedown and mouseup and
  // swallow the click. Submit validates everything anyway.
  const touch = (field: FieldId) => (e: React.FocusEvent) => {
    const next = e.relatedTarget as HTMLElement | null;
    if (next && next.getAttribute("type") === "submit") return;
    setTouched((prev) => ({ ...prev, [field]: true }));
  };
  const errorProps = (field: FieldId, hintId?: string) => {
    const message = shown(field);
    const describedBy = [message ? `bc-err-${field}` : null, hintId].filter(Boolean).join(" ");
    return {
      "aria-invalid": message ? true : undefined,
      "aria-describedby": describedBy || undefined,
      onBlur: touch(field),
    };
  };
  const errorText = (field: FieldId) => {
    const message = shown(field);
    return message ? (
      <p className="bc-error bc-field-error" id={`bc-err-${field}`}>
        {message}
      </p>
    ) : null;
  };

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
    setAttempted(true);
    const firstInvalid = FIELD_ORDER.find((f) => errors[f]);
    if (firstInvalid) {
      formRef.current?.querySelector<HTMLElement>(`#${FIELD_INPUT_IDS[firstInvalid]}`)?.focus();
      return;
    }
    const pvPriceValue = pvPrice ? parseFloat(pvPrice) : undefined;
    const batteryPriceValue =
      batteryName !== "auto" && batteryPrice ? parseFloat(batteryPrice) : undefined;
    onSubmit({
      postcode,
      dsoOverride: dsoOverride || undefined,
      annualKwh,
      profile: preset.profile,
      evCharging,
      hasPv,
      pvKwp: kwp,
      pvOrientation,
      pvPriceDkk: hasPv ? pvPriceValue : undefined,
      pvName: hasPv && catalogPv ? pvName : undefined,
      batteryName,
      batteryPriceDkk: batteryPriceValue,
      ...(gridServicesOffered && gridServices ? { gridServices: true } : {}), // grid-services hook
      ...(showCapacityTariff && capacityTariff ? { capacityTariff: true } : {}), // capacity-tariff hook
      ...(meterDataReferenceYear && meter
        ? { meterSeries: meter.series, meterSummary: meter } // meter-data hook
        : {}),
    });
  }

  return (
    <form className="bc-form" onSubmit={submit} noValidate ref={formRef}>
      <fieldset className="bc-fieldset">
        <legend className="bc-legend">{t.legendHome}</legend>

        <div className="bc-field">
          <div className="bc-label-row">
            <label className="bc-label" htmlFor="bc-postcode">
              {t.postcode}
            </label>
            <InfoTooltip id="bc-tip-postcode" label={t.postcodeTipLabel}>
              {t.postcodeTip}
            </InfoTooltip>
          </div>
          <input
            id="bc-postcode"
            className="bc-input"
            inputMode="numeric"
            maxLength={4}
            autoComplete="postal-code"
            placeholder={t.postcodePlaceholder}
            value={postcodeText}
            onChange={(e) => {
              setPostcodeText(e.target.value.replace(/\D/g, "").slice(0, 4));
              setDsoOverride("");
            }}
            {...errorProps("postcode", site ? "bc-postcode-hint" : undefined)}
          />
          {site ? (
            <p className="bc-hint" id="bc-postcode-hint">
              {t.gridArea(site.label)}
            </p>
          ) : null}
          {site?.approximated ? (
            <p className="bc-hint bc-hint-warning" role="status">
              {t.siteApproxNote(site.dsoName, site.tariffName)}
            </p>
          ) : null}
          {errorText("postcode")}
        </div>

        {site && defaultDso ? (
          <div className="bc-field">
            <label className="bc-label" htmlFor="bc-dso">
              {t.dso}
              <InfoTooltip id="bc-tip-dso" label={t.dsoTipLabel}>
                {t.dsoTip}
              </InfoTooltip>
            </label>
            <select
              id="bc-dso"
              className="bc-input"
              value={dsoOverride}
              onChange={(e) => setDsoOverride(e.target.value)}
            >
              <option value="">{t.dsoFromPostcode(defaultDso.name)}</option>
              {DSOS.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.name}
                  {d.tariff ? "" : ` ${t.dsoApproximatedSuffix}`}
                </option>
              ))}
            </select>
          </div>
        ) : null}

        <div className="bc-field">
          <label className="bc-label" htmlFor="bc-household">
            {t.household}
          </label>
          <select
            id="bc-household"
            className="bc-input"
            disabled={meterActive} // usability hook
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

        {presetHasEv ? (
          <div className="bc-field">
            <label className="bc-label" htmlFor="bc-ev-charging">
              {t.evCharging}
              <InfoTooltip id="bc-tip-ev-charging" label={t.evChargingTipLabel}>
                {t.evChargingTip}
              </InfoTooltip>
            </label>
            <select
              id="bc-ev-charging"
              className="bc-input"
              disabled={meterActive} // usability hook
              value={evCharging}
              onChange={(e) => setEvCharging(e.target.value as EvCharging)}
            >
              <option value="evening">{t.evChargingOptions.evening}</option>
              <option value="night">{t.evChargingOptions.night}</option>
            </select>
          </div>
        ) : null}

        <div className="bc-field">
          {showCustomKwh ? (
            <>
              <label className="bc-label" htmlFor="bc-kwh">
                {t.customKwh}
              </label>
              <input
                id="bc-kwh"
                className="bc-input"
                disabled={meterActive} // usability hook
                autoFocus
                inputMode="numeric"
                placeholder={String(preset.kwh)}
                value={customKwh}
                onChange={(e) => setCustomKwh(e.target.value.replace(/\D/g, ""))}
                {...errorProps("kwh")}
              />
              {errorText("kwh")}
            </>
          ) : (
            <button
              type="button"
              className="bc-disclosure"
              disabled={meterActive} // usability hook
              onClick={() => setShowCustomKwh(true)}
            >
              {t.customKwhToggle}
            </button>
          )}
        </div>

        {meterDataReferenceYear ? ( // meter-data hook
          <MeterDataUpload
            referenceYear={meterDataReferenceYear}
            hasPv={hasPv}
            value={meter}
            onChange={setMeter}
          />
        ) : null}
      </fieldset>

      <fieldset className="bc-fieldset">
        <legend className="bc-legend">{t.legendPv}</legend>

        <div className="bc-field">
          <label className="bc-check">
            <input type="checkbox" checked={hasPv} onChange={(e) => setHasPv(e.target.checked)} />{" "}
            {t.hasPv}
          </label>
        </div>

        {hasPv && catalogPv ? (
          <>
            <div className="bc-row">
              <div className="bc-field">
                <div className="bc-label-row">
                  <label className="bc-label" htmlFor="bc-pv">
                    {t.pvSystem}
                  </label>
                  <InfoTooltip id="bc-tip-pv" label={t.recommendTipLabel}>
                    {t.pvRecommendTip}
                  </InfoTooltip>
                </div>
                <select
                  id="bc-pv"
                  className="bc-input"
                  value={pvName}
                  onChange={(e) => selectPv(e.target.value)}
                >
                  <option value="auto">{t.recommend}</option>
                  {pvProducts.map((p) => (
                    <option key={p.name} value={p.name}>
                      {p.name} — {num(p.kwp, 1)} kWp · {t.installed(dkk(p.price_dkk_installed))}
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
                <div className="bc-label-row">
                  <label className="bc-label" htmlFor="bc-pv-price">
                    {t.installedPrice}
                  </label>
                  <InfoTooltip id="bc-tip-pv-price" label={t.pvPriceTipLabel}>
                    {t.catalogPriceTip}
                  </InfoTooltip>
                </div>
                <input
                  id="bc-pv-price"
                  className="bc-input"
                  inputMode="numeric"
                  value={pvPrice}
                  onChange={(e) => setPvPrice(e.target.value.replace(/\D/g, ""))}
                  {...errorProps("pvPrice")}
                />
                {errorText("pvPrice")}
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
                  {...errorProps("kwp")}
                />
                {errorText("kwp")}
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
              <div className="bc-label-row">
                <label className="bc-label" htmlFor="bc-pv-price">
                  {t.pvPriceOptional}
                </label>
                <InfoTooltip id="bc-tip-pv-price-freeform" label={t.pvPriceTipLabel}>
                  {t.pvPriceFreeformTip}
                </InfoTooltip>
              </div>
              <input
                id="bc-pv-price"
                className="bc-input"
                inputMode="numeric"
                placeholder={t.pvPricePlaceholder}
                value={pvPrice}
                onChange={(e) => setPvPrice(e.target.value.replace(/\D/g, ""))}
                {...errorProps("pvPrice")}
              />
              {errorText("pvPrice")}
            </div>
          </>
        ) : null}
      </fieldset>

      <fieldset className="bc-fieldset">
        <legend className="bc-legend">{t.legendBattery}</legend>

        <div className="bc-field">
          <div className="bc-label-row">
            <label className="bc-label" htmlFor="bc-battery">
              {t.battery}
            </label>
            <InfoTooltip id="bc-tip-battery" label={t.recommendTipLabel}>
              {t.batteryRecommendTip}
            </InfoTooltip>
          </div>
          <select
            id="bc-battery"
            className="bc-input"
            value={batteryName}
            onChange={(e) => selectBattery(e.target.value)}
          >
            <option value="auto">{t.recommend}</option>
            {products.map((p) => (
              <option key={p.name} value={p.name}>
                {p.name} — {num(p.capacity_kwh, 1)} kWh ·{" "}
                {t.installed(dkk(p.price_dkk_installed))}
              </option>
            ))}
          </select>
        </div>

        {batteryName !== "auto" ? (
          <div className="bc-field">
            <div className="bc-label-row">
              <label className="bc-label" htmlFor="bc-battery-price">
                {t.installedPrice}
              </label>
              <InfoTooltip id="bc-tip-battery-price" label={t.batteryPriceTipLabel}>
                {t.catalogPriceTip}
              </InfoTooltip>
            </div>
            <input
              id="bc-battery-price"
              className="bc-input"
              inputMode="numeric"
              value={batteryPrice}
              onChange={(e) => setBatteryPrice(e.target.value.replace(/\D/g, ""))}
              {...errorProps("batteryPrice")}
            />
            {errorText("batteryPrice")}
          </div>
        ) : null}
      </fieldset>

      {gridServicesOffered ? ( // grid-services hook
        <GridServicesOptIn checked={gridServices} onChange={setGridServices} />
      ) : null}

      {showCapacityTariff ? ( // capacity-tariff hook
        <CapacityTariffCheckbox checked={capacityTariff} onChange={setCapacityTariff} />
      ) : null}

      <button className="bc-button" type="submit">
        {t.submit}
      </button>
    </form>
  );
}
