# Danish terminology and style guide (end-user copy)

Audience: Danish homeowners with no technical or financial background. This
guide applies to all Danish text: the widget (`widget/src/i18n.ts`), the
engine text catalogue (`engine/src/besscalc/texts.py`), the printable report,
error messages, the leads admin/installer UI and the opt-in feature sections.

## Glossary: one term per concept

| Concept | Use | Do not use | Explanation for homeowners (where it is shown) |
|---|---|---|---|
| The product | **batteri** (*batteriet*) | *hjemmebatteri* in running text | "Hjemmebatteri" appears only where the product is first introduced (widget subtitle, report title, demo page heading). |
| Using your own solar power | **egetforbrug** | *selvforbrug*, *eget forbrug* | Explained in the caption of the "Hvor kommer besparelsen fra?" chart. |
| Strategy A | **standardstyring (egetforbrug)** | *standard*, *selvforbrugsstyring* | The battery stores surplus solar power and covers your own consumption. |
| Strategy B | **prisoptimeret styring** | *prisstyring* (for the battery), *smart styring* | The battery charges when power is cheap and is used when it is expensive. |
| Strategy C (opt-in) | **optimeret styring (avanceret)** | | Daily plan computed with mathematical optimisation. |
| Shifting EV / heat-pump use | **prisstyring**, *prisstyret opladning* | *prisoptimeret* (reserved for the battery) | Flexible consumption moved to cheap hours, without a battery. |
| Years to earn back the price | **tilbagebetalingstid** | *tilbagebetaling* as a label, *payback* | Tooltip next to the headline figure. "Tjener sig hjem" may be used as a verb phrase. |
| Discounted lifetime value | **nutidsværdi** | *NPV*, *nettonutidsværdi*, *(NPV)* in labels | Tooltip next to the headline figure; size-comparison footnote. |
| Discount rate | **diskonteringsrente** | *kalkulationsrente* | Only in assumptions and the installer tab; sensitivity text explains it only changes the nutidsværdi. |
| Saving from price differences | **prisforskelle** (chart, report), *gevinst fra prisforskelle* | *arbitrage* in homeowner text | Chart caption: "batteriet lader, når strømmen er billig, og bruger den, når den er dyr". |
| Saving on the grid tariff | **tarifbesparelse** | | Chart caption: the battery covers consumption in the hours with the highest nettarif. |
| Grid tariff | **nettarif** / *nettariffen* | *tarif* alone in homeowner text | |
| Grid company | **netselskab** | *DSO*, *netvirksomhed* | |
| DK1 / DK2 | **elprisområde** | *elområde*, *prisområde*, *netområde* | Postcode tooltip: DK1 west of the Great Belt, DK2 east. |
| Battery state of charge | **ladetilstand** | *SoC*, *opladningsniveau* | |
| Remaining capacity | **restkapacitet** | *SoH* | |
| One full charge + discharge | **(fuld) cyklus**, plural **cyklusser** | *cykler* (means bicycles), *opladninger* | Battery-life section lead. |
| Capacity loss | *mister kapacitet* (homeowner), **degradering** (installer tab/assumptions) | | |
| Peak-power charge (hypothetical) | **effektbetaling** | *betaling for spidsbelastning*, *kapacitetstarif* | Always marked as hypothetical. |
| Grid services | **netydelser via aggregator** | | Explained in the opt-in checkbox text. |
| Day-ahead prices | *elpriser for næste døgn (day-ahead-priser)* | bare *day-ahead* | |
| Tax scenarios | **nedsat elafgift 2026–27, derefter fuld sats** / **fuld elafgift alle år** | *lav/normal/normaliseret elafgift* | |
| Installed price | **installeret pris** | *pris installeret* | |
| E-mail | **e-mail**, *e-mailadresse* | *email*, *emailadresse* | |
| Engine version | **beregnerversion** | *motor v…* | Report/result footer. |

## Formatting rules

- Numbers: decimal comma and thousands dot (`12.345,6`). Widget: `format.ts`
  (`da-DK`); engine: `format_number("da", …)` / `format_decimal`.
- Currency: `1.234 kr.` with a non-breaking space; rates `kr./kWh`, `kr./år`.
  When "kr." ends a sentence there is only one full stop.
- Percent: space before the sign (`25 %`, `%-point`, `procentpoint`, never `pp.`).
- Ranges and intervals: en dash without spaces for numbers (`2026–27`, `kl. 17–21`,
  `6,3–8,1 år`); en dash with spaces between amounts with units (`1.000 kr. – 2.000 kr.`).
- Parenthetical dash (tankestreg): en dash with spaces (` – `), not an em dash.
- Units: `kWh`, `kW`, `kWp`, `kWh/år`; always with a space before the unit.
- Quotation marks in running text: »…«.
- Comma before subordinate clauses (`for at se, om …`, `Bruges, når …`).
- Tone: honest and plain. Never promise savings; uncertain figures are shown
  as intervals, hypothetical scenarios are labelled as such (the capitals in
  `SCENARIE` / `HYPOTETISK` are kept on purpose and asserted by tests).

## Frozen strings – proposed changes not applied

The Danish assumption, sizing-hint and sensitivity texts are compared byte for
byte with `engine/tests/legacy_danish_texts.json` (`test_texts.py`), and the
disclaimer is fixed by SPEC §10. These keys were **not** changed. Proposed
changes, for when the frozen baseline is deliberately re-generated:

| Key (`texts.py`) | Today (example) | Proposal |
|---|---|---|
| `contract` | `spotpris + 5.2 øre/kWh leverandørtillæg` | Decimal comma: `5,2 øre/kWh` (`format_number`). |
| `npv` | `Nutidsværdi (NPV) beregnet med 4.0% diskonteringsrente.` | `Nutidsværdi beregnet med 4,0 % diskonteringsrente (fremtidige besparelser omregnes til dagens kroner).` |
| `escalation` | `+2.0%/år`, `-1.0%/år` | `+2,0 %/år`, `−1,0 %/år`. |
| `realism` | `kendte day-ahead-priser … realismefaktor 0.90` | `kendte elpriser for næste døgn (day-ahead-priser) … realismefaktor 0,90`. |
| `pv` | `Solceller: 6.0 kWp, orientering E_W` | `6,0 kWp, orientering øst/vest` (decimal comma, readable orientation). |
| `tax_scenario` | `Afgiftsscenarie: low_2026_27 … moms 25% …` | Show the label (`nedsat elafgift 2026–27, derefter fuld sats`) instead of the code; `25 %`. |
| `consumption` | `Forbrugsprofil: 'base_ev_hp' …`, `lavere COP`, `20%`, `30%` | Readable profile name (»husstand med elbil og varmepumpe«), `lavere virkningsgrad (COP)`, `20 %`, `30 %`. |
| `consumption_scaled_down`, `no_export`, `dso_approximated` | em dash ` — ` | en dash ` – `. |
| `reference_year` (`source` value) | `(SYNTHETIC placeholder (seed 42) — run fetch_spot.py for real data)` | Danish source text; keep developer hints out of end-user text. |
| `dq_synthetic` | `Kør ingestion-scripts med rigtige data, før resultater vises eksternt.` | Operator instruction shown to homeowners; move to logs/installer view and show e.g. `Tallene er kun til test.` |
| `sell_side` | `Salg afregnes som spot minus indfødningsgebyr …` | `spotpris minus netselskabets indfødningsgebyr` (explain the fee). |
| `degradation` | `Batteridegradering: … fulde ækvivalente cyklusser …` | `Batteriets aldring: … fulde cyklusser (én fuld op- og afladning) …`. |
| `strategy_self_consumption` | `Standardstyring` | `Standardstyring (egetforbrug)` to match the widget. |
| `sens_case_spot_low/high`, `sens_case_tariffs_low/high` | `Spotpriser -30%` | `Spotpriser −30 %` (typographic minus, spaced percent). |
| `sens_case_discount` | `Diskonteringsrente 1.5%` | `Diskonteringsrente 1,5 %`. |
| `tax_label_low_2026_27` | `midlertidigt nedsat elafgift 2026-27` | `nedsat elafgift 2026–27, derefter fuld sats` (one name for the scenario). |
| `tax_label_normalized_post_2027` | `fuld elafgift i alle år` | `fuld elafgift alle år`. |
| `disclaimer` | SPEC §10 wording | No change (fixed by the spec). |

Other proposals not applied (compatibility):

- `api/leads.py` CSV header `Tilbagebetaling lav (år)` / `høj (år)` →
  `Tilbagebetalingstid …`. Not changed: installers may have spreadsheets
  that match on the header text.
- Leads admin (`api/static/admin.html`): "Tenant-id" → "Forhandler-id", to
  match the API messages ("for denne forhandler"). Not changed: the term
  matches the installer onboarding documentation and the embed snippet.
- API validation message `Ugyldige inputdata` → `Ugyldige oplysninger`. Not
  changed: the widget shows its own message per status code, so homeowners
  never see this one.
