# Indlejring af batteriberegneren

Der er tre måder at sætte beregneren ind på jeres hjemmeside. Den nemmeste
vej til den rigtige kode er snippet-generatoren på **`<beregnerens adresse>/embed-snippet`**:
vælg tenant og metode, og tryk »Kopiér kode«.

I eksemplerne herunder står `https://beregner.example.dk` for beregnerens
adresse og `demo` for jeres tenant-id. Begge får I af leverandøren.

## 1. Script-tag (anbefalet, hvis I kan indsætte JavaScript)

```html
<div data-bess-calc data-tenant="demo" data-api="https://beregner.example.dk"></div>
<script src="https://beregner.example.dk/widget.js" defer></script>
```

- Beregneren tegnes direkte i siden og vokser selv med indholdet.
- Flere beregnere på samme side: gentag `<div data-bess-calc …>` (scriptet
  skal kun med én gang; kommer det med flere gange, sker der ikke noget galt).
- Den gamle form `<div id="bess-calc" …>` virker fortsat uændret.
- Begrænsning: hvis jeres tema har meget aggressiv CSS, kan den slå igennem
  på beregneren. Brug så iframe.

## 2. iframe (virker overalt, også i website-byggere)

```html
<iframe src="https://beregner.example.dk/embed/demo" data-bess-calc-iframe
        title="Batteriberegner" loading="lazy"
        style="width:100%;height:900px;border:0"></iframe>
<script src="https://beregner.example.dk/embed/iframe-resizer.js" async></script>
```

- `iframe-resizer.js` (lille, uden afhængigheder) tilpasser automatisk
  rammens højde, så der ikke kommer dobbelte scrollbarer — også når
  resultatet vises og siden bliver længere.
- Kan I **ikke** indsætte scriptet, så drop det og sæt en fast højde
  (fx `height:1400px`). Rammen kan så scrolle internt.
- Parametre på adressen:
  - `?bg=transparent` — gennemsigtig baggrund rundt om beregnerens kort, så
    jeres sides baggrundsfarve skinner igennem.
  - `?lang=en` — sendes videre til beregneren som `data-lang` (forberedt til
    flere sprog; teksterne er p.t. danske).
- Sikkerhed: højdebeskeder accepteres kun fra netop den iframe og kun fra
  beregnerens domæne, og beregneren sender kun højden tilbage til det
  domæne, der har bedt om den. Leverandøren kan desuden begrænse, hvilke
  domæner der overhovedet må vise iframen (se »For leverandøren« nedenfor).

## 3. WordPress-plugin

Mappen `integrations/wordpress/bess-calc/` er et færdigt plugin (ingen build).

1. Zip mappen `bess-calc` og upload den under *Plugins → Tilføj nyt → Upload plugin*
   (eller kopiér mappen til `wp-content/plugins/`). Aktivér pluginnet.
2. *Indstillinger → BESS Beregner*: angiv beregnerens adresse og standard-tenant.
3. Indsæt kortkoden på en side:

```
[bess_calc]
[bess_calc tenant="demo"]
[bess_calc method="iframe" bg="transparent"]
```

Scriptet indlæses kun på sider med kortkoden. Brug `method="iframe"`, hvis
temaet eller et optimerings-/cache-plugin forstyrrer beregneren.

## Website-byggere

| Platform | Anbefalet metode | Sådan |
| --- | --- | --- |
| **Wix** | iframe | Tilføj → *Indlejr kode* → *Indlejr HTML* (»Custom embed«) → vælg *Kode* og indsæt iframe-koden **inkl.** resizer-scriptet. Wix lægger selv koden i en iframe, så sæt elementets højde generøst (fx 1400 px) — automatisk højde virker kun inde i Wix' egen ramme. Wix' *Velo*/»Custom code« i sidehovedet kræver betalt plan. |
| **Squarespace** | iframe eller script | *Kodeblok* (Code Block) virker på Business-plan og op; indsæt iframe-koden med resizer-scriptet. Script-tag-varianten virker også i kodeblokken. På Personal-planen er JavaScript slået fra — brug kun iframen med fast højde. |
| **Webflow** | script eller iframe | *Embed*-elementet (Add → Components → Code Embed) tager begge varianter. Custom code kræver betalt site-plan for at blive publiceret. Script-varianten giver den mest »indbyggede« oplevelse. |
| **Shopify** | script | *Tilpas tema → Tilføj sektion → Brugerdefineret Liquid/HTML* og indsæt script-varianten. |
| **One.com / Simply.com sidebyggere** | iframe | Brug HTML-/»Indlejr«-elementet med iframe-koden; virker scriptet ikke, så fast højde. |

Generelt: hvis platformen kun tilbyder en »Indlejr URL«-boks (ikke HTML),
så indsæt `https://beregner.example.dk/embed/demo` og sæt højden manuelt.

## Fejlsøgning

- **Tom boks**: tjek at adressen er korrekt og starter med `https://`, og at
  jeres side ikke blokerer scripts fra beregnerens domæne (Content-Security-Policy).
- **iframen bliver ikke højere**: tjek at `data-bess-calc-iframe` står på
  iframen, og at `iframe-resizer.js` bliver indlæst efter iframen eller med `async`.
- **»Afviste at oprette forbindelse« i iframen**: jeres domæne er ikke på
  leverandørens liste over tilladte domæner (se nedenfor).

## For leverandøren

- `/embed/{tenant}` sender ingen `X-Frame-Options`, så alle domæner kan vise
  iframen. Vil I begrænse det for en tenant, tilføj i `api/tenants/<id>.yaml`:

  ```yaml
  embed:
    allowed_origins: ["https://www.installatoer.dk"]
  ```

  Så sendes `Content-Security-Policy: frame-ancestors 'self' <domæner>`, og
  højde-broen i beregneren svarer kun de domæner.
- Miljøvariabler (valgfri): `BESSCALC_EMBED_WIDGET_URL` (script-adresse i
  `/embed`-siden, fx et CDN) og `BESSCALC_EMBED_API_BASE` (API-adresse;
  standard er samme domæne).
