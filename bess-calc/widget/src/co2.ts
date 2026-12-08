// Danish texts for the CO₂ card (engine: co2.py, docs/co2.md). Kept free of
// React so the wording rules are unit-tested directly.
import type { Co2Summary } from "./types";

// Below this the effect is reported as "stort set ingen" rather than a number.
export const CO2_NEUTRAL_KG = 1;

export interface Co2Texts {
  tone: "less" | "more" | "neutral";
  headline: string;
  details: string[];
  others: string | null;
  source: string;
}

const finite = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);

export function kg(v: number): string {
  const r = Math.round(Math.abs(v));
  return `${r.toLocaleString("da-DK")} kg`;
}

// Signed short form for the comparison line, e.g. "−110 kg", "+9 kg", "±0 kg".
export function signedKg(v: number): string {
  if (Math.abs(v) < CO2_NEUTRAL_KG) return "±0 kg";
  return `${v < 0 ? "−" : "+"}${kg(v)}`;
}

function percentOf(part: number, whole: number): string | null {
  if (!(whole > 0)) return null;
  const p = (Math.abs(part) / whole) * 100;
  if (p < 1) return "under 1 %";
  return `ca. ${Math.round(p).toLocaleString("da-DK")} %`;
}

/**
 * Texts for one strategy's year-1 CO₂ effect, or null when the result has no
 * (usable) CO₂ block — e.g. an older engine or a server without the dataset.
 */
export function co2Texts(
  co2: Co2Summary | null | undefined,
  strategy: string,
  hasPv: boolean,
  year1Label: string,
  shortNames: Record<string, string>,
): Co2Texts | null {
  const eff = co2?.strategies?.[strategy];
  if (!co2 || !eff) return null;
  const change = eff.change_kg;
  const base = co2.without_battery_kg;
  if (!finite(change) || !finite(base)) return null;
  const losses = finite(eff.losses_kwh) ? eff.losses_kwh : 0;
  const lossText = `ca. ${Math.round(losses).toLocaleString("da-DK")} kWh`;

  let tone: Co2Texts["tone"];
  let headline: string;
  const details: string[] = [];
  if (change <= -CO2_NEUTRAL_KG) {
    tone = "less";
    headline = hasPv
      ? `Med batteriet falder CO₂ fra din elimport med ca. ${kg(change)} om året.`
      : `Batteriet flytter dit forbrug til timer med ca. ${kg(change)} mindre CO₂ om året.`;
  } else if (change >= CO2_NEUTRAL_KG) {
    tone = "more";
    headline = `Batteriet øger CO₂ fra din elimport med ca. ${kg(change)} om året.`;
    details.push(
      `Batteriet taber ${lossText} om året ved op- og afladning, og strømmen i de timer, ` +
        "hvor det lader fra nettet, er ikke grøn nok til at opveje tabet.",
    );
  } else {
    tone = "neutral";
    headline = "Batteriet ændrer stort set ikke CO₂ fra din elimport (under 1 kg om året).";
  }

  const pct = percentOf(change, base);
  if (tone !== "neutral" && pct) {
    details.push(
      `Det svarer til ${pct} af CO₂ fra din elimport uden batteri (ca. ${kg(base)} om året).`,
    );
  }
  if (tone === "less" && losses >= 1) {
    details.push(`Batteriets tab ved op- og afladning (${lossText} om året) er regnet med.`);
  }
  // With PV most of the import cut is own solar power kept instead of sold:
  // say so, and give the export-credited (grid-wide) figure next to it.
  const credited = eff.change_kg_export_credited;
  if (hasPv && tone === "less" && finite(credited) && Math.abs(credited - change) >= CO2_NEUTRAL_KG) {
    const net =
      credited <= -CO2_NEUTRAL_KG
        ? `sparer batteriet ca. ${kg(credited)} CO₂ om året`
        : credited >= CO2_NEUTRAL_KG
          ? `øger batteriet CO₂ med ca. ${kg(credited)} om året`
          : "gør batteriet stort set ingen forskel for CO₂";
    const share = Math.abs(credited) < Math.abs(change) / 2 ? "Det meste" : "En del";
    details.push(
      `${share} skyldes, at du selv bruger din solcellestrøm i stedet for at sælge den. ` +
        `Tæller man også den solcellestrøm med, som så ikke kommer ud på elnettet, ${net}.`,
    );
  }

  const others = Object.keys(shortNames)
    .filter((key) => key !== strategy && finite(co2.strategies?.[key]?.change_kg))
    .map((key) => `${shortNames[key]} ${signedKg(co2.strategies[key].change_kg)}`);

  const area = co2.price_area ? ` (${co2.price_area})` : "";
  const source =
    `Beregnet for ${year1Label} med Energinets gennemsnitlige CO₂-udledning pr. time i ` +
    `${co2.data_year}${area}. Den faktiske effekt i elsystemet (de værker, der reelt ` +
    "skrues op eller ned, når forbrug flyttes) kan være en anden.";

  return {
    tone,
    headline,
    details,
    others: others.length ? `Andre styringer: ${others.join(" · ")}` : null,
    source,
  };
}
