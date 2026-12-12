# Prisscenarier: lav / middel / høj prisvolatilitet

Et hjemmebatteri tjener især på forskellen mellem dyre og billige timer i løbet af
døgnet. Hvor store de forskelle bliver i fremtiden, er den største usikkerhed i
beregningen. Derfor viser beregneren – ud over det sædvanlige tal – besparelsen i tre
scenarier:

| Scenarie | Faktor på døgnets prisudsving | Begrundelse |
|----------|-------------------------------|-------------|
| Lav      | 0,8 | som det roligste år efter energikrisen (2023) |
| Middel   | 1,0 | referenceåret 2025 uændret (= det tal, der hidtil er vist) |
| Høj      | 1,2 | stigningen fra 2023 til 2025 (×1,22–1,23) fortsætter én gang til |

Scenarierne er **forudsætninger, ikke prognoser**, og står sådan i widgeten.

## Data (Energi Data Service, hentet 2026-12-08)

Kilde: Energi Data Service, `Elspotprices` (timepriser, til og med 2025-09-30 23:00) og
`DayAheadPrices` (15-minutters priser fra 2025-10-01 00:00), prisområde DK1 og DK2,
<https://api.energidataservice.dk/dataset/Elspotprices> og
<https://api.energidataservice.dk/dataset/DayAheadPrices>. Hentet 2026-12-08 med
`python ingestion/price_volatility.py`; tallene ligger i
`data/reference/price_volatility.json`.

Alle tal er spotpris i kr./kWh uden moms, tariffer og afgifter, målt på **timebasis**
(15-minutters priserne fra oktober 2025 er midlet til timer, så alle år er
sammenlignelige). Lokal tid (Europe/Copenhagen).

- *Niveau*: gennemsnitlig timepris.
- *Std.*: standardafvigelse på alle årets timepriser.
- *Maks–min*: gennemsnit over døgn af (dyreste time − billigste time).
- *Top 4 − bund 4*: gennemsnit over døgn af (snit af de 4 dyreste timer − snit af de 4
  billigste). Det mål passer bedst til et batteri på ca. 2 timers fuld effekt og er
  grundlaget for faktorerne.
- *Døgn-std.*: gennemsnit over døgn af standardafvigelsen inden for døgnet.
- *Rel. 2025*: Top 4 − bund 4 i forhold til 2025.

| Område | År | Niveau | Std. | Maks–min | Top 4 − bund 4 | Døgn-std. | Negative timer | Rel. 2025 |
|--------|----|-------:|-----:|---------:|---------------:|----------:|---------------:|----------:|
| DK1 | 2021 | 0,66 | 0,48 | 0,56 | 0,46 | 0,165 | 1,0 % | 0,66 |
| DK1 | 2022 | 1,63 | 1,08 | 1,33 | 1,11 | 0,395 | 0,4 % | 1,60 |
| DK1 | 2023 | 0,65 | 0,36 | 0,69 | 0,57 | 0,200 | 3,2 % | 0,81 |
| DK1 | 2024 | 0,53 | 0,37 | 0,74 | 0,59 | 0,210 | 4,3 % | 0,85 |
| DK1 | 2025 | 0,61 | 0,38 | 0,85 | 0,70 | 0,249 | 5,0 % | 1,00 |
| DK2 | 2021 | 0,65 | 0,50 | 0,62 | 0,52 | 0,188 | 0,3 % | 0,72 |
| DK2 | 2022 | 1,56 | 1,12 | 1,44 | 1,22 | 0,434 | 0,1 % | 1,69 |
| DK2 | 2023 | 0,61 | 0,37 | 0,72 | 0,59 | 0,210 | 2,6 % | 0,82 |
| DK2 | 2024 | 0,53 | 0,39 | 0,78 | 0,62 | 0,219 | 3,1 % | 0,86 |
| DK2 | 2025 | 0,62 | 0,39 | 0,89 | 0,72 | 0,257 | 3,0 % | 1,00 |

Iagttagelser:

- **2022 er en udligger** (energikrisen): niveau og udsving var 1,6–1,7 gange 2025.
  Det bruges ikke som scenarie – det var et prischok, ikke et varigt mønster. Også 2021
  er præget af krisens begyndelse i andet halvår (stigende niveau), mens udsvingene inden
  for døgnet var de mindste i perioden.
- Efter krisen er udsvingene vokset år for år (2023 → 2024 → 2025: +5 % og +18 % i DK1),
  mens niveauet har ligget nogenlunde stabilt (0,53–0,65 kr./kWh). Andelen af negative
  timer er steget.
- **15-minutters day-ahead fra 1. oktober 2025**: Nord Pool/Energinet skiftede til
  15-minutters priser. For 4. kvartal 2025 er "top 16 − bund 16 kvarterer" ca. 7 % større
  end "top 4 − bund 4 timer" på de samme priser (DK1 0,52 mod 0,49; DK2 0,59 mod 0,55), og
  maks–min ca. 27–29 % større. Beregnerens referenceår har timepriser jan.–sep. og
  15-minutters priser okt.–dec. Et helt år med 15-minutters priser vil derfor give lidt
  større udsving end 2025 – det er en af grundene til, at høj-scenariet ligger over 2025.

## Sådan laves scenarierne

Referenceårets spotpriser (2025, 15-minutters gitter) transformeres døgn for døgn (lokal
tid):

    spot'[t] = døgnets gennemsnit + faktor × (spot[t] − døgnets gennemsnit)

- Hvert døgns gennemsnitspris (niveauet) er uændret; kun udsvinget omkring det skaleres.
  Dermed skaleres alle udsvingsmål ovenfor (maks–min, top 4 − bund 4, døgn-std.) med
  præcis faktoren. Med faktor 0,8 bliver top 4 − bund 4 i referenceserien 0,57 kr./kWh
  i DK1 – praktisk taget 2023-niveauet (0,57).
- Niveauet skaleres ikke: efter krisen har niveauet svinget mindre end udsvingene
  (±15 %), og batteriets gevinst afhænger først og fremmest af forskellene. En ændring i
  niveauet ville mest flytte værdien af egen solcellestrøm og blande to effekter sammen.
- Bivirkning: større udsving giver flere negative priser (DK1: 1 % af kvartererne ved
  faktor 0,8, 5 % ved 1,0 og 12 % ved 1,2), og omvendt. Det er en naturlig følge af, at
  dagens billigste timer kommer længere ned.
- Tariffer, afgifter, moms, forbrug, solceller, batteri og aldring er de samme som i den
  almindelige beregning. Hvert scenarie og hver styring ældes efter sine egne cyklusser.

## Beregning (motor)

- Opt-in med `scenario.price_scenarios: true` i `/api/v1/simulate`. Uden feltet er svaret
  byte-identisk med før (goldens uændrede).
- *Middel* er den almindelige beregning: tallene kopieres fra hovedresultatet, så
  overskriften og goldens er uændrede.
- *Lav* og *høj* regner styring A (selvforbrug) og B′ (prisoptimeret) igen på de
  transformerede priser. Optimal styring (beta) regnes ikke igen (det ville koste ca. 1 s
  pr. scenarie, og overskriften bruger B′).
- Genbrug: PV/forbrug, afgiftsforløbet og A's plan og styring (A ser ikke på priser, så
  dens forløb deles af begge scenarier) genbruges fra hovedberegningens caches. Pr.
  scenarie regnes kun B′'s plan (én pr. prisniveau), selve styringen og den vektoriserede
  afregning.
- Levetiden samples: første og sidste år i hvert afgiftsregime plus midten af lange
  regimer simuleres præcist (5 af 15 år med den nuværende afgiftstidslinje), årene
  imellem interpoleres. Fejlen på levetidsbesparelsen er under 0,2 % i forhold til at
  regne alle år (test `engine/tests/test_price_scenarios.py`). År 1 regnes altid præcist.
- Widgeten viser først det almindelige resultat og henter derefter scenarierne med et
  ekstra kald. Serveren genbruger A, B′ og C fra levetidscachen (flaget er et rent
  økonomisk felt), så det ekstra kald kun koster scenarierne.
- Resultatfelt `price_scenarios`: `scenarios` (low, middle, high) med `volatility_factor`,
  `label_da`, `description_da` og pr. styring (`self_consumption`, `price_optimized`):
  `year1_savings_dkk`, `annual_savings_dkk_avg` (gns. over levetiden),
  `npv_dkk` og `payback_years` – alle på overskriftsgrundlag (B′ skaleret med
  realismefaktoren). Desuden `exact_years` og `note_da`.

Køretid (målt 2026-12-10 på en delt maskine med 4 kerner og høj belastning, én kerne pr.
kald):

| | Golden a (uden solceller) | Golden b (6 kWp + 10 kWh) |
|-|-------------------------:|--------------------------:|
| Første kald (A, B′, C) | 0,9–1,1 s | 1,6–1,7 s |
| Opfølgende kald med scenarier (caches varme) | 0,4–0,5 s | 0,3 s |
| Scenarier alle år præcist i stedet for samplet | ca. 1,0–1,2 s | ca. 1,0 s |

I browser-demoen (`standalone/engine.js`, Node) koster scenarierne ca. 0,2–0,35 s ud
over første beregning (0,3–0,8 s); motoren husker den seneste levetidsberegning, så det
opfølgende kald ikke regner A, B′ og C igen. Samlet godt under 2 s.

## Eksempel (golden b: DK1/N1, 6 kWp, 10 kWh, 45.000 kr.)

| Prisoptimeret styring | Lav | Middel | Høj |
|-----------------------|----:|-------:|----:|
| Gns. besparelse pr. år (2026–2040) | 2.695 kr. | 2.836 kr. | 2.985 kr. |
| Besparelse 2026 (år 1) | 1.785 kr. | 1.952 kr. | 2.122 kr. |
| Nutidsværdi | −15.209 kr. | −13.605 kr. | −11.933 kr. |

Uden solceller (golden a, DK2/Radius) er spændet større, fordi hele gevinsten er
prisforskelle: 1.619 / 1.909 / 2.203 kr. pr. år i snit.

## Kendte begrænsninger

- Fem år er et kort grundlag, og den grønne omstilling kan både øge (mere sol og vind) og
  mindske (flere batterier og mere fleksibelt forbrug) udsvingene. Faktorerne er et
  rimeligt spænd, ikke grænser.
- Transformationen bevarer referenceårets mønster (hvilke timer der er dyre). Ændrede
  mønstre (fx flere negative middagspriser om sommeren) indgår ikke ud over skaleringen.
- Tariffer og afgifter er ens i alle scenarier.
- Faktorerne opdateres ved at køre `ingestion/price_volatility.py` og rette
  `engine/src/besscalc/config/price_scenarios.yaml`.
