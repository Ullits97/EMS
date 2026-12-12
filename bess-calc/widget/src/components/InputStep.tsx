import { useCallback, useEffect, useState } from "react";
import { num } from "../format";
import type { OverviewDraft } from "../advanced/prefill";
import { mapPostcode } from "../postcode";
import type { BatterySpec, PVProduct } from "../types";
import { InfoTooltip } from "./InfoTooltip";
import { type PvChoice, PvOwnershipRadios } from "./PvOwnershipRadios";
import { contractErrors, type ContractDraft, EMPTY_CONTRACT } from "../contract"; // electricity-contract hook
import { ContractFieldset } from "./ContractFieldset";
import { EloverblikUpload } from "./EloverblikUpload"; // eloverblik hook
import type { CustomLoadFields } from "../eloverblik/request";
import { AncillaryToggle } from "./AncillaryToggle"; // ancillary hook

export interface InputValues {
  postcode: number;
  annualKwh: number;
  profile: string;
  hasPv: boolean;
  pvKwp: number;
  pvOrientation: "S" | "SE_SW" | "E_W";
  pvPriceDkk?: number;
  pvName?: string; // product name or "auto"; undefined in free-form fallback mode
  pvOwnership?: "existing" | "considering"; // existing-solar hook
  batteryName: string; // product name or "auto"
  batteryPriceDkk?: number; // override; only meaningful when batteryName !== "auto"
  contract?: ContractDraft; // electricity-contract hook: "Din elaftale" (optional)
  customLoad?: CustomLoadFields; // eloverblik hook: own metered consumption
  ancillary?: boolean; // ancillary hook: "Systemydelser via aggregator"
}

interface Props {
  products: BatterySpec[];
  pvProducts: PVProduct[];
  onSubmit: (values: InputValues) => void;
  onDraft?: (draft: OverviewDraft) => void; // advanced-prefill hook: reports the current inputs
}

const HOUSEHOLD_PRESETS = [
  { label: "Lejlighed (2.000 kWh/år)", kwh: 2000, profile: "base" },
  { label: "Hus uden elbil/varmepumpe (4.500 kWh/år)", kwh: 4500, profile: "base" },
  { label: "Hus med elbil (8.000 kWh/år)", kwh: 8000, profile: "base_ev" },
  { label: "Hus med varmepumpe (9.000 kWh/år)", kwh: 9000, profile: "base_hp" },
  { label: "Hus med elbil og varmepumpe (12.500 kWh/år)", kwh: 12500, profile: "base_ev_hp" },
];

export function InputStep({ products, pvProducts, onSubmit, onDraft }: Props) {
  // existing-solar: owners enter their own kWp (no catalog, no price)
  const [pvChoice, setPvChoice] = useState<PvChoice>("none");
  const pvExisting = pvChoice === "existing";
  const catalogPv = pvProducts.length > 0 && !pvExisting;

  const [postcodeText, setPostcodeText] = useState("");
  const [presetIndex, setPresetIndex] = useState(1);
  const [customKwh, setCustomKwh] = useState<string>("");
  const [showCustomKwh, setShowCustomKwh] = useState(false);
  const hasPv = pvChoice !== "none";
  const [pvKwp, setPvKwp] = useState("6");
  const [pvOrientation, setPvOrientation] = useState<"S" | "SE_SW" | "E_W">("S");
  const [pvPrice, setPvPrice] = useState("");
  const [pvName, setPvName] = useState(pvProducts.length > 0 ? "auto" : "");
  const [batteryName, setBatteryName] = useState("auto");
  const [batteryPrice, setBatteryPrice] = useState("");
  const [contract, setContract] = useState<ContractDraft>(EMPTY_CONTRACT); // electricity-contract hook
  // eloverblik hook: uploaded consumption replaces the household preset
  const [customLoad, setCustomLoad] = useState<{ fields: CustomLoadFields; annualKwh: number } | null>(null);
  const onCustomLoad = useCallback((fields: CustomLoadFields | null, annual: number | null) => {
    setCustomLoad(fields && annual ? { fields, annualKwh: annual } : null);
  }, []);
  const [ancillary, setAncillary] = useState(false); // ancillary hook

  const postcode = parseInt(postcodeText, 10);
  const site = Number.isFinite(postcode) ? mapPostcode(postcode) : null;
  const postcodeInvalid = postcodeText.length === 4 && !site;

  const preset = HOUSEHOLD_PRESETS[presetIndex];
  const annualKwh = customKwh ? parseFloat(customKwh) : preset.kwh;
  const kwp = parseFloat(pvKwp.replace(",", ".")); // shown with decimal comma

  const valid =
    site !== null &&
    annualKwh > 0 &&
    annualKwh < 100000 &&
    (!hasPv || !catalogPv || pvName === "auto" || !pvPrice || parseFloat(pvPrice) > 0) &&
    (!hasPv || catalogPv || (kwp > 0 && kwp <= 50)) &&
    (batteryName === "auto" || !batteryPrice || parseFloat(batteryPrice) > 0) &&
    Object.keys(contractErrors(contract, hasPv)).length === 0; // electricity-contract hook

  // advanced-prefill hook: the installer's Avanceret tab starts from these inputs.
  useEffect(() => {
    onDraft?.({
      postcodeText,
      annualKwh,
      profile: preset.profile,
      pvChoice,
      pvKwpText: pvKwp,
      pvOrientation,
      pvName: hasPv && catalogPv ? pvName : undefined,
      pvPriceText: pvPrice,
      batteryName,
      batteryPriceText: batteryPrice,
      contract, // electricity-contract hook
    });
  }, [onDraft, postcodeText, annualKwh, preset.profile, pvChoice, pvKwp, pvOrientation, hasPv, catalogPv, pvName, pvPrice, batteryName, batteryPrice, contract]);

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
      annualKwh: customLoad ? Math.round(customLoad.annualKwh) : annualKwh,
      profile: preset.profile,
      hasPv,
      pvKwp: kwp,
      pvOrientation,
      pvPriceDkk: hasPv && !pvExisting ? pvPriceValue : undefined,
      pvName: hasPv && catalogPv ? pvName : undefined,
      pvOwnership: hasPv ? pvChoice : undefined,
      batteryName,
      batteryPriceDkk: batteryPriceValue,
      contract, // electricity-contract hook
      customLoad: customLoad?.fields,
      ...(ancillary ? { ancillary: true } : {}), // ancillary hook
    });
  }

  return (
    <form className="bc-form" onSubmit={submit}>
      <fieldset className="bc-fieldset">
        <legend className="bc-legend">Om din bolig</legend>

        <div className="bc-field">
          <label className="bc-label" htmlFor="bc-postcode">
            Postnummer
            <InfoTooltip id="bc-tip-postcode" label="Forklaring: postnummer">
              Postnummeret bestemmer dit netselskab og elprisområde (DK1/DK2), som
              påvirker tariffer og elpris i beregningen.
            </InfoTooltip>
          </label>
          <input
            id="bc-postcode"
            className="bc-input"
            inputMode="numeric"
            maxLength={4}
            placeholder="fx 8000"
            value={postcodeText}
            onChange={(e) => setPostcodeText(e.target.value.replace(/\D/g, ""))}
          />
          {site ? <p className="bc-hint">Netområde: {site.label}</p> : null}
          {postcodeInvalid ? <p className="bc-error">Ukendt postnummer.</p> : null}
        </div>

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

        <div className="bc-field">
          {showCustomKwh ? (
            <>
              <label className="bc-label" htmlFor="bc-kwh">
                Årsforbrug (kWh) — valgfrit, overstyrer husstandstypen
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
              Kender du dit præcise årsforbrug? Angiv det her →
            </button>
          )}
          {customLoad ? (
            <p className="bc-hint">Husstandstype og årsforbrug erstattes af dit eget forbrug fra filen.</p>
          ) : null}
        </div>
        <EloverblikUpload pvChoice={pvChoice} onChange={onCustomLoad} /* eloverblik hook */ />
      </fieldset>

      <fieldset className="bc-fieldset">
        <legend className="bc-legend">Solceller</legend>

        <PvOwnershipRadios value={pvChoice} onChange={setPvChoice} />

        {hasPv && catalogPv ? (
          <>
            <div className="bc-row">
              <div className="bc-field">
                <label className="bc-label" htmlFor="bc-pv">
                  Solcelleanlæg
                  <InfoTooltip id="bc-tip-pv" label="Forklaring: anbefal størrelse">
                    Beregneren afprøver alle solcellestørrelser i kataloget og vælger den,
                    der giver den højeste nutidsværdi for hele pakken (solceller og
                    batteri tilsammen).
                  </InfoTooltip>
                </label>
                <select
                  id="bc-pv"
                  className="bc-input"
                  value={pvName}
                  onChange={(e) => selectPv(e.target.value)}
                >
                  <option value="auto">Anbefal størrelse (bedste økonomi)</option>
                  {pvProducts.map((p) => (
                    <option key={p.name} value={p.name}>
                      {p.name} — {num(p.kwp)} kWp ·{" "}
                      {p.price_dkk_installed.toLocaleString("da-DK")} kr. installeret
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
                <label className="bc-label" htmlFor="bc-pv-price">
                  Installeret pris (kr.)
                  <InfoTooltip id="bc-tip-pv-price" label="Forklaring: solcellepris">
                    Forudfyldt med katalogprisen — ret den, hvis du vil tilpasse tilbuddet
                    til kunden.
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
                  Solcelleanlæg (kWp)
                </label>
                <input
                  id="bc-kwp"
                  className="bc-input"
                  inputMode="decimal"
                  value={pvKwp}
                  onChange={(e) =>
                    setPvKwp(e.target.value.replace(/[^0-9.,]/g, "").replace(".", ","))
                  }
                />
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

            {!pvExisting ? ( // existing-solar: sunk cost, no price input
            <div className="bc-field">
              <label className="bc-label" htmlFor="bc-pv-price">
                Installeret pris for solcelleanlæg (kr.) — valgfrit
                <InfoTooltip id="bc-tip-pv-price-freeform" label="Forklaring: solcellepris">
                  Angiv prisen for at se om solceller alene betaler sig, uafhængigt af
                  batteriet.
                </InfoTooltip>
              </label>
              <input
                id="bc-pv-price"
                className="bc-input"
                inputMode="numeric"
                placeholder="fx 54000"
                value={pvPrice}
                onChange={(e) => setPvPrice(e.target.value.replace(/\D/g, ""))}
              />
            </div>
            ) : null}
          </>
        ) : null}
      </fieldset>

      <fieldset className="bc-fieldset">
        <legend className="bc-legend">Batteri</legend>

        <div className="bc-field">
          <label className="bc-label" htmlFor="bc-battery">
            Batteri
            <InfoTooltip id="bc-tip-battery" label="Forklaring: anbefal størrelse">
              Beregneren afprøver alle batteristørrelser i kataloget og vælger den, der
              giver den højeste nutidsværdi (NPV) over batteriets levetid. Står solceller
              også på "anbefal størrelse", afprøves alle kombinationer samlet.
            </InfoTooltip>
          </label>
          <select
            id="bc-battery"
            className="bc-input"
            value={batteryName}
            onChange={(e) => selectBattery(e.target.value)}
          >
            <option value="auto">Anbefal størrelse (bedste økonomi)</option>
            {products.map((p) => (
              <option key={p.name} value={p.name}>
                {p.name} — {num(p.capacity_kwh)} kWh ·{" "}
                {p.price_dkk_installed.toLocaleString("da-DK")} kr. installeret
              </option>
            ))}
          </select>
        </div>

        {batteryName !== "auto" ? (
          <div className="bc-field">
            <label className="bc-label" htmlFor="bc-battery-price">
              Installeret pris (kr.)
              <InfoTooltip id="bc-tip-battery-price" label="Forklaring: batteripris">
                Forudfyldt med katalogprisen — ret den, hvis du vil tilpasse tilbuddet til
                kunden.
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

        <AncillaryToggle checked={ancillary} onChange={setAncillary} priceArea={site?.price_area ?? null} />
      </fieldset>

      <ContractFieldset value={contract} onChange={setContract} hasPv={hasPv} /* electricity-contract hook */ />

      <button className="bc-button" type="submit" disabled={!valid}>
        Beregn besparelse
      </button>
    </form>
  );
}
