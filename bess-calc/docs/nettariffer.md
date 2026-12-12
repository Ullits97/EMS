# Nettariffer (netselskaber) pr. år

Beregneren regner med 15 år (2026–2040). Indtil nu blev netselskabets
2026-tarif brugt i alle år. Nu er nettariffen **årsafhængig**, på samme måde
som Energinets tariffer og elafgiften: hvert år bruger den tarif, der er
offentliggjort for netop det år, og år uden offentliggjort tarif bruger den
seneste kendte tarif, fastholdt i faste priser (2026-priser, ligesom spotpriser
og elafgift).

Alle satser er C-kunde-tariffer (private husstande) i DKK/kWh ekskl. moms.
Satserne er tjekket den **2026-12-08**.

## Kilder

| Kilde | URL | Hentet |
|---|---|---|
| Energi Data Service, `DatahubPricelist` (Energinets offentlige kopi af DataHubs prisliste) | <https://api.energidataservice.dk/dataset/DatahubPricelist?start=2026-01-01&filter={"GLN_Number":["<GLN>"]}> | 2026-12-08 |
| Radius: "Oversigt over tariffer og abonnementer pr. 1. januar 2027" | <https://radiuselnet.dk/wp-content/uploads/Oversigt-over-tariffer-og-abonnementer-pr.-1.-januar-2027_Radius.pdf> | 2026-12-08 |
| Radius: "Oversigt over tariffer og abonnementer pr. 1. april 2026" | <https://radiuselnet.dk/wp-content/uploads/Oversigt-over-tariffer-og-abonnementer-pr.-1.-april-2026_Radius.pdf> | 2026-12-08 |
| Radius: nyhed "Høj elpris er årsag til tarifstigning" (28. oktober 2026) | <https://radiuselnet.dk/hoej-elpris-er-aarsag-til-tarifstigning/> | 2026-12-08 |
| Radius: "Effektbetaling – en ny tariferingsmetode for større kunder" | <https://radiuselnet.dk/effektbetaling-en-ny-tariferingsmetode-for-stoerre-kunder/> | 2026-12-08 |
| Cerius: "Oversigt over tariffer og abonnementer pr. 1. januar 2027" | <https://cerius.dk/wp-content/uploads/sites/3/Oversigt-over-tariffer-og-abonnementer-pr.-1.-januar-2027_Cerius.pdf> | 2026-12-08 |
| Cerius: prisside "Vi justerer vores priser" (stigning fra 1/1 2027) | <https://cerius.dk/priser/alle/> | 2026-12-08 |
| Forsyningstilsynet / Green Power Denmark om Tarifmodel 3.0 og egenproducenter (kun set som søgeresultat; forsyningstilsynet.dk kunne ikke hentes fra dette miljø) | <https://forsyningstilsynet.dk/Media/638937066803158278/Bilag%201%20-%20Udkast%20til%20tilkendegivelse%20for%20tarifering%20af%20lavsp%C3%A6ndingstilsluttede%20egenproducenter.pdf>, <https://www.tekniq.dk/media/5vcphc0j/2_tariffer-for-brug-af-eldistributionsnettet.pdf> | 2026-12-08 |

n1.dk afviste forespørgsler fra dette miljø (HTTP 403). For N1 er DataHubs
prisliste derfor den primære kilde.

## Satser i beregningen

Tidsbånd for alle tre selskaber og begge år: lavlast 00–06, højlast 06–17 og
21–24, spidslast 17–21 (lokal tid). Bekræftet af timekolonnerne Price1–24 i
DataHub.

| Netselskab | År | Vinter lav / høj / spids | Sommer lav / høj / spids | Vinter-måneder | Indfødningstarif | Status |
|---|---|---|---|---|---|---|
| Radius (GLN 5790000705689, `DT_C_01`) | 2026 | 0,106175 / 0,318524 / 0,955573 | 0,106175 / 0,159262 / 0,414082 | okt–mar | 0,004158 | offentliggjort |
| Radius | 2027 | 0,115933 / 0,3478 / 1,043399 | 0,115933 / 0,1739 / 0,452139 | okt–mar | 0,004307 | offentliggjort (PDF + DataHub) |
| N1 (N1 A/S - 131, GLN 5790001089030, `CD`) | 2026 | 0,087854 / 0,263563 / 0,79069 | 0,087854 / 0,131782 / 0,342632 | okt–mar | 0,011157 | offentliggjort |
| N1 | 2027 | 0,098327 / 0,29498 / 0,884941 | 0,098327 / 0,14749 / 0,383474 | **nov–apr** | 0,017757 | offentliggjort (DataHub) |
| Cerius (GLN 5790000705184, `30TR_C_ET`) | 2026 | 0,115336 / 0,346008 / 1,038025 | 0,115336 / 0,173004 / 0,449811 | okt–mar | 0,008429 | offentliggjort |
| Cerius | 2027 | 0,123319 / 0,369957 / 1,109871 | 0,123319 / 0,184978 / 0,480944 | okt–mar | 0,009838 | offentliggjort (PDF + DataHub) |
| Alle | 2028–2040 | 2027-satserne | 2027-satserne | som 2027 | som 2027 | **antagelse** (fastholdt realt) |

Kontrol mod prisbladene (øre/kWh ekskl. moms, C-kunde): Radius 2027 viser
11,59 / 34,78 / 104,34 (vinter) og 11,59 / 17,39 / 45,21 (sommer),
indfødning 0,43. Cerius 2027 viser 12,33 / 37,00 / 110,99 og
12,33 / 18,50 / 48,09, indfødning 0,98. Begge stemmer med DataHub.
Radius' nyhed angiver vintertariffen inkl. moms: spidslast 119,45 → 130,42
øre/kWh fra 1. januar 2027 (ca. +9 %, årsag: højere omkostninger til nettab).

## Strukturelle ændringer

- **N1 flytter sommerperioden til maj–oktober fra 2027.** I DataHub har N1
  A/S - 131 vintersatser fra 1/4 til 1/5 2027, sommersatser fra 1/5 til
  31/10 2027 og vintersatser igen fra 1/11 2027 (rækken løber til 29/2 2028).
  N1 A/S - 344 (GLN 5790000611003) har også vintersatser i april 2027. N1 A/S
  - 016 (GLN 5790002502699) viser stadig sommer fra 1/4 2027; det netområde
  bruges ikke i beregningen. Ændringen er **modelleret** (vinter = nov–apr i
  N1's 2027-tarif og de følgende år). N1's egen hjemmeside kunne ikke læses,
  så der findes ingen pressemeddelelse som kilde.
  Rækkerne omkring sommertid (fx 1/4–1/5 og 31/10–1/11 2027) har tidsbåndene
  forskudt én time i Price1–24. Det tolkes som en kodningsfejl omkring
  sommertid, ikke som nye tidsbånd, fordi rækken 1/5–31/10 (også i sommertid)
  har de normale tidsbånd.
- **Radius og Cerius** ændrer kun satserne fra 1/1 2027, ikke tidsbånd eller
  sæsoner. DataHub-rækkerne for 2027 løber indtil videre kun til 6/6 2027.
  Prisbladet "pr. 1. januar 2027" gælder, indtil det ændres, så oktober–december
  2027 bruger prisbladets vintersatser.
- **Effektbetaling** (betaling pr. kW) gælder hos Radius/Cerius for kunder på
  10 kV og derover (B-høj og A), siden 1. januar 2025. Den gælder ikke
  C-kunder og indgår derfor ikke.
- **Tarifmodel 3.0** (Green Power Denmark, godkendt af Forsyningstilsynet
  25. marts 2022) kan bruges af netselskaberne til og med 2027. En efterfølger
  ("Tarifmodel 4.0") er nævnt i et udkast fra Forsyningstilsynet, men der er
  ikke offentliggjort satser, tidsbånd eller datoer. Derfor gættes der ikke:
  2027-tariffen holdes fast.
- **Egenproducentbidrag** for lavspændingskunder (Green Power Denmarks metode,
  godkendt af Forsyningstilsynet 24. juni 2025; Radius 2027: 170,19 DKK/kW/år
  for C-kunder) er en fast betaling pr. kW installeret produktion. Den
  afhænger ikke af, hvordan batteriet styres, og indgår ikke. Det gør faste
  abonnementer heller ikke.

## Regel for år uden offentliggjort tarif

Scenarieindstilling `scenario.dso_tariff_rule` (API):

| Værdi | Betydning |
|---|---|
| ikke sat / `published_then_flat` (standard) | Offentliggjort tarif for årets eget år; ellers den seneste offentliggjorte tarif, fastholdt i faste priser. |
| `first_year_flat` | År 1's tarif (2026) i alle år. Det er den tidligere regel, og den giver præcis de tidligere tal. |

2027-satserne er nominelle priser og bruges uden deflatering, ligesom
Energinets 2027-tariffer.

## Det viser resultatet

- Forudsætningslisten har en linje, fx *"Nettarif (N1): offentliggjorte
  tariffer for 2026 og 2027; fra 2028 er 2027-tariffen fastholdt i faste
  priser (antagelse – senere tariffer er ikke offentliggjort). Fra 2027
  gælder sommertariffen i maj–oktober (før april–september)."*
- `dso_tariff_years` i resultatet: for hvert år `{year, tariff_year, known}`.
  `known` er `true`, når året bruger sin egen offentliggjorte tarif.

## Effekt (golden-cases)

Det påvirker kun år 2 og frem; år 1 (2026) er uændret.

| Case | Felt | Før | Efter |
|---|---|---|---|
| b (6 kWp + 10 kWh, DK1/N1) | Prisoptimeret, gns. besparelse pr. år (lav / høj) | 2.836,47 / 2.878,71 kr. | 2.891,23 / 2.934,56 kr. |
| b | Prisoptimeret NPV | −13.605,21 kr. | −13.005,40 kr. |
| b | Optimal (beta), gns. besparelse pr. år (lav / høj) | 3.031,07 / 3.061,32 kr. | 3.087,69 / 3.118,55 kr. |
| b | Selvforbrug, gns. besparelse pr. år | 2.456,36 kr. | 2.501,24 kr. |
| a (uden PV, DK2/Radius) | Prisoptimeret, gns. besparelse pr. år (lav / høj) | 1.909,36 / 2.121,51 kr. | 1.970,77 / 2.189,74 kr. |
| a | Netomkostning uden batteri, levetid | 143.947,66 kr. | 146.199,25 kr. |

## Ikke verificeret / åbne punkter

- Nettariffer fra 2028 er ikke offentliggjort (antagelse: 2027 fastholdt).
- N1's sæsonskifte er kun set i DataHub (n1.dk kunne ikke hentes), og det
  016-netområde viser stadig det gamle skift.
- Januar–marts 2026 havde Radius og Cerius stadig 2025-tariffen. Modellen
  bruger 2026-prisbladet (fra 1/4) for hele 2026, som før.
- Energinets balancetarif for produktion (salgssiden) falder til 0,0042 i
  2027, men den er ikke årsafhængig i modellen. Det hører ikke under
  netselskabet.
