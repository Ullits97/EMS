# Elaftaler: tillæg, fastpris og betaling for solgt strøm

Kundens elaftale ("Din elaftale" i Overblik, sektionen "Elaftale" i Avanceret)
er valgfri. Angives intet, regner beregneren som før: timepris med et
leverandørtillæg på 4 øre/kWh ekskl. moms (5 øre inkl. moms), og salg afregnes
til spotpris minus Energinets og netselskabets indfødningstarif.

## Sådan regner motoren (engine/src/besscalc/contract.py)

Alle købspriser i motoren er i kr./kWh **ekskl. moms**; moms (25 %,
`taxes.yaml: vat_rate`) lægges på hele købsprisen, også leverandørtillægget og
fastprisen. Widgetten tager imod øre/kWh **inkl. moms**, som de står på
elregningen og elselskabernes prissider, og omregner (5 øre inkl. moms =
0,04 kr. ekskl. moms).

| Felt (`site`) | Betydning | Indgår i |
|---|---|---|
| `supplier_markup_dkk_kwh` | Tillæg til spotprisen ved timepris (findes i forvejen, standard 0,04) | købspris: `(spot + tillæg) × 1,25` |
| `contract: "fixed"` + `fixed_price_dkk_kwh` | Fastpris for selve elen | købspris: `fastpris × 1,25` hver time (tillægget bruges ikke) |
| `sell_fee_dkk_kwh` | Elhandlerens gebyr på solgt strøm | salgspris: `spot − (indfødningstarif + gebyr)` |
| `sell_price_fixed_dkk_kwh` | Fast betaling pr. solgt kWh | salgspris: `fast pris − indfødningstarif` |
| `subscription_dkk_month` | Abonnement hos elselskabet | **ingenting** — betales med og uden batteri; nævnes kun i forudsætningerne |

Nettarif, Energinets tariffer og elafgift er de samme for alle elselskaber og
regnes altid med som hidtil.

**Indfødningstarif:** Energinets balancetarif for produktion og netselskabets
"Nettarif indfødning C" (verificeret i `taxes.yaml` og `tariffs.yaml`, se
`docs/rate-verification.md`) trækkes altid fra salgsprisen
(`prices.feed_in_fees`). Elaftalen lægger kun elhandlerens eget gebyr eller en
fast salgspris oveni; netgebyrerne gentages ikke.

**Salg er uden moms** for private under momsgrænsen (momsloven § 48, stk. 1),
derfor omregnes salgsfelterne ikke.

## Fastpris og batteriet

Med fastpris er elprisen den samme hver time. Der er derfor ingen
spotprisforskel at udnytte: prisarbitrage giver ingen gevinst, og
"Arbitrage" i resultatet bliver nul eller let negativ (tab ved op- og
afladning). Batteriet kan stadig spare ved

* at gemme egen solstrøm i stedet for at sælge den billigt, og
* at undgå nettariffens dyre timer (spidslast kl. 17–21), fordi nettariffen
  stadig varierer over døgnet.

Prisoptimeret styring (B′) har en regel om "ingen opladning i døgnets
dyreste kvartil". Med fastpris har købsprisen kun nettariffens tre niveauer,
så kvartilen ville ramme hele dagtimerne og forbyde at gemme solstrøm. Ved
fastpris blokerer B′ derfor kun opladning i døgnets dyreste timer
(`FIXED_PRICE_NO_CHARGE_QUANTILE = 1.0`); opladning fra nettet sker stadig kun,
når den kan betale sig efter tab. Eksempel (golden case b: 6 kWp, 10 kWh,
DK1/N1, 15 år), gns. besparelse pr. år:

| | Standardstyring | Prisoptimeret (B′) | Optimal (beta) | Arbitrage B′ |
|---|---|---|---|---|
| Timepris (standard) | 2.456 kr. | 2.836–2.879 kr. | 3.031–3.061 kr. | 256 kr./år |
| Fastpris 90 øre ekskl. moms | 2.781 kr. | 2.869–2.879 kr. | 2.959–2.968 kr. | −52 kr./år |

(Uden den tilpassede regel ville B′ ved fastpris falde til ca. 260–512 kr./år.)

## Typiske tillæg i 2026 — derfor ingen forudindstillinger

Vi har ikke kunnet hente elselskabernes egne prissider eller Forbrugerrådet
Tænks testresultater (betalingsmur; sider ikke tilgængelige fra
beregningsmiljøet). Tallene nedenfor stammer fra søgeresultater og
sekundærkilder, flere uden angivelse af om beløbet er inkl. eller ekskl. moms.
De er derfor **ikke** brugt som forudindstillede elselskaber, kun som et
interval i hjælpeteksten ("eksempler fra 2026 ligger fra ca. 4 til 18 øre").

| Oplysning | Kilde | Dato |
|---|---|---|
| NRGi hæver spottillægget fra 4 til 8 øre/kWh fra 1/2 2026 (moms ikke angivet) | mobilsiden.dk, "NRGi sænker prisen på serviceaftaler og hæver spotpristillægget", https://mobilsiden.dk/?p=247371 | 2026, set 2026-12-08 |
| Produkt i Tænks test: "El til børspris + 6 øre/kWh" (Gasel) | https://taenk.dk/test/elselskaber/gasel-el-til-boerspris-6-oerekwh | test offentliggjort 2026-03-12 (produkter fra feb. 2026), set 2026-12-08 |
| Tænk: 96 elaftaler fra 52 selskaber; tillæg og abonnement er det, der adskiller selskaberne | https://taenk.dk/test/elselskaber | 2026-03-12, set 2026-12-08 |
| Andel Energi TimeEnergi: tillæg ca. 0,18 kr./kWh inkl. moms (privat beregning, ikke officiel) | https://steen-toft.dk/fysik/elberegn/beregn/Elberegning_DK_maj_2026.pdf | maj 2026, set 2026-12-08 |
| Gennemsnitlig fastpris hos en række store elselskaber 138,16 øre/kWh inkl. moms (kun selve elen) | OK, pressemeddelelse "Fastpris på strøm er en dyr fornøjelse for danske elkunder", https://via.ritzau.dk/pressemeddelelse/14897159/fastpris-pa-strom-er-en-dyr-fornojelse-for-danske-elkunder | 2026-04-27, set 2026-12-08 |
| Gebyr for at købe overskudsstrøm: 0–5 øre/kWh (Selectra) mod 5–15 øre/kWh (Smartsolar) — kilderne er uenige | https://selectra.dk/salg-af-overskudsstroem, https://smartsolar.dk/solceller/salg-af-strom-til-nettet | 2026, set 2026-12-08 |
| Overskudsstrøm afregnes efter afregningsgruppe 3 (øjebliksafregning) til spotpris | 1Komma5, https://1komma5.com/dk/solceller/salg-af-strom-solceller/ | set 2026-12-08 |
| Elselskaber skal oplyse tillæg til spotprisen særskilt i øre pr. kWh og faste abonnementer særskilt | Energistyrelsen, https://ens.dk/media/8491/download | set 2026-12-08 |

Bemærk: Selectra angiver Energinets gebyr på solgt strøm til 1,03 øre/kWh,
mens motorens verificerede DataHub-sats (balancetarif for produktion 2026) er
0,53 øre/kWh. Motoren bruger den verificerede sats.

**Forslag:** Forudindstillinger pr. elselskab kan tilføjes, når der er adgang
til selskabernes egne prisblade (med dato og angivelse af moms), fx via en
datafil med kilde og gyldighedsperiode som `tariffs.yaml`.
