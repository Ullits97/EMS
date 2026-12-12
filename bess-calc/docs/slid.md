# Batterislid og slidomkostning i styringen

Status: december 2026. Hører til `engine/src/besscalc/wear.py`, `wear_report.py`,
`config/wear.yaml` og `degradation.py`.

## Kort fortalt

- Beregneren bogfører slid **én gang**: hvert år simuleres med den kapacitet, der er tilbage efter
  de foregående år (kalender- og cyklusaldring, gulv 50 %, ingen udskiftning). Batteriprisen er
  investeringen. En slidomkostning må derfor kun **styre** beslutningerne (om en handel kan betale
  sig) og må aldrig trækkes fra besparelsen igen.
- Slidomkostningen er **værdibaseret og marginal**:
  *kapacitet tabt pr. afladet kWh* × *hvad 1 kWh kapacitet er værd i besparelse resten af
  perioden, diskonteret*. Den beregnes for hvert batteri og hver husstand ud fra simuleringen selv
  (fixpunkt: simulér → værdi af kapacitet → slidomkostning → simulér igen).
- Med demo-batteriernes data (6.000 cyklusser til 80 %) bliver den 0,02–0,10 kr. pr. afladet kWh,
  altså langt under "batteripris ÷ garantigennemløb" (~1 kr./kWh). Den marginale kWh kapacitet er
  mindre værd end den gennemsnitlige, og kapacitet tabt sent i perioden er næsten intet værd.
- For LFP (den dominerende kemi i hjemmebatterier) peger litteraturen på, at slid pr. kWh
  gennemløb er nogenlunde uafhængigt af cyklusdybden. Cyklusaldringen er derfor fortsat
  gennemløbsbaseret (ingen rainflow-tælling); se afsnit 1.

## 1. Hvad litteraturen siger

Kilderne er fundet med websøgning 10.–11. december 2026. Fuldteksterne kunne ikke hentes fra
dette miljø (netværksbegrænsning), så udsagn om artiklerne bygger på abstracts, forlagenes
beskrivelser og sekundære kilder; tal er kun gengivet, hvor de kunne verificeres.

### 1.1 Cyklusdybde (DoD) – LFP

| Kilde | Fund |
|---|---|
| Wang m.fl. 2011, *Cycle-life model for graphite-LiFePO4 cells*, J. Power Sources 196, 3942–3948, [doi:10.1016/j.jpowsour.2010.11.134](https://doi.org/10.1016/j.jpowsour.2010.11.134) | Testmatrix −30 til 60 °C, DoD 10–90 %, C/2–10C. Kapacitetstab følger en potenslov i tid/Ah-gennemløb med Arrhenius-temperaturled; tid og temperatur dominerer, DoD-effekten beskrives som mindre vigtig (abstract; ikke efterprøvet i fuldtekst). |
| Peterson, Apt & Whitacre 2010, J. Power Sources 195, 2385–2392, [doi:10.1016/j.jpowsour.2009.10.010](https://doi.org/10.1016/j.jpowsour.2009.10.010) | A123 LFP-celler: degradering afhænger af energigennemløb, ikke af afladedybden (citeret sådan af bl.a. [Yuksel & Michalek 2012](https://www.cmu.edu/me/ddl/publications/2012-SAE-Yuksel-Michalek-Thermal-Mgmt.pdf)). |
| Naumann, Spingler & Jossen 2020, *Analysis and modeling of cycle aging of a commercial LiFePO4/graphite cell*, J. Power Sources 451, 227666, [doi:10.1016/j.jpowsour.2019.227666](https://doi.org/10.1016/j.jpowsour.2019.227666); data [doi:10.17632/6hgyr25h8d.1](https://doi.org/10.17632/6hgyr25h8d.1) | 19 testpunkter (temperatur, C-rate, cyklusdybde, SoC-område), 29 måneder. Uventet stort, men delvist reversibelt kapacitetstab ved **lave** cyklusdybder omkring middel-SoC – lave cyklusser er altså ikke billigere pr. kWh. Modelfejl < 1 % på kapacitet ved dynamiske profiler. |
| Spingler, Naumann & Jossen 2020, *Capacity Recovery Effect in Commercial LiFePO4/Graphite Cells* ([ResearchGate](https://www.researchgate.net/publication/339732766_Capacity_Recovery_Effect_in_Commercial_LiFePO4_Graphite_Cells)) | En stor del af tabet fra lave cyklusser genvindes ved hvile på 0 % eller 100 % SoC. |
| Victron Lithium Battery Smart (LFP), datablad, [EN](https://www.victronenergy.com/upload/documents/Datasheet-12,8-&-25,6-Volt-Lithium-Iron-Phosphate-Batteries-Smart-EN.pdf), [version med 50 %-række](https://communityarchive.victronenergy.com/storage/attachments/datasheet-12-8-volt-lithium-iron-phosphate-batteri.pdf) | 2.500 cyklusser ved 80 % DoD, 3.000 ved 70 %, 5.000 ved 50 % (til ≥ 80 % kapacitet). Omregnet til fulde ækvivalente cyklusser: 2.000 / 2.100 / 2.500 – kun ca. 20 % mere gennemløb ved halv dybde. |
| Preger m.fl. 2020 (Sandia), *Degradation of Commercial Lithium-Ion Cells as a Function of Chemistry and Cycling Conditions*, J. Electrochem. Soc. 167, 120532, [doi:10.1149/1945-7111/abae37](https://doi.org/10.1149/1945-7111/abae37), [OSTI](https://www.osti.gov/biblio/1650174) | LFP holder markant flere cyklusser end NMC/NCA; for LFP er temperaturen den vigtigste faktor. For NMC/NCA har SoC-området stor betydning. Data på batteryarchive.org. |

**Konklusion for LFP:** slid pr. kWh gennemløb er nogenlunde konstant på tværs af cyklusdybde
(databladet giver højst ~20 % fordel ved halv dybde, Naumann finder det modsatte for meget lave
cyklusser). En dybdeafhængig skadefunktion med rainflow-tælling ville tilføje parametre, vi ikke
kan underbygge for et generisk LFP-hjemmebatteri, og ændrer ikke slidomkostningen væsentligt.
Modellen er derfor fortsat: tab pr. år = ækvivalente fulde cyklusser × 20 % / `cycle_life`.

### 1.2 NMC

| Kilde | Fund |
|---|---|
| Schmalstieg m.fl. 2014, *A holistic aging model for Li(NiMnCo)O2 based 18650 lithium-ion batteries*, J. Power Sources 257, 325–334, [doi:10.1016/j.jpowsour.2014.02.012](https://doi.org/10.1016/j.jpowsour.2014.02.012) | Cyklusaldring afhænger af cyklusdybde og middelspænding (middel-SoC); kalenderaldring stiger med spænding (SoC) og temperatur (Arrhenius). |
| Xu m.fl. 2018, *Modeling of Lithium-Ion Battery Degradation for Cell Life Assessment*, IEEE Trans. Smart Grid 9(2), 1131–1140, [doi:10.1109/TSG.2016.2578950](https://doi.org/10.1109/TSG.2016.2578950) | Rainflow-tælling af SoC-forløbet, dybdeafhængig stressfunktion pr. cyklus plus stressfaktorer for middel-SoC, temperatur og tid; funktionsformen vælges efter kemi ([implementering](https://github.com/ife-bat/esf)). |

**Konklusion for NMC:** her er dybde og SoC-vindue vigtige, og en rainflow-model som Xu m.fl. ville
være berettiget. Den er ikke implementeret, fordi standarden er LFP (se åbne punkter).

### 1.3 Ladetilstand, tid ved 100 % og temperatur (kalenderaldring)

| Kilde | Fund |
|---|---|
| Naumann m.fl. 2018, *Analysis and modeling of calendar aging of a commercial LiFePO4/graphite cell*, J. Energy Storage 17, 153–169, [doi:10.1016/j.est.2018.01.019](https://doi.org/10.1016/j.est.2018.01.019) | 17 lagringsforhold (temperatur × SoC), 3 celler hver; semi-empirisk model med 5 parametre, kapacitetstab ∝ k_T(T)·k_SOC(SOC)·√t (formen gengivet i [arXiv:2609.10185](https://arxiv.org/abs/2609.10185)). Tabet stiger med temperatur og med lagrings-SoC. |
| Keil m.fl. 2016, *Calendar Aging of Lithium-Ion Batteries I: Impact of the Graphite Anode on Capacity Fade*, J. Electrochem. Soc. 163(9), A1872, [doi:10.1149/2.0411609jes](https://doi.org/10.1149/2.0411609jes) | Kalenderaldring stiger ikke jævnt med SoC, men i plateauer (> 20–30 % SoC brede) bestemt af grafitanodens potentiale; høj SoC ældes hurtigst. |
| Preger m.fl. 2020 (se ovenfor) | Temperatur er den vigtigste faktor for LFP. |

**Konklusion:** lang tid ved høj SoC og høj temperatur øger kalenderaldringen. Det er ikke
modelleret: kalenderraten (`calendar_degradation_pct_yr`) er et databladstal uden SoC-afhængighed,
plateauerne er cellespecifikke, og B′ lader først fra nettet op til det, de dyre timer kræver
(ladegrænse), så batteriet står sjældent længe fuldt. C-rate (hjemmebatterier ≤ ca. 0,5C) og
temperatur (indendørs) ligger i kalender- og cyklustallene.

### 1.4 Hvordan rigtige garantier er skruet sammen

| Produkt | Garanti |
|---|---|
| Tesla Powerwall ([garanti EMEA](https://energylibrary.tesla.com/docs/Public/EnergyStorage/Powerwall/General/Warranty/en-emea/Powerwall-Warranty-EN.pdf), [US](https://digitalassets.tesla.com/tesla-contents/image/upload/Powerwall_Warranty_US-EN.pdf)) | 10 år, 70 % kapacitet efter 10 år; ubegrænsede cyklusser ved solcelle-egetforbrug/tidsstyring/backup, ellers 37,8 MWh gennemløb. |
| BYD Battery-Box Premium HVS/HVM ([garanti AU](https://bydbatterybox.com/uploads/downloads/Warranty%20T&Cs%20BYD%20Battery-Box%20Premium%20HVS%20HVM%20AU-64802931dcda1.pdf)) | 10 år og 60 % af brugbar energi – eller til "Minimum Throughput Energy" er nået, fx HVS 10.2: 30,82 MWh (ca. 3.000 fulde cyklusser af den brugbare energi). |
| sonnenBatterie 10 ([sonnen garanti](https://www.sonnenusa.com/warranty), [datablad](https://shop.krannich-solar.com/en-de/product-downloads/0164253/sonnenBatterie-10-performance-10p-44/Datasheet-EN.pdf)) | 10 år eller 10.000 cyklusser (det der kommer først); kapaciteten falder ikke under 80 % af den nominelle i garantiperioden. |

Garantierne kombinerer år, gennemløb og en restkapacitet på 60–80 % ved garantiens udløb. Et batteri
er altså ikke værdiløst, når garantien udløber – derfor er "pris ÷ garantigennemløb" en for høj
slidomkostning. I Avanceret kan installatøren angive, til hvilken restkapacitet cykluslevetiden
gælder (fx 6.000 cyklusser til 70 %); beregneren omregner lineært til 80 %-grundlaget
(6.000 × 20 / 30 = 4.000).

## 2. Model i beregneren

**Aldring (uændret):** `SoH_næste = SoH − kalenderrate − EFC · 0,2 / cycle_life`, hvor EFC er årets
afladede energi (lagerside) / årets brugbare kapacitet. Gulv 50 %, ingen udskiftning.

**Slidomkostning pr. afladet kWh i år k** (0-baseret, `wear.py`):

    w_k = L_k · V_k / η
    L_k = 0,2 / (cycle_life · SoH_k)          brugbar kapacitet tabt pr. kWh fra lageret (kWh/kWh)
    V_k = Σ_{j>k} m_j / (1 + r)^(j−k)          værdi af 1 kWh kapacitet resten af horisonten
    m_j = (S_j(SoH_j) − S_j(SoH_j − 0,05)) / (0,05 · brugbar kapacitet)

`S_j` er B′'s simulerede (uskalerede) besparelse i år j. `m_j` beregnes i første og sidste år af hvert
prisregime (samme år som strategi C løser eksakt) og interpoleres lineært imellem; B′'s plan afhænger
ikke af SoH, så hvert punkt koster kun én simulering af året. Kapacitet tabt i år k mangler fra år
k + 1; efter horisonten er den intet værd (som i økonomien). `r` er requestens diskonteringsrente.

Styringen bruger ét tal: det afladningsvægtede gennemsnit af `w_k`, afrundet til 4 decimaler.
**Fixpunkt:** gennemløb 0 simulerer B′ med slid 0 (gemmes som sammenligning), derefter simuleres B′
igen med estimatet, indtil det genberegnede tal ligger inden for max(0,005 kr./kWh; 10 %) af det
brugte (højst 3 gennemløb, `config/wear.yaml`). I alle demo-tilfælde konvergerer det efter 2
gennemløb (andet estimat afviger 0,3–3 % fra det brugte).

**Hvor den bruges:**

- B′ (`dispatch/price_optimized.py`): profitabilitetsgrænsen `(senere pris − w) · η_rt > pris`,
  ladegrænsen (senere last skal slå `pris / η_rt + w`) og reserven (en genopladning fra nettet
  erstatter kun en afladning nu, hvis `(pris − w) · η_rt` er højere). Lagring af solcelleoverskud og
  afladning af gemt strøm styres ikke af w: købsprisen inkl. tarif, afgift og moms ligger langt over
  salgsprisen og w.
- C (`dispatch/optimal.py`): DP'ens slidled (erstatter den faste 0,05 kr./kWh), og værdien af
  energi tilbage ved horisontens slutning er nu fratrukket w (ellers skubber slidleddet energi hen
  til horisontens slutning, hvilket kostede C ca. 50 kr. i nutidsværdi i golden b).
- Økonomien: uændret. Besparelser er de bogførte pengestrømme; slid tæller kun som tabt kapacitet.

**Avanceret:** `battery.wear_cost_dkk_kwh` (fast slidomkostning, springer fixpunktet over) og
`battery.cycle_life_eol_pct` (restkapacitet, som cykluslevetiden er angivet til).

## 3. Resultater

Demo-tilfælde: DK1/N1, 5.000 kWh/år (med solceller: 6 kWp syd og elbil), effekt = kapacitet/2,
DoD 90 %, η 92 %, 6.000 cyklusser, 15 år, 4 %. NPV er overskriftstallet (realismefaktor), cyklusser er
gennemsnit pr. år, restkapacitet efter 15 år.

| Tilfælde | w (kr./kWh) | m (kr./kWh kap./år) | B′ uden slid: NPV / cykl. / rest | B′ med slid: NPV / cykl. / rest |
|---|---|---|---|---|
| Golden a (10 kWh, uden sol, DK2) | 0,029 | 109 | −23.507 / 354 / 59,8 % | −23.499 / 347 / 60,2 % |
| Golden b (10 kWh, 6 kWp) | 0,062 | 240 | −13.605 / 305 / 62,2 % | −13.526 / 296 / 62,7 % |
| 5 kWh uden sol | 0,071 | 253 | −15.256 / 481 / 53,5 % | −15.204 / 443 / 55,4 % |
| 5 kWh med sol | 0,099 | 366 | −10.112 / 382 / 58,4 % | −10.044 / 365 / 59,3 % |
| 10 kWh uden sol | 0,032 | 124 | −24.111 / 363 / 59,4 % | −24.095 / 354 / 59,8 % |
| 10 kWh med sol | 0,060 | 230 | −14.749 / 291 / 62,9 % | −14.683 / 282 / 63,4 % |
| 15 kWh uden sol | 0,016 | 53 | −36.232 / 303 / 62,4 % | −36.230 / 298 / 62,6 % |
| 15 kWh med sol | 0,049 | 191 | −21.723 / 240 / 65,5 % | −21.690 / 235 / 65,8 % |

Optimal styring (C), NPV / cykl. / rest med slid 0, den gamle faste 0,05 og den beregnede:

| Tilfælde | slid 0 | 0,05 (før) | beregnet |
|---|---|---|---|
| Golden b | −11.426 / 297 / 62,6 % | −11.374 / 289 / 63,1 % | −11.357 / 286 / 63,2 % |
| 5 kWh med sol | −8.208 / 362 / 59,4 % | −8.149 / 354 / 59,8 % | −8.127 / 347 / 60,2 % |
| 10 kWh med sol | −12.575 / 285 / 63,3 % | −12.510 / 277 / 63,6 % | −12.488 / 275 / 63,7 % |
| 15 kWh med sol | −20.517 / 234 / 65,8 % | −20.349 / 227 / 66,2 % | −20.358 / 227 / 66,1 % |

**Efterlader den beregnede slidomkostning værdi på bordet?** Nej: i alle tilfælde er NPV med den
beregnede slidomkostning højere end med 0 (2–80 kr. for B′, 70–160 kr. for C), og batteriet har
0,2–1,9 procentpoint mere kapacitet tilbage. En skanning af B′ over slidomkostningen viser, at NPV
er flad omkring den beregnede værdi (forskelle < 100 kr. mellem w/2 og 2w); uden sol ligger optimum
ved den beregnede værdi, med sol lidt højere (ca. 2w, +15–50 kr.). 1 kr./kWh (pris ÷
garantigennemløb) koster derimod 700–12.000 kr. i NPV:

| B′, NPV (overskrift) | 0 | w/2 | w | 2w | 4w | 1 kr. |
|---|---|---|---|---|---|---|
| Golden a | −23.507 | −23.501 | **−23.499** | −23.504 | −23.544 | −32.164 |
| Golden b | −13.605 | −13.561 | **−13.526** | −13.511 | −13.618 | −15.305 |
| 5 kWh med sol | −10.112 | −10.060 | **−10.044** | −9.995 | −10.060 | −10.851 |
| 15 kWh uden sol | −36.232 | −36.230 | **−36.230** | −36.235 | −36.273 | −48.386 |

Gevinsten er lille, fordi spændene i Danmark (tariffer, afgift) som regel er langt større end
nogle øre slid; slidomkostningen sorterer de marginale nethandler fra.

## 4. Kørselstid

Python (én kerne, data indlæst, golden b inkl. C): 2,7 s → 3,5 s; uden C (størrelsessøgningen)
ca. 0,7 s → 1,1 s pr. kandidat. Browsermotoren (Node, golden b inkl. C): 0,80 s → 0,92 s; uden
sol 0,31 → 0,34 s. Fixpunktet koster ét ekstra B′-gennemløb (4 nye planer + 15 år) og 8 ekstra
årssimuleringer til differenskvotienterne; C regnes ikke iterativt (den bruger B′'s værdi).

## 5. Begrænsninger og åbne punkter

- Værdien af kapacitet måles på B′; C udnytter kapaciteten lidt bedre, så for C er w et
  forsigtigt (lavt) estimat.
- Ét tal for hele perioden; den år-specifikke værdi falder mod 0 sidst i perioden
  (`wear_cost_by_year_dkk_kwh` i resultatet).
- Ingen dybde-/SoC-afhængighed (LFP-antagelse). For NMC-batterier bør en rainflow-model som Xu
  m.fl. 2018 og en SoC-afhængig kalenderaldring (Schmalstieg 2014, Naumann 2018) overvejes, når der
  findes parametre for den konkrete celle.
- Tal fra artiklerne er ikke indtastet som parametre; modellen bruger kun batteriets egne data
  (cykluslevetid, kalenderrate) og simuleringen.
