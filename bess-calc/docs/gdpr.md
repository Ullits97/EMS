# GDPR og leads i batteriberegneren

> **⚠ Skal gennemgås af en advokat.** Denne vejledning og især de juridiske
> tekster (samtykketeksten i widget'en og skabelonen til privatlivspolitikken
> nedenfor) er udarbejdet som et teknisk udgangspunkt, ikke som juridisk
> rådgivning. De skal gennemgås af en advokat med speciale i
> persondataret, før de bruges over for rigtige kunder. Det gælder også
> databehandleraftalen mellem operatør og installatør.

## Roller

| Rolle | Hvem | Ansvar |
|---|---|---|
| **Dataansvarlig** | Installatøren (tenant), som har beregneren på sin hjemmeside | Bestemmer formålet (at kontakte kunden med et tilbud), har kundeforholdet, besvarer anmodninger fra de registrerede, fastsætter slettefrist og skal have en privatlivspolitik. |
| **Databehandler** | Operatøren af beregneren (den der driver API'et og databasen) | Opbevarer leads og sender notifikationsmails på installatørens vegne og efter dennes instruks. Kræver en skriftlig databehandleraftale (GDPR art. 28). |
| **Underdatabehandlere** | Fx hosting og mailserver (SMTP) | Skal fremgå af databehandleraftalen. |

Selve beregningen (`/simulate`) gemmer ingen personoplysninger. Et lead
oprettes kun, når kunden aktivt udfylder kontaktformularen på
resultatsiden.

## Hvad gemmes der

Pr. lead i SQLite-databasen (`data/leads.db`, aldrig i git):

- **Kontaktoplysninger:** navn, telefon, e-mail (det kunden selv har indtastet; alle valgfrie, mindst ét krævet).
- **Beregningsinput:** årsforbrug, forbrugsprofil, prisområde/netselskab, solcelle- og batterivalg.
- **Beregningsresultat:** besparelse, tilbagebetalingstid, nutidsværdi m.m.
- **Tidspunkt** for oprettelse (UTC).
- **Samtykke:** tidspunkt (serverens UTC-tid) og version af samtykketeksten (fx `da-2026-12-v1`), hvis kunden har afkrydset samtykke.
- **Anonymiseringstidspunkt**, hvis leadet er anonymiseret.

Installatøren får desuden en e-mail med kontaktoplysninger og nøgletal,
når et lead oprettes.

## Samtykke i widget'en

Når tenant-konfigurationen indeholder en `gdpr:`-blok eller
`privacy_policy_url`, viser kontaktformularen en afkrydsningsboks, som
**ikke** er afkrydset på forhånd, og formularen kan ikke sendes, før den er
afkrydset. Teksten (version `da-2026-12-v1`):

> Jeg giver samtykke til, at *{Installatør}* som dataansvarlig behandler mit
> navn, mine kontaktoplysninger og min beregning for at kontakte mig om et
> tilbud. Læs mere i *privatlivspolitikken*.
>
> Samtykket er frivilligt og kan til enhver tid trækkes tilbage ved at
> kontakte *{Installatør}*.

"privatlivspolitikken" linker til `privacy_policy_url`. Ændres teksten, skal
versionen hæves (`CONSENT_TEXT_VERSION` i `api/gdpr.py` og teksten i
`widget/src/components/ConsentCheckbox.tsx`), så hvert gemt samtykke kan
spores til den præcise tekst.

Med `gdpr.require_consent: true` afviser API'et desuden leads uden
samtykke (HTTP 422), så samtykket også håndhæves, hvis nogen kalder API'et
direkte.

## Konfiguration (pr. installatør)

```yaml
# api/tenants/<id>.yaml
privacy_policy_url: "https://installatoer.dk/privatlivspolitik"
gdpr:
  require_consent: true   # standard: false
  retention_days: 365     # slettefrist; udelades = ingen automatisk sletning
```

## Opbevaring og sletning

`retention_days` er installatørens slettefrist. Kør dagligt (fx cron):

```bash
cd bess-calc
PYTHONPATH=engine/src python tools/purge_leads.py            # anonymiserer leads ældre end fristen
PYTHONPATH=engine/src python tools/purge_leads.py --dry-run  # vis hvad der ville ske
PYTHONPATH=engine/src python tools/purge_leads.py --delete   # slet rækkerne helt i stedet
```

Anonymisering fjerner navn, telefon, e-mail (og en evt. intern note), men
beholder beregningstallene, så installatøren kan lave statistik uden
personoplysninger. Kørslen er idempotent: allerede anonymiserede leads
røres ikke igen.

Bemærk: Notifikationsmails ligger i installatørens indbakke og er ikke
omfattet af scriptet. Installatøren skal selv slette dem efter samme frist.

## De registreredes rettigheder

Begge endpoints kræver installatørens `X-Leads-Key` (samme nøgle som til
lead-listen):

```bash
# Indsigt / dataportabilitet (art. 15 og 20): alt hvad der er gemt om ét lead som JSON
curl -H "X-Leads-Key: …" https://api.example.dk/api/v1/tenants/<id>/leads/<lead_id>/export

# Sletning (art. 17): slet rækken helt (standard) …
curl -X DELETE -H "X-Leads-Key: …" https://api.example.dk/api/v1/tenants/<id>/leads/<lead_id>
# … eller anonymisér (behold tallene)
curl -X DELETE -H "X-Leads-Key: …" "https://api.example.dk/api/v1/tenants/<id>/leads/<lead_id>?mode=anonymise"
```

Tilbagetrækning af samtykke håndteres som en sletteanmodning.

## Skabelon til installatørens privatlivspolitik

> **⚠ Skabelon – skal tilpasses og gennemgås af en advokat.** Udfyld felterne i
> `[klammer]`.

> **Batteriberegneren på vores hjemmeside**
>
> Når du bruger batteriberegneren på [hjemmeside], indsamler vi ikke
> personoplysninger om dig. Hvis du efter beregningen vælger at udfylde
> kontaktformularen og giver dit samtykke, behandler [Firmanavn ApS], CVR
> [nummer], [adresse], som dataansvarlig følgende oplysninger: dit navn,
> telefonnummer og/eller e-mailadresse, de oplysninger du har indtastet i
> beregneren (fx årligt elforbrug, forbrugsprofil, solcelleanlæg og
> prisområde) samt resultatet af beregningen.
>
> Formålet er at kontakte dig med rådgivning og et tilbud på batteri
> og/eller solceller. Retsgrundlaget er dit samtykke, jf.
> databeskyttelsesforordningens artikel 6, stk. 1, litra a. Du kan til
> enhver tid trække dit samtykke tilbage ved at kontakte os på [e-mail /
> telefon]. Tilbagetrækningen påvirker ikke lovligheden af behandlingen,
> før samtykket blev trukket tilbage.
>
> Beregneren drives af [operatørens navn] som databehandler på vores vegne
> og efter vores instruks, jf. en databehandleraftale. Oplysningerne
> opbevares på servere i [land/EU] og videregives ikke til andre.
>
> Vi sletter eller anonymiserer oplysningerne [365] dage efter, at du har
> sendt dem, medmindre vi forinden har indgået en aftale med dig, hvor
> oplysningerne indgår i kundeforholdet.
>
> Du har ret til indsigt i de oplysninger, vi behandler om dig, ret til at
> få dem berettiget eller slettet, ret til begrænsning af behandlingen og
> ret til at få dem udleveret i et struktureret format (dataportabilitet).
> Kontakt os på [e-mail]. Du kan klage til Datatilsynet, Carl Jacobsens Vej
> 35, 2500 Valby, www.datatilsynet.dk.
