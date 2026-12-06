import { useRef, useState } from "react";
import { num } from "../format";
import { DSOS, lookupPostcode, resolveSite } from "../postcode";
import type { BatterySpec, EvCharging, PVProduct } from "../types";
import { InfoTooltip } from "./InfoTooltip";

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
}

interface Props {
  products: BatterySpec[];
  pvProducts: PVProduct[];
  onSubmit: (values: InputValues) => void;
  /** Prefill, e.g. restored from a shared link or a previous submit. */
  initialValues?: InputValues | null;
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

const HOUSEHOLD_PRESETS = [
  { label: "Lejlighed (2.000 kWh/år)", kwh: 2000, profile: "base" },
  { label: "Hus uden elbil/varmepumpe (4.500 kWh/år)", kwh: 4500, profile: "base" },
  { label: "Hus med elbil (8.000 kWh/år)", kwh: 8000, profile: "base_ev" },
  { label: "Hus med varmepumpe (9.000 kWh/år)", kwh: 9000, profile: "base_hp" },
  { label: "Hus med elbil og varmepumpe (12.500 kWh/år)", kwh: 12500, profile: "base_ev_hp" },
];

// Maps submitted values back onto the form's own state shape.
function presetFor(v: InputValues): { index: number; customKwh: string } {
  const exact = HOUSEHOLD_PRESETS.findIndex(
    (p) => p.kwh === v.annualKwh && p.profile === v.profile,
  );
  if (exact >= 0) return { index: exact, customKwh: "" };
  const sameProfile = HOUSEHOLD_PRESETS.findIndex((p) => p.profile === v.profile);
  return { index: sameProfile >= 0 ? sameProfile : 1, customKwh: String(v.annualKwh) };
}

export function InputStep({ products, pvProducts, onSubmit, initialValues: init }: Props) {
  const catalogPv = pvProducts.length > 0;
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
  if (postcodeText.length === 0) errors.postcode = "Indtast dit postnummer (4 cifre).";
  else if (postcodeText.length < 4) errors.postcode = "Postnummeret skal have 4 cifre.";
  else if (!site) {
    errors.postcode =
      "Ukendt postnummer. Beregneren dækker danske postnumre (ikke Færøerne og Grønland).";
  }
  if (customKwh && !(annualKwh > 0 && annualKwh < 100000)) {
    errors.kwh = "Angiv et årsforbrug mellem 1 og 99.999 kWh.";
  }
  if (hasPv && !catalogPv && !(kwp > 0 && kwp <= 50)) {
    errors.kwp = "Angiv anlæggets størrelse mellem 0,1 og 50 kWp.";
  }
  if (hasPv && pvPrice && !(parseFloat(pvPrice) > 0)) {
    errors.pvPrice = "Prisen skal være større end 0 kr.";
  }
  if (batteryName !== "auto" && batteryPrice && !(parseFloat(batteryPrice) > 0)) {
    errors.batteryPrice = "Prisen skal være større end 0 kr.";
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
    setTouched((t) => ({ ...t, [field]: true }));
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
    });
  }

  return (
    <form className="bc-form" onSubmit={submit} noValidate ref={formRef}>
      <fieldset className="bc-fieldset">
        <legend className="bc-legend">Om din bolig</legend>

        <div className="bc-field">
          <div className="bc-label-row">
            <label className="bc-label" htmlFor="bc-postcode">
              Postnummer
            </label>
            <InfoTooltip id="bc-tip-postcode" label="Forklaring: postnummer">
              Postnummeret bestemmer dit netselskab og elprisområde (DK1/DK2), som påvirker tariffer
              og elpris i beregningen.
            </InfoTooltip>
          </div>
          <input
            id="bc-postcode"
            className="bc-input"
            inputMode="numeric"
            maxLength={4}
            autoComplete="postal-code"
            placeholder="fx 8000"
            value={postcodeText}
            onChange={(e) => {
              setPostcodeText(e.target.value.replace(/\D/g, "").slice(0, 4));
              setDsoOverride("");
            }}
            {...errorProps("postcode", site ? "bc-postcode-hint" : undefined)}
          />
          {site ? (
            <p className="bc-hint" id="bc-postcode-hint">
              Netområde: {site.label}
            </p>
          ) : null}
          {site?.note ? (
            <p className="bc-hint bc-hint-warning" role="status">
              {site.note}
            </p>
          ) : null}
          {errorText("postcode")}
        </div>

        {site && defaultDso ? (
          <div className="bc-field">
            <label className="bc-label" htmlFor="bc-dso">
              Netselskab
              <InfoTooltip id="bc-tip-dso" label="Forklaring: netselskab">
                Netselskabet er gættet ud fra postnummeret og kan være forkert nær
                grænserne mellem netområder. Du finder dit netselskab på elregningen.
              </InfoTooltip>
            </label>
            <select
              id="bc-dso"
              className="bc-input"
              value={dsoOverride}
              onChange={(e) => setDsoOverride(e.target.value)}
            >
              <option value="">Ud fra postnummer ({defaultDso.name})</option>
              {DSOS.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.name}
                  {d.tariff ? "" : " (tilnærmet)"}
                </option>
              ))}
            </select>
          </div>
        ) : null}

        <div className="bc-field">
          <label className="bc-label" htmlFor="bc-household">
            Husstandstype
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
                {p.label}
              </option>
            ))}
          </select>
        </div>

        {presetHasEv ? (
          <div className="bc-field">
            <label className="bc-label" htmlFor="bc-ev-charging">
              Opladning af elbil
              <InfoTooltip id="bc-tip-ev-charging" label="Forklaring: opladning af elbil">
                Hvornår lader elbilen typisk? Lader den, når du kommer hjem, falder
                forbruget i de dyre aftentimer, hvor batteriet skal dække mest. Med smart
                natladning flyttes opladningen til de billige nattetimer.
              </InfoTooltip>
            </label>
            <select
              id="bc-ev-charging"
              className="bc-input"
              value={evCharging}
              onChange={(e) => setEvCharging(e.target.value as EvCharging)}
            >
              <option value="evening">Om aftenen ved hjemkomst (ca. kl. 17–22)</option>
              <option value="night">Smart natladning (billige nattetimer)</option>
            </select>
          </div>
        ) : null}

        <div className="bc-field">
          {showCustomKwh ? (
            <>
              <label className="bc-label" htmlFor="bc-kwh">
                Årsforbrug (kWh) — valgfrit, overstyrer husstandstypen
              </label>
              <input
                id="bc-kwh"
                className="bc-input"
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
            <button type="button" className="bc-disclosure" onClick={() => setShowCustomKwh(true)}>
              Kender du dit præcise årsforbrug? Angiv det her →
            </button>
          )}
        </div>
      </fieldset>

      <fieldset className="bc-fieldset">
        <legend className="bc-legend">Solceller</legend>

        <div className="bc-field">
          <label className="bc-check">
            <input type="checkbox" checked={hasPv} onChange={(e) => setHasPv(e.target.checked)} />{" "}
            Jeg har (eller får) solceller
          </label>
        </div>

        {hasPv && catalogPv ? (
          <>
            <div className="bc-row">
              <div className="bc-field">
                <div className="bc-label-row">
                  <label className="bc-label" htmlFor="bc-pv">
                    Solcelleanlæg
                  </label>
                  <InfoTooltip id="bc-tip-pv" label="Forklaring: anbefal størrelse">
                    Beregneren afprøver alle solcellestørrelser i kataloget og vælger den, der giver
                    den højeste nutidsværdi for hele pakken (solceller og batteri tilsammen).
                  </InfoTooltip>
                </div>
                <select
                  id="bc-pv"
                  className="bc-input"
                  value={pvName}
                  onChange={(e) => selectPv(e.target.value)}
                >
                  <option value="auto">Anbefal størrelse (bedste økonomi)</option>
                  {pvProducts.map((p) => (
                    <option key={p.name} value={p.name}>
                      {p.name} — {num(p.kwp, 1)} kWp · {num(p.price_dkk_installed)} kr. installeret
                    </option>
                  ))}
                </select>
              </div>
              <div className="bc-field">
                <label className="bc-label" htmlFor="bc-orient">
                  Orientering
                </label>
                <select
                  id="bc-orient"
                  className="bc-input"
                  value={pvOrientation}
                  onChange={(e) => setPvOrientation(e.target.value as "S" | "SE_SW" | "E_W")}
                >
                  <option value="S">Syd</option>
                  <option value="SE_SW">Sydøst/Sydvest</option>
                  <option value="E_W">Øst/Vest</option>
                </select>
              </div>
            </div>

            {pvName !== "auto" ? (
              <div className="bc-field">
                <div className="bc-label-row">
                  <label className="bc-label" htmlFor="bc-pv-price">
                    Installeret pris (kr.)
                  </label>
                  <InfoTooltip id="bc-tip-pv-price" label="Forklaring: solcellepris">
                    Forudfyldt med katalogprisen — ret den, hvis du vil tilpasse tilbuddet til
                    kunden.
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
                  Solcelleanlæg (kWp)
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
                  Orientering
                </label>
                <select
                  id="bc-orient"
                  className="bc-input"
                  value={pvOrientation}
                  onChange={(e) => setPvOrientation(e.target.value as "S" | "SE_SW" | "E_W")}
                >
                  <option value="S">Syd</option>
                  <option value="SE_SW">Sydøst/Sydvest</option>
                  <option value="E_W">Øst/Vest</option>
                </select>
              </div>
            </div>

            <div className="bc-field">
              <div className="bc-label-row">
                <label className="bc-label" htmlFor="bc-pv-price">
                  Installeret pris for solcelleanlæg (kr.) — valgfrit
                </label>
                <InfoTooltip id="bc-tip-pv-price-freeform" label="Forklaring: solcellepris">
                  Angiv prisen for at se om solceller alene betaler sig, uafhængigt af batteriet.
                </InfoTooltip>
              </div>
              <input
                id="bc-pv-price"
                className="bc-input"
                inputMode="numeric"
                placeholder="fx 54000"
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
        <legend className="bc-legend">Batteri</legend>

        <div className="bc-field">
          <div className="bc-label-row">
            <label className="bc-label" htmlFor="bc-battery">
              Batteri
            </label>
            <InfoTooltip id="bc-tip-battery" label="Forklaring: anbefal størrelse">
              Beregneren afprøver alle batteristørrelser i kataloget og vælger den, der giver den
              højeste nutidsværdi (NPV) over batteriets levetid. Står solceller også på "anbefal
              størrelse", afprøves alle kombinationer samlet.
            </InfoTooltip>
          </div>
          <select
            id="bc-battery"
            className="bc-input"
            value={batteryName}
            onChange={(e) => selectBattery(e.target.value)}
          >
            <option value="auto">Anbefal størrelse (bedste økonomi)</option>
            {products.map((p) => (
              <option key={p.name} value={p.name}>
                {p.name} — {num(p.capacity_kwh, 1)} kWh · {num(p.price_dkk_installed)} kr.
                installeret
              </option>
            ))}
          </select>
        </div>

        {batteryName !== "auto" ? (
          <div className="bc-field">
            <div className="bc-label-row">
              <label className="bc-label" htmlFor="bc-battery-price">
                Installeret pris (kr.)
              </label>
              <InfoTooltip id="bc-tip-battery-price" label="Forklaring: batteripris">
                Forudfyldt med katalogprisen — ret den, hvis du vil tilpasse tilbuddet til kunden.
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

      <button className="bc-button" type="submit">
        Beregn besparelse
      </button>
    </form>
  );
}
