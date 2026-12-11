# Systemydelser med et hjemmebatteri — hvad kan en privat husstand faktisk?

Baggrund for den valgfrie beregning "Systemydelser via aggregator"
(`ancillary`-blokken, `engine/src/besscalc/ancillary.py`,
`config/ancillary.yaml`). Researchet 8.–10. december 2026. Alle priser er
kapacitetsbetaling (rådighedsbetaling) i DKK pr. MW pr. time fra Energi Data
Service, hentet med `ingestion/fetch_ancillary.py` (seneste kørsel står i
`data/reference/ancillary_meta.json`, `retrieved_at`).

## Kort fortalt

* En privat husstand kan **ikke selv** sælge systemydelser til Energinet.
  Mindste bud er 0,1 MW (FCR-D/FCR-N i DK2) eller 1 MW (FCR i DK1, aFRR,
  mFRR), enheden skal prækvalificeres med målinger hvert sekund, og buddet skal
  afgives af en balanceansvarlig/aggregator. Energinet godkender i praksis kun
  enheder over 10 kW enkeltvis og anbefaler aggregering af små enheder [3].
* Det eneste realistiske er at lade en **aggregator** samle mange batterier og
  byde dem ind. Det er sket i Danmark siden efteråret 2025: CheckWatt skriver,
  at de første danske husstands- og virksomhedsbatterier leverede
  systemydelser til Energinet 31. oktober 2025 [10].
* Realistisk for private i 2026: **FCR i DK1** og **FCR-D (op/ned) i DK2**.
  Beregneren tilbyder kun dem. **FCR-N**, **aFRR** og **mFRR** er slået fra
  med en begrundelse (se nedenfor).
* Indtægten er faldet kraftigt: FCR-D ned i DK2 faldt fra 1.045 kr./MW/time i
  gennemsnit i april 2024 til 13–24 kr./MW/time i slutningen af 2025 og 2026,
  fordi mange batterier (især svenske) er kommet ind på det fælles nordiske
  marked [4][6]. Beregneren antager derfor, at priserne fortsat falder.

## Markederne

| Marked | Område | Mindste bud | Retning | Krav til energi (LER) | Aktivering 2025 | Status i beregneren |
|---|---|---|---|---|---|---|
| FCR | DK1 | 1 MW | symmetrisk | ±25 % ekstra effekt, 30 min energi hver vej | 2,2 % op / 2,0 % ned | **muligt via aggregator** |
| FCR-D op | DK2 | 0,1 MW | kun op | 20 min energi op, 0,2 × effekt ned (NEM) | 0,29 % | **muligt via aggregator** |
| FCR-D ned | DK2 | 0,1 MW | kun ned | 20 min fri plads, 0,2 × effekt op (NEM) | 0,29 % | **muligt via aggregator** |
| FCR-N | DK2 | 0,1 MW | symmetrisk | 1,34 × effekt, 1 time energi hver vej | 11,4 % / 12,3 % | slået fra |
| aFRR (kapacitet) | DK1/DK2 | 1 MW | op/ned hver for sig | under udarbejdelse (4 t) | — | slået fra |
| mFRR (kapacitet) | DK1/DK2 | 1 MW | op | under udarbejdelse (op til 8 t) | — | slået fra |

Kilder: produktoversigt DK1/DK2 [1], udbudsbetingelser [2],
prækvalifikation (november 2025) kapitel 10 om LER [3].

**Auktion og afregning.** FCR, FCR-D og FCR-N købes dagen før (D-1) i
auktioner (FCR-D/FCR-N: "D-1 early" med bud senest kl. 00:30 og resultat kl.
6:30, og "D-1 late" med bud senest kl. 18:00) [2]. Kapaciteten betales med
marginalprisen pr. time (fra 2025 også pr. kvarter). Aktiveret energi i FCR
afregnes via ubalanceafregningen hos den balanceansvarlige [1]. Aggregatoren
byder hele porteføljen; et aggregeret bud må ikke overstige den
prækvalificerede mængde [2].

**Målekrav.** FCR, FCR-D og FCR-N: effekt med 1 kW opløsning og 1 sekunds
sampling, frekvens med 5 mHz opløsning; aFRR 10 s; mFRR 60 s [3]. For
porteføljer af mindst 10 ens enheder op til 25 kW må aggregatoren bruge
"virtuelle målere" for en del af enhederne (mindst 20 % af kapaciteten og 10 %
af enhederne skal have rigtige målere) [3]. I praksis kræver det en
måler/gateway fra aggregatoren eller en batteri-/inverterintegration, som
aggregatoren understøtter.

**Energikrav (LER).** Batterier er "begrænsede energireservoirer". For FCR i
DK1 skal en enhed, der sælger 1 MW, kunne levere 1,25 MW og have 0,5 MWh
hver vej (30 minutter); for FCR-D op 1 MW op og 0,2 MW ned med 1/3 time
energi; FCR-N 1,34 MW og 1 time i begge retninger [3]. Det er netop det, der
gør, at batteriet ikke kan bruges fuldt til husstandens egen besparelse, mens
det er reserveret.

### Hvorfor aFRR, mFRR og FCR-N er slået fra

* **aFRR**: mindste bud 1 MW, Energinet sender et styresignal hvert 4. sekund,
  og energikravet er under udarbejdelse (asymmetriske tærskler på op til 4
  timer) [1][3]. Energinet skriver, at en almindelig aggregator (BSP) kun må
  levere "energifattige" ydelser, og at rollen som uafhængig aggregator først
  forventes implementeret i 2026 [5]. Vi har ikke fundet en aggregator, der
  tager hjemmebatterier med i aFRR.
* **mFRR**: mindste bud 1 MW, energikrav op til 8 timer, kræver
  balanceansvar [1][3]. Ingen aggregator fundet for hjemmebatterier.
* **FCR-N**: teknisk muligt (0,1 MW i DK2), men kræver 1 time energi i begge
  retninger og ca. 12 % aktivering, og vi har ikke fundet en aggregator, der
  tilbyder FCR-N for hjemmebatterier i Danmark. 1KOMMA5° beskriver kun FCR i
  DK1 og FCR-D/FCR-N for anlæg på mindst 100 kW i DK2 i deres danske guide [11].

## Aggregatorer, der tager hjemmebatterier (december 2026)

Oplysningerne er fra aggregatorernes egne sider og pressemeddelelser samt
sammenligningssider. Flere af siderne kunne ikke hentes direkte fra
beregnerens miljø og er læst via søgeresultater; tallene skal derfor ses som
vejledende og tjekkes i den konkrete aftale.

* **CheckWatt** (svensk, købt af Emaldo i 2025 [12]): første danske
  husstandsbatterier leverede systemydelser 31. oktober 2025 [10]. Abonnement
  ca. 5 €/md. plus en procentandel ifølge sammenligningssiden energiklar.dk [7].
* **1KOMMA5° Heartbeat**: virtuelt kraftværk; eksempel med 70/30-deling
  mellem ejer og 1KOMMA5°, og ca. 9,90 €/md. [7][11].
* **Andel Energi**: lancerede et hjemmebatteri til private 13. november 2025
  for at sænke elregningen og aflaste elnettet [13]; vi har ikke fundet en
  kilde, der bekræfter, at batteriet sælger FCR.
* **Zolenergi / FrekvenZ**, **Flower**, **Modstrøm** og **nm1** nævnes også
  [7][9][14]; nm1 skriver, at de har leveret FCR med husstandsbatterier i DK1
  siden juni 2025 (ikke uafhængigt bekræftet) [14].

Typiske vilkår ifølge danske sammenligningssider: aggregatoren beholder
18–25 % [7] eller 20–30 % [8] af indtægten, nogle tager et fast månedligt
gebyr, og man bør undgå binding på mere end 2 år; opsigelse 6–12 måneder ses
[7]. **Beregnerens standard: aggregatoren beholder 25 %, intet fast gebyr**
(installatøren kan ændre begge i Avanceret). Batteriet skal være en model, som
aggregatoren understøtter (direkte integration eller deres egen gateway).

## Historiske kapacitetspriser (Energi Data Service)

Gennemsnit i kr./MW/time (EUR-priser for FCR-N/FCR-D omregnet med 7,46038
kr./€). 2026 er til og med 10. december 2026 (8.254 timer).

| Marked (datasæt) | 2024 | 2025 | 2026 til dato |
|---|---:|---:|---:|
| FCR DK1 (FcrDK1) | 121 | 113 | 133 |
| FCR-D op DK2 (FcrNdDK2, "Total") | 78 | 45 | 35 |
| FCR-D ned DK2 (FcrNdDK2, "Total") | 201 | 44 | 22 |
| FCR-N DK2 (FcrNdDK2, "Total") | 355 | 201 | 150 |
| aFRR op DK1 (AfrrReservesNordic) | 524 | 270 | 79 |
| aFRR ned DK1 | 100 | 6 | 1 |
| aFRR op DK2 | 209 | 190 | 109 |
| mFRR op DK1 (mFRRCapacityMarket) | 43 | 84 | 105 |
| mFRR op DK2 | 116 | 346 | 144 |

Udvalgte måneder (kr./MW/time): FCR-D ned DK2 april 2024: 1.045; juli 2025:
18; december 2025: 13. FCR-D op DK2 april 2024: 141; november 2026: 21. FCR
DK1 svinger uden tydelig tendens (december 2025: 49; juni 2026: 180).
Månedsværdierne ligger i `ancillary_meta.json` (`monthly_average_dkk_mw_h`).

**Mætning.** Energinet forventer kun et behov på ca. 25 MW FCR i DK1 (plus
eksport) og et fælles dansk-svensk FCR-D-behov på ca. 610 MW op og 512 MW ned,
hvor Danmarks andel kun er ca. 43/42 MW; de skriver, at FCR-D-priserne faldt
fra maj 2024, fordi over 250 MW svenske batterier kom ind i første halvår 2024
[5]. Markederne er små i forhold til antallet af batterier, der kan byde ind,
så priserne kan falde yderligere.

## Sådan regner beregneren

1. **Marked og kW.** Kun FCR (DK1) og FCR-D op/ned (DK2). Reserveret effekt
   `C` er standard halvdelen af batteriets effekt, rundet ned til 0,1 kW og
   begrænset af LER-kravene: `C × effektfaktor ≤ effekt` og
   `C × (energi op / η + energi ned × η) ≤ brugbar kapacitet`
   (η = virkningsgrad pr. retning). En 10 kWh / 5 kW-batteri får 2,5 kW i FCR.
2. **Reservation.** I de reserverede kvarterer må husstandens styring (både
   standard, prisoptimeret og optimal) kun lade med `effekt − C × faktor ned`
   og aflade med `effekt − C × faktor op`, og SoC skal ligge mellem
   `min + energi op / η` og `max − energi ned × η`. Er batteriet under
   gulvet, når et reserveret tidsrum begynder, lades det op fra nettet
   (aggregatorens opgave, men betalt af husstanden).
3. **Indtægt.** Timepriserne fra 2025 for de reserverede timer × `C` (MW) ×
   0,25 t pr. kvarter, skaleret til 2026-niveauet (gennemsnit 2026 til dato /
   gennemsnit 2025). **Antagelse (ikke en prognose):** derefter falder prisen
   20 % om året mod 50 % af 2026-niveauet. Netto = brutto × (1 −
   aggregatorens andel) − fast gebyr.
4. **Aktiveret energi.** Energinets "load factor" 2025 [1] × `C` × timer.
   Energien går gennem husstandens måler og er værdisat til husstandens egne
   priser: købspris (inkl. afgifter og tariffer) i kvarterer, hvor husstanden
   køber strøm, ellers salgspris; ændringen i lagret energi (tab, skævhed op/ned)
   erstattes til den gennemsnitlige købspris. Det er et forsigtigt skøn — en
   aggregator kan have en ordning, hvor aktiveringsenergi ikke belastes med
   elafgift, men det er ikke dokumenteret. Aktiveret energi tæller også som
   ekstra slid (cyklusser).
5. **Resultat.** Hovedtallene (besparelse, tilbagebetaling, nutidsværdi)
   forbliver batteriet alene. Afsnittet "Systemydelser" viser for hver styring:
   indtægt efter aggregatorens andel, **tabt besparelse** (besparelse uden minus
   med reservation), aktiveret energi og tab, **nettogevinst** = indtægt −
   aktivering − tabt besparelse, samt total, tilbagebetalingstid og
   nutidsværdi med systemydelser — både "gns. 2026–2040" og "2026 (år 1)".

Eksempel (golden case b: 6 kWp syd, 10 kWh / 5 kW, DK1/N1, FCR hele døgnet,
standardvilkår, beregnet 10. december 2026): indtægt efter 25 % til
aggregatoren ca. 2.180 kr. i 2026 og 1.440 kr./år i gennemsnit; tabt
besparelse for prisoptimeret styring ca. 360 kr. i 2026 og 700 kr./år i
gennemsnit; aktiveret energi ca. 60–100 kr./år; nettogevinst ca. +1.760 kr. i
2026 og +640 kr./år i gennemsnit; restkapacitet efter 15 år 60 % mod 62 % uden.

## Skat og afgifter

* Indtægten fra systemydelser er efter alt at dømme **skattepligtig personlig
  indkomst** for en privat husstand; beregneren fratrækker ikke skat.
* Elafgiften er nedsat til 0,8 øre/kWh i 2026–27, derefter fuld sats
  (`config/taxes.yaml`). Der er ingen generel afgiftsfritagelse for
  hjemmebatterier; enkelte udbydere skriver, at energi leveret tilbage ved
  systemydelser ikke belastes, men det er ikke dokumenteret, og beregneren
  regner derfor med husstandens normale priser.

## Usikkerheder og åbne spørgsmål

* Kapacitetspriserne kan falde mere (eller stige) end antaget; FCR DK1 er et
  lille marked (ca. 25 MW) med få aktører.
* Aggregatorernes vilkår (andel, gebyr, binding, hvilke batterier og hvilke
  timer de reserverer) er ikke offentlige i detaljer og skifter.
* Mange aggregatorer kombinerer systemydelser med deres egen spotstyring; så
  er "tabt besparelse" en anden, og batteriet bruges kun til systemydelser i en
  del af timerne. Installatøren kan begrænse timerne i Avanceret (fx kun om
  natten).
* Om aktiveringsenergien belastes med elafgift og nettarif for private, er
  ikke afklaret i offentligt tilgængeligt materiale.
* FCR i DK1 kræver et bud på 1 MW (ca. 400 batterier á 2,5 kW); en ny
  aggregator kan have svært ved at komme i gang.

## Kilder

1. Energinet: *Product overview DK1 and DK2*.
   https://www.energinet.dk/media/z4ilcceo/product-overview-dk1-and-dk2.pdf (hentet 8. december 2026)
2. Energinet: *Udbudsbetingelser for systemydelser til levering i Danmark*
   (1. februar 2024).
   https://www.energinet.dk/media/eavmqhu4/udbudsbetingelser-for-systemydelser-til-levering-i-danmark-1-2-2024.pdf (hentet 8. december 2026)
3. Energinet: *Prequalification of units and aggregated portfolios*
   (november 2025), kapitel 10 (LER).
   https://www.energinet.dk/media/fm1pgsez/prequalification-of-units-and-agggegated-portfolios-november-2025.pdf (hentet 8. december 2026)
4. Energi Data Service (Energinet), datasæt FcrDK1, FcrNdDK2,
   AfrrReservesNordic og mFRRCapacityMarket.
   https://api.energidataservice.dk/dataset/FcrNdDK2 m.fl. (hentet 10. december 2026)
5. Energinet: *Forventninger til fremtidens systemydelser 2024–2040*
   (november 2024).
   https://energinet.dk/media/aj1frc1q/151124da_forventninger-til-fremtidens-systemydelser-2024-2040.pdf (hentet 8. december 2026)
6. Energinet: *Energilager og systemydelser*, præsentation 22. februar 2024.
   https://energinet.dk/media/xijnttr2/energilager-og-systemydelser-22-februar-2024-samlet-pr%C3%A6sentation.pdf (hentet 8. december 2026)
7. energiklar.dk: *Sammenlign aggregatorer* og *FCR-D forklaret*.
   https://energiklar.dk/batteriguide/sammenlign-aggregatorer (læst via søgeresultat 8. december 2026)
8. power2all.dk: *Netbalancering og aggregatorøkonomi*.
   https://power2all.dk/viden/netbalancering-aggregator-okonomi (læst via søgeresultat 8. december 2026)
9. Zolenergi: *Netbalancering med husbatteri*. https://zolenergi.dk/netbalancering (læst via søgeresultat 8. december 2026)
10. CheckWatt, pressemeddelelse: *Danish homes and businesses now help power a
    more stable, efficient and renewable grid*.
    https://www.mynewsdesk.com/checkwatt/pressreleases/danish-homes-and-businesses-now-help-power-a-more-stable-efficient-and-renewable-grid-3414722 (læst via søgeresultat 8. december 2026)
11. 1KOMMA5°: *FCR og systemydelser*. https://1komma5.com/dk/solceller/fcr-og-systemydelser/ (læst via søgeresultat 8. december 2026)
12. Emaldo: *Emaldo acquires CheckWatt*.
    https://emaldo.com/news/emaldo-acquires-checkwatt-becoming-the-nordics-largest-renewable-energy-aggregator (læst via søgeresultat 8. december 2026)
13. doi.dk (Havenergi): *Andel Energi lancerer hjemmebatteri*.
    https://www.doi.dk/en/havenergi/artikel/andel-energi-lancerer-hjemmebatteri-der-skal-saenke-elregningen-og-aflaste-elnettet (læst via søgeresultat 8. december 2026)
14. nm1: *Systemydelser*. https://nm1.dk/viden/systemydelser/ (læst via søgeresultat 8. december 2026)
