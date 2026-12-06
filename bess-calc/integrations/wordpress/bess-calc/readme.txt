=== BESS Beregner ===
Contributors: besscalc
Tags: batteri, solceller, beregner, energi, hjemmebatteri
Requires at least: 5.8
Tested up to: 6.7
Requires PHP: 7.4
Stable tag: 0.1.0
License: Proprietary

Indlejr batteriberegneren (økonomi for hjemmebatteri i Danmark) på jeres WordPress-side med én kortkode.

== Description ==

Pluginnet indsætter den white-label batteriberegner, I har fået adgang til, via kortkoden `[bess_calc]`.
Scriptet indlæses kun på sider, hvor kortkoden bruges.

Kortkodens parametre:

* `tenant` – jeres tenant-id (standard: værdien fra indstillingssiden).
* `method` – `script` (standard) eller `iframe`.
* `bg` – `transparent` giver gennemsigtig baggrund (kun ved `method="iframe"`).
* `height` – starthøjde i pixel for iframe (standard 900; justeres automatisk).

Eksempler:

`[bess_calc]`
`[bess_calc tenant="demo"]`
`[bess_calc method="iframe" bg="transparent"]`

Flere kortkoder på samme side er tilladt.

== Installation ==

1. Upload mappen `bess-calc` til `/wp-content/plugins/` (eller upload zip-filen under Plugins → Tilføj nyt).
2. Aktivér pluginnet under Plugins.
3. Gå til Indstillinger → BESS Beregner og angiv beregnerens adresse (fx `https://beregner.example.dk`) og jeres standard-tenant.
4. Indsæt `[bess_calc]` på en side.

== Frequently Asked Questions ==

= Beregneren vises ikke =

Kontrollér at adressen under Indstillinger → BESS Beregner er korrekt og starter med https://. Administratorer ser en besked på siden, hvis noget mangler.

= Mit tema eller et cache-plugin forstyrrer scriptet =

Brug `method="iframe"`. Så kører beregneren isoleret fra temaets CSS og JavaScript.

== Changelog ==

= 0.1.0 =
* Første version: kortkode, indstillingsside, script- og iframe-indlejring.
