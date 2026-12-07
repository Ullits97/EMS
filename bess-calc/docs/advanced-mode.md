# Avanceret tilstand (installatører)

Batteriberegneren har to visninger:

- **Overblik** — den almindelige forbrugerberegning (postnummer, forbrug,
  solceller, batteri → resultat). Den er uændret og kræver ingen adgang.
- **Avanceret** — kun for installatører. Her kan du ændre langt flere
  parametre for batteri, solceller, elbil, varmepumpe, husstand, net/afgifter
  og økonomi, og bygge en tilbudspris, som indgår direkte i
  tilbagebetalingstid og nutidsværdi.

Intet gemmes på serveren. Et scenarie kan hentes som JSON-fil og indlæses
igen senere.

## Sådan kommer du ind

1. Klik på det lille link **Installatør** nederst i beregneren
   (eller åbn siden med `?installer=1` i adressen, eller indlejr widgeten med
   `data-mode="installer"`).
2. Indtast installatørnøglen og tryk **Lås op**.
3. Fanerne **Overblik** og **Avanceret** vises. Adgangen udløber efter
   2 timer; derefter beder beregneren om nøglen igen. **Log ud** lukker
   adgangen med det samme.

Fem forkerte nøgler i træk fra samme maskine giver en pause på 10 minutter.

## Fanen Avanceret

Vælg først et **udgangspunkt** (en batterimodel fra kataloget). Alle felter
starter på modellens og beregnerens standardværdier. Kun felter, du ændrer,
sendes som avancerede parametre — de markeres med en prik, og sektionen viser
"N ændret". **Nulstil** ved hvert felt sætter det tilbage til standard.

Hvert felt viser enhed og tilladt interval. Ugyldige værdier vises med rødt,
og **Beregn** er spærret, til de er rettet. Decimaler kan skrives med komma.

| Sektion | Parametre |
|---|---|
| Batteri | brugbar kapacitet (kWh), lade-/afladeeffekt (kW), virkningsgrad (%), min./maks. ladetilstand (%), cykluslevetid, kalenderdegradering (%/år), levetidsgrænse (%), pris, ekstra installationsomkostning, garanti (år) |
| Solceller | med/uden, kWp, azimut, hældning, inverterbegrænsning (kW), eksport tilladt, pris |
| Elbil | har elbil, km/år, kWh/km, ladeboks (kW), ladevindue start/slut |
| Varmepumpe | årsforbrug (kWh) |
| Husstand | årsforbrug uden elbil/varmepumpe, forbrugsprofil |
| Net og afgifter | elområde, netselskab, nettarif pr. tidsbånd (overstyring), afgiftsscenarie, leverandørtillæg |
| Økonomi | diskonteringsrente, levetid, spotprisudvikling og tarifudvikling (%/år), realismefaktor, valgt styring |

### Vigtige forenklinger

- **Brugbar kapacitet og ladetilstand:** nominel kapacitet = brugbar
  kapacitet ÷ (maks. − min. ladetilstand).
- **Cykluslevetid:** ændrer du den, medregnes cyklusaldring: 20 %
  kapacitetstab ved den angivne cykluslevetid, lineært i fulde cyklusser,
  oven i kalenderdegraderingen.
- **Levetidsgrænse:** når restkapaciteten falder under grænsen, regnes
  batteriet som udtjent og giver ingen besparelse resten af perioden.
  Udskiftning er ikke medregnet.
- **Azimut og hældning:** der findes tre produktionsprofiler (syd,
  sydøst/sydvest, øst/vest). Azimut afrundes til nærmeste profil
  (180° ± 22,5° = syd, op til ± 67,5° = sydøst/sydvest, ellers øst/vest).
  Hældningen skalerer årsudbyttet med en simpel kurve for Danmark
  (optimum ca. 38°; 0° ≈ 83 %, 90° ≈ 68 % af optimum) i forhold til
  profilernes 35°. Det er en tilnærmelse.
- **Inverterbegrænsning:** produktion over grænsen afskæres kvarter for
  kvarter (tabes).
- **Eksport ikke tilladt:** overskydende solcellestrøm afregnes til 0 kr.
- **Elbil:** ladedagene følger standardprofilens mønster (ca. 4 nætter om
  ugen). Hver ladning starter ved vinduets start og lader med ladeboksens
  effekt, til dagens behov er dækket. Er vinduet for kort, fordeles energien
  jævnt over vinduet, og det står i forudsætningerne.
- **Elbil/varmepumpe angivet:** forbruget sammensættes som
  standardhusstand + elbil + varmepumpe. Forbrugsprofilen er så låst til
  standard, så intet tælles dobbelt.
- **Nettarif:** du kan ændre satsen for hvert tidsbånd; timerne følger det
  valgte netselskab.
- **Pris- og tarifudvikling:** spotpris og nettarif fremskrives årligt;
  leverandørtillæg og elafgift følger ikke med. Styringen planlægges på ny
  hvert år.
- **Valgt styring** bestemmer, hvilken styring der vises øverst i
  resultatet. Begge styringer beregnes altid.

Alle ændringer står i resultatets forudsætninger som linjer, der begynder
med "Avanceret:", fx *"Avanceret: batteriets virkningsgrad sat til 88 %."*

## Tilbud/pris

Tilbudsbyggeren regner kundens pris ud fra dine kostpriser:

| Felt | Betydning |
|---|---|
| Batteri, inverter, solcellepaneler, montagesystem, andet | kostpriser **ekskl. moms** |
| Installation × timepris | arbejdsløn (timer × kr./time) |
| Avance (dækningsgrad) | andel af salgsprisen ekskl. moms: salgspris = kostpris ÷ (1 − avance). 25 % på 75.000 kr. giver 100.000 kr. |
| Rabat | kr. ekskl. moms, trækkes fra før moms |
| Tillæg moms | lægger 25 % moms på til sidst |

Alle beløb afrundes til hele kroner. Når **Brug tilbudsprisen som
investering** er slået til, fordeles kundeprisen på batteri (batteri +
inverter) og solceller (paneler + montage); fælles poster (arbejdsløn,
andet) fordeles forholdsmæssigt. De to beløb erstatter batteri- og
solcellepris i beregningen af tilbagebetalingstid og nutidsværdi. Uden
solceller i beregningen går hele prisen til batteriet.

Avancen vises kun i installatørvisningen. Sæt hak i **Kundevisning** på
resultatsiden, hvis du viser skærmen til kunden — så skjules kostpriser og
avance. "Kopiér som tekst" medtager aldrig kostpriser eller avance.

## Scenarier

- **Eksportér scenarie** henter en JSON-fil med alle felter og tilbuddet.
- **Importér scenarie** indlæser en sådan fil (ukendte felter ignoreres).
- **Kopiér som tekst** kopierer en kort opsummering (ændrede parametre,
  tilbudspris og — efter beregning — besparelse, tilbagebetalingstid og
  nutidsværdi) til udklipsholderen.

## Opsætning (for den, der driver serveren)

Pr. forhandler i `api/tenants/<id>.yaml`:

```yaml
advanced_mode:
  enabled: true
  key_sha256: "<sha256 af nøglen i hex>"   # anbefalet i produktion
  # eller: key_env: "NAVN_PAA_MILJOEVARIABEL"  # nøglen læses fra miljøet
```

Serveren skal have en hemmelighed til at signere adgangsbeviser:

```bash
export BESSCALC_INSTALLER_SECRET="$(openssl rand -hex 32)"
```

Er `BESSCALC_INSTALLER_SECRET` ikke sat (eller kortere end 16 tegn), er
installatørtilstanden slået fra, og beregneren viser en tydelig besked. En
nøgle fra `key_env` skal også være mindst 16 tegn; ellers er tilstanden ikke
tilgængelig. Læg aldrig en nøgle i klartekst i
repoet; lav hash'en med fx
`printf '%s' 'min-nøgle' | sha256sum`.

**Demo lokalt:** den committede demo-forhandler har tilstanden slået fra.
Tilføj blokken med `key_env: "BESSCALC_DEMO_INSTALLER_KEY"` i en lokal kopi
af `api/tenants/demo.yaml` (eller en egen forhandlerfil), og:

```bash
export BESSCALC_INSTALLER_SECRET=lokal-demo-hemmelighed
export BESSCALC_DEMO_INSTALLER_KEY=demo-installer-1234
uvicorn api.main:app --port 8000
# åbn http://localhost:8000/demo?installer=1 og brug nøglen demo-installer-1234
```

Teknisk: `GET /api/v1/tenants/{id}/installer` (status),
`POST /api/v1/tenants/{id}/installer/verify` med `{"key": "..."}` giver et
token, som sendes i headeren `X-Installer-Token` til `/api/v1/simulate`
(og `/sensitivity`, `/simulate/batch` og lead-indsendelse). Forespørgsler med
et `advanced`-felt — eller med de fysik-felter, det oversættes til — uden
gyldigt token afvises med 403. Beregningen kører gennem den almindelige
motor (samme batterifysik, aldring, effektbetaling, dagsvisning osv.).
