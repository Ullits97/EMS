# Batteriberegneren — vejledning til installatører

Denne vejledning er til dig, der som installatør har fået batteriberegneren
sat op med dit eget navn, logo og dine egne batterier og priser. Den
beskriver, hvad beregneren kan og ikke kan, hvordan du sætter den ind på
din hjemmeside, og hvordan du får kundehenvendelser (leads).

> **Vigtigt før du går live:** I den nuværende version er de elpriser og
> solcelleprofiler, beregneren bruger, **syntetiske testdata** – altså
> konstruerede tal, der ligner virkeligheden, men ikke er rigtige
> historiske priser. Det samme gælder enkelte nettariffer og afgiftssatser,
> som endnu ikke er verificeret. Beregneren skriver selv en advarsel om det
> i resultatet. Vis den derfor ikke til kunder som et rigtigt
> beslutningsgrundlag, før din leverandør har bekræftet, at der er skiftet
> til rigtige data.

## 1. Hvad beregneren gør

Kunden indtaster postnummer, årligt elforbrug (eller vælger en
husstandstype), om de har eller overvejer solceller, og vælger et af dine
batterier – eller lader beregneren anbefale en størrelse.

Beregneren simulerer derefter **et helt år kvarter for kvarter**
(35.040 tidsskridt):

- husstandens forbrug time for time ud fra en standardprofil (med/uden elbil
  og varmepumpe),
- solcelleproduktion ud fra en typisk dansk solprofil,
- elpris = spotpris + netselskabets tarif (N1, Radius eller Cerius, ud fra
  postnummeret) + Energinets tariffer + elafgift + leverandørtillæg + moms,
- hvordan batteriet lader og aflader.

Den regner på to styringsmåder:

- **Standardstyring:** batteriet lades kun af overskydende solstrøm og
  bruges, når huset ellers ville købe strøm. Det er sådan de fleste
  invertere styrer fra fabrikken.
- **Prisoptimeret styring:** batteriet lades, når strømmen er billigst
  (også fra nettet), og bruges, når den er dyrest – typisk i
  spidslastperioden kl. 17–21.

Resultatet viser den forventede **besparelse pr. år som et interval**,
**tilbagebetalingstid som et interval** og **nutidsværdien** over batteriets
levetid. Batteriets kapacitet nedskrives år for år (aldring), og
afgiftsændringer i levetiden regnes med.

## 2. Hvad beregneren ikke gør (begrænsninger)

Sig det gerne lige ud til kunden – det skaber tillid:

- **Det er et skøn, ikke et tilbud eller en garanti.** Fremtidige elpriser,
  afgifter og tariffer kendes ikke. Beregningen bygger på ét historisk
  referenceår.
- **Testdata:** se boksen øverst. Indtil der er skiftet til rigtige data,
  er tallene kun til demonstration.
- **Forbruget er en standardprofil**, ikke kundens eget forbrug. Data fra
  Eloverblik kan endnu ikke hentes ind.
- **Ingen salg fra batteri til nettet.** Kun overskydende solstrøm sælges.
- **Ingen indtægt fra systemydelser** (FCR, mFRR m.m.) og ingen
  indkomstskat af elsalg.
- **Kun spotpris-aftaler**, ikke fastprisaftaler.
- **Postnummer → netselskab er grovkornet.** Er kunden i tvivl, kan
  netselskabet ses på elregningen.
- Der laves **ingen PDF** – resultatet vises kun på skærmen.

Alle forudsætninger står i listen **"Forudsætninger"** under resultatet, og
der vises altid en fast ansvarsfraskrivelse. Den kan ikke slås fra.

## 3. Sæt beregneren ind på din hjemmeside

Du får to ting af din leverandør:

- dit **tenant-id** (fx `solfix`) og
- adressen på **beregningsserveren** (i eksemplerne `https://beregner.example.dk`).

Selve indsættelsen er altid de samme to linjer:

```html
<div id="bess-calc" data-tenant="solfix" data-api="https://beregner.example.dk"></div>
<script src="https://beregner.example.dk/widget.js"></script>
```

Bemærk:

- `id="bess-calc"` skal stå præcis sådan, og der kan kun være **én**
  beregner pr. side.
- `data-tenant` er dit tenant-id – står der et forkert id, viser
  beregneren fejlen "Kunne ikke kontakte beregningstjenesten".
- Din hjemmeside skal køre på **https**.

### Almindelig HTML

Indsæt de to linjer dér på siden, hvor beregneren skal stå (inde i
`<body>`). Færdig.

### WordPress

1. Opret eller rediger den side, hvor beregneren skal være.
2. Tilføj en blok af typen **"Tilpasset HTML"** (Custom HTML).
3. Indsæt de to linjer og udgiv siden.

Bruger du en sidebygger (Elementor, Divi o.l.), så brug dens
**HTML**-element på samme måde. Hvis du bruger et cache- eller
optimeringsplugin, der samler/udskyder JavaScript (fx Autoptimize, WP
Rocket), så undtag `widget.js`, hvis beregneren ikke dukker op.

På WordPress.com kræver HTML med `<script>` et abonnement, der tillader
plugins/egen kode.

### Wix

1. Vælg **Tilføj → Indlejr kode → Indlejr HTML** (Embed HTML / "HTML
   iframe").
2. Vælg **Kode**, indsæt de to linjer, og klik **Opdater**.
3. Træk boksen stor nok – beregneren er op til 640 px bred og bliver
   højere, når resultatet vises. Giv den gerne 1.400 px højde, eller mere
   på mobil.

Wix lægger koden i en iframe; det virker fint, men boksen vokser ikke
automatisk, så sæt højden generøst.

### Squarespace, Webflow, Shopify m.fl.

Brug sidens "kode"/"embed"-blok og indsæt de samme to linjer.

### Test

Åbn siden i en almindelig browser og i en privat fane. Du bør se dit logo,
dit firmanavn og dine batterier i rullemenuen. Prøv en beregning til ende.

## 4. Udseende og farver

Navn, logo, farver, telefon, e-mail og knappen "Få et gratis tilbud"
indstilles i din konfiguration hos leverandøren – send ændringer til dem.

- **Primærfarven** bruges til overskrift, knapper og markeringer. Knapperne
  har **hvid tekst**, så vælg en farve, der er mørk nok til, at hvid tekst
  kan læses (kontrast mindst 4,5:1 efter WCAG AA). Lyse gule/orange/lysegrønne
  farver er typisk for lyse – vælg en mørkere nuance af din farve.
- **Logo:** et billede via en https-adresse; vises 40 px højt. SVG eller PNG
  med gennemsigtig baggrund ser bedst ud.

Beregneren har sin egen hvide "kort"-baggrund og er max 640 px bred. Vil
du justere mere selv, kan du tilføje CSS på din side. Alle klasser starter
med `bc-`, og farverne er CSS-variabler:

```html
<style>
  /* Fuld bredde i stedet for max 640 px */
  #bess-calc .bc-root { max-width: none; }
  /* Kantfarve, tekstfarver og skrifttype */
  #bess-calc .bc-root {
    --bc-border: #d9d4c7;
    --bc-text: #1b1b1b;
    --bc-text-2: #555555;
    font-family: inherit;   /* brug sidens skrifttype */
  }
</style>
```

Primærfarven sættes af beregneren selv ud fra din konfiguration; ret den
dér i stedet for med CSS. Undgå at skjule ansvarsfraskrivelsen eller
forudsætningerne – de er et krav.

## 5. Sådan får du leads

Under resultatet kan kunden (hvis lead-funktionen er slået til for dig)
skrive navn, telefon og/eller e-mail og bede om at blive kontaktet.
**Der gemmes kun noget, når kunden selv aktivt sender formularen.**

Når det sker:

1. **E-mail:** Du får en e-mail ("Nyt lead fra batteriberegneren") til den
   adresse, du har oplyst, med kundens kontaktoplysninger, forbrug,
   solceller, valgt batteri, besparelsesinterval, nutidsværdi og
   tilbagebetalingstid.
2. **Liste over leads:** Alle leads gemmes også på serveren. Du kan hente
   dem som JSON med den lead-nøgle, du har fået fra leverandøren:

   ```bash
   curl -H "X-Leads-Key: DIN-NØGLE" \
     https://beregner.example.dk/api/v1/tenants/solfix/leads
   ```

   Nemmere: åbn `https://beregner.example.dk/admin`, indtast installatør-id
   og nøgle, og se, filtrér og opdatér status på dine leads – eller hent
   dem som CSV til Excel.

   Hold nøglen hemmelig – den giver adgang til kunders personoplysninger.
   Vi gemmer den ikke selv i klartekst, så mister du den, får du en ny.
   Mistænker du, at den er lækket, så bed om en ny.

Leads er personoplysninger (GDPR): du er ansvarlig for, hvordan du bruger
og opbevarer dem, når du har modtaget dem. Kontakt kun kunden om det, de
har bedt om.

Ønsker du ikke lead-formularen, kan den slås fra – så vises den ikke for
kunden.

## 6. Ofte stillede spørgsmål fra boligejere

**Hvorfor får jeg et interval og ikke ét tal?**
Fordi ingen kender fremtiden præcist. Den høje ende forudsætter, at
batteriet styres perfekt efter kendte priser; den lave ende trækker 10 % af
den gevinst fra, fordi styringen i praksis aldrig rammer helt plet. Den
rigtige besparelse kan også ligge uden for intervallet, hvis elpriser eller
afgifter ændrer sig meget.

**Hvad er nutidsværdi?**
Nutidsværdien lægger alle fremtidige års besparelser sammen og trækker
batteriets pris fra – men regner penge, der først spares om mange år, som
lidt mindre værd end penge i dag (vi bruger 4 % om året). Er tallet
positivt, tjener batteriet sig ind med "renter" i levetiden; er det
negativt, gør det ikke på de forudsatte vilkår.

**Hvad betyder tilbagebetalingstid?**
Antal år, før de samlede besparelser har dækket batteriets pris. Står der
fx "8–10 år", er det det interval, besparelsen giver. Står der, at det ikke
tjener sig hjem inden for levetiden, er besparelsen for lille i forhold
til prisen.

**Hvorfor ændrer resultatet sig, når jeg vælger solceller?**
Med solceller kan batteriet gemme din egen billige solstrøm til aftenen i
stedet for at sælge den billigt og købe dyrt tilbage. Det er ofte den
største gevinst.

**Hvorfor er der forskel på "standardstyring" og "prisoptimeret styring"?**
Standardstyring bruger kun solstrøm. Prisoptimeret styring lader også fra
nettet om natten eller midt på dagen, når strømmen er billig, og bruger den,
når den er dyr. Det kræver, at batteriet/inverteren kan styres efter
spotpris – spørg installatøren.

**Er mit eget forbrug brugt?**
Nej, kun det årsforbrug, du har tastet, fordelt efter en typisk profil for
husstanden. Har du fx elbil eller varmepumpe, så vælg det – det ændrer,
hvornår på døgnet strømmen bruges.

**Hvilke elpriser er brugt?**
Historiske spotpriser for et helt referenceår for dit prisområde (Vest- eller
Østdanmark) plus tariffer og afgifter. Hvilket år, og hvilke satser, står
under "Forudsætninger". (I testversionen er priserne syntetiske – se
øverst.)

**Kan jeg sælge strøm fra batteriet?**
Ikke i denne beregning. Kun overskydende solstrøm sælges til nettet.

**Bliver mine oplysninger gemt?**
Selve beregningen gemmes ikke. Kun hvis du udfylder kontaktformularen og
trykker send, gemmes dine kontaktoplysninger og beregningen, så
installatøren kan kontakte dig.

**Er det et tilbud?**
Nej. Beregningen er vejledende. Kontakt installatøren for et konkret tilbud
og en vurdering af dit hus.
