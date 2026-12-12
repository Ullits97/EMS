# Prisscenarier: besparelsen med elpriserne fra 2021–2025

Et hjemmebatteri tjener især på forskellen mellem dyre og billige timer i løbet af
døgnet. Hvordan priserne kommer til at svinge i fremtiden, er den største usikkerhed i
beregningen. Derfor viser beregneren – ud over det sædvanlige tal, der bygger på 2025 –
besparelsen, hvis fremtidens priser opfører sig som i et af de seneste fem år:

| Prisår | Bruges til | Kort note i widgeten |
|--------|-----------|----------------------|
| 2021 | spændet lav–høj | små udsving i døgnet, før energikrisen |
| 2022 | **kun til sammenligning** | energikrise – vises kun til sammenligning |
| 2023 | spændet lav–høj | roligt år efter energikrisen |
| 2024 | spændet lav–høj | store udsving og mange negative priser |
| 2025 | spændet lav–høj, = overskriften | referenceåret – samme tal som ovenfor |

- **Overskriften er uændret**: den bygger fortsat på 2025 (referenceåret), og 2025-kortet
  er præcis det almindelige resultat.
- **Spændet** "(lav–høj: X–Y kr./år)" under overskriften er mindste og største
  gennemsnitlige årlige besparelse (prisoptimeret styring, 2026–2040) over 2021, 2023,
  2024 og 2025.
- **2022** (energikrisen) regnes og vises, men i en separat række "Til sammenligning" og
  indgår ikke i spændet: året var et prischok, ikke et mønster, vi forventer at se igen.
- Scenarierne er **forudsætninger, ikke prognoser**, og står sådan i widgeten.

Tidligere (til og med `claude/clean-improvements` 1627ef4) var lav og høj syntetiske: hvert
kvarters afvigelse fra døgnets gennemsnit blev ganget med 0,8 og 1,2. Det er erstattet af
de faktiske prisår; faktor-konfigurationen er fjernet.

## Data (Energi Data Service, hentet 2026-12-12)

Kilde: Energi Data Service, `Elspotprices` (timepriser) og `DayAheadPrices` (15-minutters
priser fra 2025-10-01), prisområde DK1 og DK2:
<https://api.energidataservice.dk/dataset/Elspotprices> og
<https://api.energidataservice.dk/dataset/DayAheadPrices>. Hentet 2026-12-12 med
`python ingestion/price_volatility.py` (hentet første gang 2026-12-08 til
udsvingsstatistikken; tallene er identiske).

| År | Datasæt | Dækning (lokal tid) | Værdier |
|----|---------|---------------------|--------:|
| 2021 | Elspotprices | 2021-01-01 00:00 – 2021-12-31 23:00 | 8.760 timer |
| 2022 | Elspotprices | 2022-01-01 00:00 – 2022-12-31 23:00 | 8.760 timer |
| 2023 | Elspotprices | 2023-01-01 00:00 – 2023-12-31 23:00 | 8.760 timer |
| 2024 | Elspotprices | 2024-01-01 00:00 – 2024-12-31 23:00 | 8.784 timer (skudår) |
| 2025 | Elspotprices + DayAheadPrices | timer til 2025-09-30 23:00, kvarterer fra 2025-10-01 00:00 | referenceåret |

- 2021–2024 ligger i `data/reference/spot_history.parquet` (én række pr. UTC-time, kolonner
  DK1 og DK2, kr./kWh uden moms = offentliggjort DKK/MWh / 1000, 35.064 timer, 614 kB).
- 2025 er den eksisterende referenceserie `spot_dk1.parquet` / `spot_dk2.parquet`
  (15-minutters gitter, timepriser holdt flade over fire kvarterer til og med september,
  ægte 15-minutters priser fra oktober).
- Statistik pr. år (timebasis) ligger i `data/reference/price_volatility.json`.

## Metode

### 1. Kalender: ugedag mod ugedag

Batteriet styres efter døgnets prisprofil, og den afhænger af ugedagen (weekender er
billigere og fladere). Hvert historisk år lægges derfor på 2025-kalenderen, så ugedagene
passer:

- Referencedag *i* (dag 0 = 1. januar 2025, en onsdag) får priserne fra dag *i + s* i det
  historiske år. Forskydningen *s* er det hele antal dage mellem −3 og +3, der får
  ugedagene til at passe: 2021: −2, 2022: −3, 2023: +3, 2024: +2. Den 1. januar 2025 får
  altså priserne fra onsdag 6. januar 2021, onsdag 5. januar 2022, onsdag 4. januar 2023
  og onsdag 3. januar 2024.
- Dage, der falder uden for det historiske år (de første dage ved negativ *s*, de sidste
  ved positiv *s*), tages én uge længere inde i året (samme ugedag).
- **Skudåret 2024**: 29. februar 2024 er bare én dag mere i kildeåret. Dagene (ikke
  datoerne) følges ad, så efter skuddagen er datoforskydningen én dag mindre (+1 i stedet
  for +2).
- Kildeårets første dage (ved positiv *s*) eller sidste dage (ved negativ *s*) bruges
  ikke; fx bruges 1.–2. januar 2024 og 1.–3. januar 2023 ikke.
- **Inden for døgnet** bruges prisen for samme lokale klokkeslæt (hele timer).
- **Sommertid**: Referenceårets 23-timers døgn (30. marts 2025) springer timen 02–03 over.
  Referenceårets 25-timers døgn (26. oktober 2025) har timen 02–03 to gange; har kildedøgnet
  også to, bruges de i rækkefølge, ellers bruges kildedøgnets ene 02-time to gange. Mangler
  kildedøgnet timen 02–03 (marts-skiftet), bruges prisen fra 01–02. Med forskydningerne
  rammer 2021, 2022 og 2024's marts-skift og 2023 og 2024's oktober-skift præcis
  referenceårets skiftedage; de øvrige berører én time på én dag.
- **Opløsning**: 2021–2024 er timepriser, som holdes flade over timens fire kvarterer på
  beregnerens 15-minutters gitter. 2025 er referenceserien selv (15-minutters priser fra
  1. oktober).

### 2. Niveau: samme gennemsnitspris som 2025

Hvert historisk år ganges med én faktor, så dets **simple gennemsnit** over alle
kvarterer i året (tidsvægtet, ikke forbrugsvægtet) bliver lig 2025's gennemsnit:

    pris'[t] = pris[t] × (gennemsnit 2025 / gennemsnit for året)

- Valget af **simpelt gennemsnit**: det afhænger kun af prisdata, ikke af husstandens
  forbrugsprofil, så alle beregninger bruger samme prisår, og tallene kan genfindes i
  tabellen nedenfor. Et forbrugsvægtet gennemsnit ville give en ny serie for hver
  forbrugsprofil og flytte faktoren med få procent.
- Valget af **multiplikation** (frem for at lægge et fast beløb til): året beholder sit
  mønster og sine *relative* udsving. I et marked, hvor de dyre timer sættes af
  brændselspriser, følger udsvingene niveauet – i 2022 lå niveauet 2,5 gange og udsvingene
  2,4 gange over 2021. Multiplikationen fjerner den del, så scenarierne adskiller sig i
  **prismønster og udsving, ikke i prisniveau**. (Lagde man i stedet et fast beløb til,
  ville udsvingene være de rå værdier i kolonnen "Udsving rå" nedenfor, og 2022 ville
  ligge langt over alle andre år.)
- 2025 er uændret (faktor 1).

### Tal pr. år (efter kalender og niveau, som motoren bruger dem)

Spotpris i kr./kWh uden moms, tariffer og afgifter. *Udsving* = gennemsnit over døgn af
(snit af døgnets 4 dyreste timer − snit af de 4 billigste), målt på timebasis (kvarterer
midlet til timer). Udregnet med `python -m besscalc.historic_prices` (fra
`engine/src`).

| Område | År | Forskydning | Niveau rå | Faktor | Niveau efter | Udsving rå | Udsving efter | Negative kvarterer |
|--------|----|------------:|----------:|-------:|-------------:|-----------:|--------------:|-------------------:|
| DK1 | 2021 | −2 | 0,655 | 0,924 | 0,605 | 0,461 | 0,426 | 1,0 % |
| DK1 | 2022 | −3 | 1,638 | 0,370 | 0,605 | 1,119 | 0,414 | 0,3 % |
| DK1 | 2023 | +3 | 0,643 | 0,941 | 0,605 | 0,564 | 0,531 | 3,3 % |
| DK1 | 2024 | +2 | 0,529 | 1,145 | 0,605 | 0,593 | 0,679 | 4,2 % |
| DK1 | 2025 | 0 | 0,605 | 1,000 | 0,605 | 0,697 | 0,697 | 5,0 % |
| DK2 | 2021 | −2 | 0,654 | 0,942 | 0,616 | 0,520 | 0,490 | 0,3 % |
| DK2 | 2022 | −3 | 1,572 | 0,392 | 0,616 | 1,223 | 0,479 | 0,0 % |
| DK2 | 2023 | +3 | 0,602 | 1,023 | 0,616 | 0,588 | 0,602 | 2,6 % |
| DK2 | 2024 | +2 | 0,530 | 1,162 | 0,616 | 0,619 | 0,719 | 3,1 % |
| DK2 | 2025 | 0 | 0,616 | 1,000 | 0,616 | 0,720 | 0,720 | 3,0 % |

"Niveau rå" og "Udsving rå" er målt på den kalenderjusterede serie (derfor små afvigelser
fra kalenderårets tal i `price_volatility.json`, fx DK1 2022: 1,629 for kalenderåret).

Iagttagelser:

- Efter normaliseringen er **2021 og 2022 de roligste år** og **2024 og 2025 de mest
  urolige** – 2024 havde et lavt prisniveau (0,53 kr./kWh), så dets udsving svarer til
  2025's, når niveauet løftes til 2025.
- 2022 ligner efter normaliseringen 2021 (mønsteret var præget af gas-/kulpriser, ikke af
  vind og sol), og ligger derfor i den lave ende. Det vises alligevel kun til
  sammenligning: et krisemønster er ikke et rimeligt bud på fremtiden.
- Andelen af negative priser stiger år for år (sol og vind); den følger med mønsteret.

## Beregning (motor)

- Opt-in med `scenario.price_scenarios: true` i `/api/v1/simulate`. Uden feltet er svaret
  byte-identisk med før (goldens uændrede).
- 2025 er den almindelige beregning: tallene kopieres fra hovedresultatet.
- Hvert andet prisår regner styring A (selvforbrug) og B′ (prisoptimeret, med
  hovedberegningens slidomkostning) igen på årets priser – med samme tariffer, afgifter,
  moms, elaftale, forbrug, solceller, batteri og aldring som den almindelige beregning.
  Hvert prisår og hver styring ældes efter sine egne cyklusser. Optimal styring (beta)
  regnes ikke igen.
- Genbrug: PV/forbrug, afgiftsforløbet og A's plan og styring (A ser ikke på priser, så
  dens forløb deles af alle prisår) genbruges. Pr. prisår regnes kun B′'s plan (én pr.
  prisniveau i afgiftsforløbet), selve styringen og den vektoriserede afregning.
- Levetiden samples: første og sidste år i hvert afgiftsregime plus midten af lange
  regimer simuleres præcist (5 af 15 år), årene imellem interpoleres. Fejlen på
  levetidsbesparelsen er under 0,2 % (test `engine/tests/test_price_scenarios.py`). År 1
  regnes altid præcist.
- Cache: scenarierne gemmes pr. prisår i levetidscachen; nøglen indeholder ud over de
  fysiske input også `spot_history.parquet`'s identitet (sti, ændringstid, størrelse), så
  nye prisdata aldrig giver gamle tal.
- Resultatfelt `price_scenarios`: `reference_year`, `range_years`, `scenarios` (ét pr.
  prisår i stigende orden: `year`, `label_da`, `description_da`, `in_range`, `reference`,
  `normalisation_factor`, `daily_spread_dkk_kwh` og pr. styring `year1_savings_dkk`,
  `annual_savings_dkk_avg`, `npv_dkk`, `payback_years` – alle på overskriftsgrundlag, dvs.
  B′ skaleret med realismefaktoren), `exact_years`, `note_da` og `method_da` (den ene
  linje om metoden, som widgeten viser under kortene).
- Browser-demoen (`standalone/engine.js`) regner det samme; `standalone/build.py`
  eksporterer de kalender- og niveaujusterede år fra Python-motoren som én float64 pr. time
  (4 år × 2 områder × 8.760 timer = 0,56 MB, 0,75 MB som base64 i
  `reference-data.json`), så de to motorer bruger bit-identiske priser
  (`engine/tests/test_standalone_parity.py`).

## Eksempler (prisoptimeret styring, overskriftsgrundlag)

Golden b: DK1/N1, 6 kWp + 10 kWh, 45.000 kr.

| Prisår | Besparelse 2026 (år 1) | Gns. besparelse pr. år (2026–2040) | Nutidsværdi |
|--------|-----------------------:|-----------------------------------:|------------:|
| 2021 | 1.390 kr. | 2.423 kr. | −18.320 kr. |
| 2022 (kun sammenligning) | 1.456 kr. | 2.469 kr. | −17.791 kr. |
| 2023 | 1.642 kr. | 2.634 kr. | −15.928 kr. |
| 2024 | 1.835 kr. | 2.815 kr. | −13.889 kr. |
| 2025 (= overskriften) | 1.949 kr. | 2.899 kr. | −12.932 kr. |

Spænd: lav–høj 2.423–2.899 kr./år. (De syntetiske faktorer gav før 2.755 / 2.899 /
3.053 kr./år.)

Golden a: DK2/Radius, uden solceller, 10 kWh – hele gevinsten er prisforskelle:

| Prisår | Besparelse 2026 (år 1) | Gns. besparelse pr. år (2026–2040) | Nutidsværdi |
|--------|-----------------------:|-----------------------------------:|------------:|
| 2021 | 1.871 kr. | 1.638 kr. | −26.549 kr. |
| 2022 (kun sammenligning) | 1.786 kr. | 1.572 kr. | −27.313 kr. |
| 2023 | 1.980 kr. | 1.742 kr. | −25.387 kr. |
| 2024 | 2.178 kr. | 1.933 kr. | −23.261 kr. |
| 2025 (= overskriften) | 2.220 kr. | 1.972 kr. | −22.825 kr. |

Spænd: lav–høj 1.638–1.972 kr./år (før: 1.682 / 1.972 / 2.266).

**Konsekvens**: 2025 er det mest urolige af de fem år, så overskriften ligger i toppen af
spændet; der er ikke længere et "højt" scenarie over 2025. Det var en ekstrapolation, de
faktiske år ikke understøtter. Et helt år med 15-minutters priser vil sandsynligvis give
lidt større udsving end 2025 (4. kvartal 2025: top 16 − bund 16 kvarterer ca. 7 % over top
4 − bund 4 timer), men det er ikke med i spændet.

## Køretid

Målt 2026-12-12 på en delt maskine med 4 kerner (belastning ca. 1,5–2 fra andre jobs),
én kerne pr. kald:

| | Første kald (A, B′, C) | Opfølgende kald med prisscenarier |
|-|-----------------------:|----------------------------------:|
| Server, `/api/v1/simulate` (golden b-lignende, 3 batterier) | 3,0–3,5 s | 1,9–2,4 s |
| Motor direkte, golden a / golden b | 2,1–2,4 s / 2,6–3,4 s | 2,3–2,6 s / 2,3–2,5 s |
| Til sammenligning: de syntetiske lav/høj (2 scenarier) | | 1,0–1,3 s |
| Browser-demoen (Chromium, `standalone/`) | resultat vist efter 1,5–1,9 s | kortene 0,6–0,8 s senere |

Fire prisår i stedet for to scenarier fordobler omtrent arbejdet; det er B′'s planlægning
(3 prisniveauer pr. år) og styringen (5 præcise år pr. år), som allerede er
vektoriseret. Kalender- og niveaujusteringen koster ca. 0,3 s første gang pr. prisområde
og huskes derefter. Det opfølgende kald sendes først, når resultatet er vist; browser-
demoen venter nu to skærmbilleder, før den regner, så resultatet tegnes før scenarierne.

## Kendte begrænsninger

- Fem år er et kort grundlag, og den grønne omstilling kan både øge (mere sol og vind) og
  mindske (flere batterier og mere fleksibelt forbrug) udsvingene.
- Helligdage følger ikke med kalenderen (fx bruger 31. december 2025 priserne fra
  1. juledag 2024, og påsken falder på forskellige datoer).
- Ugedagsforskydningen flytter årstiden op til 3 dage (sol og vind følger ikke helt med
  forbruget i den forskudte kalender, men vejret var jo også et andet).
- Solcelleproduktion og forbrug er de samme i alle prisår (PVGIS-vejråret og 2025-
  forbrugsprofilen); kun priserne skifter.
- Tariffer, afgifter og elaftale er ens i alle prisår.
- Data opdateres ved at køre `python ingestion/price_volatility.py` (skriver
  `spot_history.parquet` og `price_volatility.json`); hvilke år der vises og deres noter
  står i `engine/src/besscalc/config/price_scenarios.yaml`.
