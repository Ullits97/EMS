# CO₂-effekt af batteriet

Beregneren viser, hvor meget batteriet ændrer CO₂-udledningen fra husstandens
elforbrug i år 1. Denne side beskriver data, metode og begrænsninger.

## Kort fortalt

- **Data:** Energinets miljødeklaration pr. time for 2025, DK1 og DK2
  (gennemsnitlig CO₂ pr. forbrugt kWh, import fra udlandet medregnet).
- **Metode:** CO₂ = elimport fra nettet × CO₂-intensitet i samme time, summeret
  over året – med og uden batteri (samme solceller). Forskellen er batteriets
  effekt.
- **Kun import tæller** (standard). Batteriets tab ved op- og afladning er med,
  fordi de giver mere import. Solgt solcellestrøm krediteres ikke.
- **Kun år 1**, beregnet med 2025-intensiteterne. Vi fremskriver ikke
  intensiteten.
- **Gennemsnit, ikke marginal.** Den reelle effekt i elsystemet kan være
  anderledes (se [Begrænsninger](#begrænsninger)).

## Data

| | |
|---|---|
| Datasæt | `DeclarationGridEmission` (Declaration Grid Emission), Energinet |
| URL | https://api.energidataservice.dk/dataset/DeclarationGridEmission |
| Dokumentation | https://www.energidataservice.dk/tso-electricity/DeclarationGridEmission, https://energinet.dk/el/gron-el/eldeklarationer |
| Felt | `CO2PerkWh` [g CO₂ pr. forbrugt kWh] |
| Brændselsfordeling | `FuelAllocationMethod = "125%"` (Energinets standard for deklarationen: varme fra kraftvarme regnes produceret med 125 % virkningsgrad) |
| Version | `Final` (8.759 timer pr. område) – én time findes kun som `Preliminary` og er brugt derfra |
| Opløsning | 1 time; i beregneren holdes hver time konstant over 4 × 15 min |
| Periode | 2025-01-01 00:00 – 2025-12-31 23:00 dansk tid (8.760 timer), samme referenceår som spotpriserne |
| Hentet | 2026-12-08 (datasættets metadata senest opdateret 2026-11-24) |
| Fil | `data/reference/co2_intensity.parquet`, kolonner `co2_g_per_kwh_dk1`, `co2_g_per_kwh_dk2` |
| Script | `python ingestion/fetch_co2.py [--year 2025]` |

Nøgletal for 2025 (`Final`, 125 %-metoden, simpelt gennemsnit over timerne):

| | DK1 | DK2 |
|---|---|---|
| Gennemsnit | 65,9 g/kWh | 40,9 g/kWh |
| Laveste time | 3,5 g/kWh | 7,2 g/kWh |
| Højeste time | 340,6 g/kWh | 309,2 g/kWh |

Ifølge Energinet er importen medregnet i `CO2PerkWh`, og tab i transmissions-
og distributionsnettet er lagt på via datasættets T- og D-faktorer. Biogen CO₂
fra biomasse tæller ikke med (den står separat i `CO2originPerkWh`), som i den
officielle deklaration.

Energinet skriver på datasættet, at beregningsmetoden er ændret i forbindelse
med overgangen til DataHub 3.0 (gennemført 24. november). Tallene ovenfor er
dem, API'et leverede 2026-12-08.

### Hvorfor ikke `CO2Emis` / `CO2EmisProg`?

`CO2Emis` (5-minutters værdier) og `CO2EmisProg` (prognose) er også
*gennemsnitlige* intensiteter – ikke marginale – men de er foreløbige
realtidsestimater ("initial data, for more updated emission, please see
Declaration Grid Emission"). For 2025 ligger `CO2Emis` i gennemsnit på 84,6
g/kWh (DK1) og 50,3 g/kWh (DK2), altså en del over den endelige deklaration. Til
en beregning bagudrettet på et helt år er den endelige deklaration det bedste
og mest dokumenterbare grundlag. Energi Data Service har ikke et datasæt med
marginale udledninger.

## Metode

For hvert 15-minutters trin *t* i referenceåret og hver styring (Selvforbrug,
Prisoptimeret, Optimal (beta)):

```
CO₂ uden batteri   = Σ max(forbrug_t − sol_t, 0) × intensitet_t
CO₂ med batteri    = Σ import_t(med batteri)    × intensitet_t
Ændring            = CO₂ med batteri − CO₂ uden batteri   (negativ = mindre CO₂)
```

`import_t` er nøjagtig den import, som simuleringen bogfører for året
(`simulate.account_year`, samme tal som elregningen bygger på). Batteriet
eksporterer aldrig til nettet, så det kan kun ændre importen ved

1. at bruge eget solcelleoverskud senere (mindre import, mindre salg),
2. at lade fra nettet i én time og aflade i en anden (tidsflytning),
3. tab ved op- og afladning (mere import ved netopladning, mindre salg ved
   solopladning).

### Valg: kun import

Standardtallet (`change_kg`) tæller kun import. Det er husstandens egen
"CO₂ fra elnettet" – samme afgrænsning som en klimaopgørelse af elforbruget
(scope 2, lokationsbaseret). Tab på netopladning er med, fordi de er en del af
importen.

Med solceller giver dette tal batteriet æren for, at husstanden selv bruger sin
solcellestrøm i stedet for at sælge den. For elsystemet som helhed er den
strøm ikke forsvundet – den ville ellers være solgt og brugt af andre. Derfor
beregnes også en følsomhed (`change_kg_export_credited`), hvor solgt strøm
fratrækkes med samme intensitet:

```
Ændring, eksport krediteret = Δ Σ (import_t − eksport_t) × intensitet_t
```

Her tæller også tabet på solopladet strøm (mindre salg). Widgeten viser
importtallet som hovedtal og nævner det krediterede tal, når de afviger, så
batteriet ikke fremstår grønnere, end det er.

### Strategier og realismefaktor

Prisoptimeret og Optimal styring bruger den simulerede kørsel. Realismefaktoren
skalerer kun økonomien (kroner), ikke de fysiske strømme, og indgår derfor ikke
i CO₂-tallet.

### År 1, ingen fremskrivning

Tallene gælder år 1 (2026) med 2025-intensiteterne, fordi både spotpriser og
CO₂ er fra samme referenceår, så sammenhængen mellem billige og grønne timer er
den faktisk observerede. Elsystemet bliver grønnere år for år, så effekten i
kroner og CO₂ kan ikke uden videre ganges op over batteriets levetid. Vi viser
derfor ikke et levetidstal.

## Eksempler (2025-data)

| Tilfælde | Uden batteri | Selvforbrug | Prisoptimeret | Optimal (beta) |
|---|---|---|---|---|
| Golden a: ingen sol, 4.500 kWh, DK2, 10 kWh | 187 kg | 0 kg | −7,3 kg (eksport krediteret: −7,3) | – |
| Golden b: 6 kWp sol, 5.500 kWh m. elbil, DK1, 10 kWh | 287 kg | −109,6 kg (−3,7) | −118,8 kg (−15,3) | −107,0 kg (−1,8) |
| Ingen sol, 4.500 kWh, DK1, 10 kWh, 85 % virkningsgrad | 300 kg | 0 kg | **+9,0 kg** | – |

- Uden solceller flytter den prisoptimerede styring forbrug til billige timer,
  som i 2025 ofte også var timer med meget vind og lav CO₂. Selvom importen
  stiger med batteriets tab (ca. 260 kWh/år i golden a), falder CO₂ lidt.
- Med et mindre effektivt batteri kan tabet veje tungere end gevinsten ved at
  lade i grønnere timer, og så **stiger** udledningen. Det siger widgeten
  direkte.
- Med solceller (golden b) kommer næsten hele faldet i import-CO₂ fra egen
  solcellestrøm. Krediteres eksporten, er effekten kun 2–15 kg om året.

## Begrænsninger

- **Gennemsnit vs. marginal.** Deklarationen fordeler årets udledning på al
  forbrugt strøm i timen. Når et batteri flytter forbrug, er det i praksis de
  værker, der skrues op eller ned (fx fossile værker i ind- eller udland, eller
  vind der ellers ville blive nedreguleret), der ændrer sig. Den marginale udledning
  kan være både højere og lavere end gennemsnittet, og både størrelse og
  fortegn af batteriets reelle effekt kan derfor være anderledes. Energinet
  publicerer ingen marginale tal, og vi opfinder dem ikke.
- **Ét referenceår.** 2025 var et bestemt vejr- og prisår. Andre år giver
  andre tal.
- **Timeværdier.** Intensiteten er pr. time; spotpriserne er pr. 15 min fra
  1. oktober 2025. Variationer inden for timen er ikke med.
- **Kun drift.** CO₂ fra at producere batteriet (og solcellerne) er ikke
  medregnet.

## Teknik

- Engine: `engine/src/besscalc/co2.py` (resultatblok `co2`), bogføring i
  `simulate.account_year` (`YearRun.co2_import_kg` / `co2_export_kg`), også for
  Optimal styring (`dispatch/optimal.settle_year`).
- Resultatfelter (`SimulationResult.co2`, udeladt hvis datafilen mangler):
  `data_year`, `price_area`, `avg_intensity_g_per_kwh`, `without_battery_kg`,
  `without_pv_kg` og pr. styring `with_battery_kg`, `change_kg`,
  `change_kg_export_credited`, `import_change_kwh`, `losses_kwh`.
- Standalone-demoen får intensiteterne som datakolonnerne `co2_DK1`/`co2_DK2`
  (`standalone/build.py`); `standalone/engine.js` regner identisk
  (paritetstest `test_standalone_parity.py`).
- Widget: `widget/src/components/Co2Card.tsx`, tekster i `widget/src/co2.ts`.
