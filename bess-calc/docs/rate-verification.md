# Rate verification

Every tariff, tax and fee rate the calculator uses, checked against primary
sources on **2026-12-07**. All amounts are DKK/kWh excluding VAT unless noted.
"Value used" is the value on `main` before this change; "Value found" is what
the source says and what `engine/src/besscalc/config/*.yaml` now holds (each
entry has `source`, `valid_from`, `valid_to` and `verified` fields).

DataHub price list source: Energi Data Service, dataset `DatahubPricelist`,
published by Energinet (prices in DKK per kWh, ex VAT),
<https://api.energidataservice.dk/dataset/DatahubPricelist>. Queries used:
`?start=2025-12-01&limit=0` (all charges with ValidFrom from 1/12 2025) and
`?start=2023-01-01&end=2026-04-02&filter={"GLN_Number":["<GLN>"]}` for older
periods.

## Summary table

| # | Rate | Value used (main) | Value found | Source | Retrieved | Verified |
|---|------|-------------------|-------------|--------|-----------|----------|
| 1 | Elafgift 2026 (`low_2026_27`) | 0.0080 | 0.0080 (0,8 øre), 1/1 2026–31/12 2027 | Lov nr. 1775 af 29/12/2025 § 1 nr. 3, <https://www.retsinformation.dk/eli/lta/2025/1775> (XML: `/xml`); DataHub charge EA-001 "Elafgift" 0.008, valid 2026-01-01..2028-01-01; skat.dk "Midlertidig nedsættelse af elafgiften i 2026 og 2027" | 2026-12-07 | true |
| 2 | Elafgift 2027 (`low_2026_27`) | 0.0080 | 0.0080 | as #1 | 2026-12-07 | true |
| 3 | Elafgift from 2028 (`low_2026_27` default, `normalized_post_2027`) | 0.7616 (2024 rate) | **0.727** in 2026 prices: law sets 60,9 øre/kWh (2015-niveau) from 1/1 2028, regulated by mineralolieafgiftslovens § 32 a; skat.dk: "60,9 øre pr. kWh (2015-niveau) svarende til en afgiftssats på 72,7 øre pr. kWh i 2026 og 2027" | Lov nr. 1775 § 1 nr. 3; <https://skat.dk/erhverv/afgifter-paa-varer-og-ydelser-punktafgifter/godtgoerelse-af-energiafgifter/generelt-om-godtgoerelse-af-energiafgifter-co2-afgift-og-vandafgift> | 2026-12-07 | true (real 2026 level); nominal 2028 rate not yet published |
| 4 | Energinet systemtarif 2026 | 0.051 (2024 rate) | **0.072** | DataHub, Energinet GLN 5790000432752, code 41000 "Systemtarif", 2026-01-01..2027-01-01 | 2026-12-07 | true |
| 5 | Energinet transmissions nettarif 2026 | 0.074 (2024 rate) | **0.043** | DataHub, code 40000 "Transmissions nettarif" | 2026-12-07 | true |
| 6 | Energinet systemtarif 2027 | 0.051 | **0.049** | DataHub, code 41000, 2027-01-01..2028-01-01 | 2026-12-07 | true |
| 7 | Energinet transmissions nettarif 2027 | 0.074 | **0.056** | DataHub, code 40000, 2027-01-01..2028-01-01 | 2026-12-07 | true |
| 8 | Energinet 2028+ | 0.125 total | 0.105 total (2027 held flat) | assumption, no tariffs published | 2026-12-07 | **false** (assumption) |
| 9 | Radius C nettarif, winter low/high/peak | 0.1101 / 0.3302 / 0.9907 | **0.106175 / 0.318524 / 0.955573** (1/10–31/12 2026) | DataHub, Radius Elnet A/S GLN 5790000705689, code DT_C_01 "Nettarif C" | 2026-12-07 | true |
| 10 | Radius C nettarif, summer low/high/peak | 0.1101 / 0.1651 / 0.4295 | **0.106175 / 0.159262 / 0.414082** (1/4–30/9 2026) | as #9 | 2026-12-07 | true |
| 11 | N1 C nettarif, winter low/high/peak | 0.0842 / 0.2526 / 0.7578 | **0.087854 / 0.263563 / 0.79069** (1/1–31/3 and 1/10–31/12 2026) | DataHub, N1 A/S - 131 GLN 5790001089030, code CD "Nettarif C"; N1 A/S - 344 (GLN 5790000611003, T-C-F-T-TD) same rates to 4 decimals | 2026-12-07 | true |
| 12 | N1 C nettarif, summer low/high/peak | 0.0842 / 0.1263 / 0.3284 | **0.087854 / 0.131782 / 0.342632** (1/4–30/9 2026) | as #11 | 2026-12-07 | true |
| 13 | Cerius C nettarif, winter low/high/peak | 0.1156 / 0.3467 / 1.0401 | **0.115336 / 0.346008 / 1.038025** (1/10–31/12 2026) | DataHub, Cerius A/S GLN 5790000705184, code 30TR_C_ET "Nettarif C" | 2026-12-07 | true |
| 14 | Cerius C nettarif, summer low/high/peak | 0.1156 / 0.1734 / 0.4507 | **0.115336 / 0.173004 / 0.449811** (1/4–30/9 2026) | as #13 | 2026-12-07 | true |
| 15 | DSO time bands (00-06 low, 06-17 & 21-24 high, 17-21 peak; winter Oct–Mar) | as config | confirmed by the hourly Price1–24 columns for all three DSOs in 2026 | DataHub (as #9–14) | 2026-12-07 | true |
| 16 | Moms | 0.25 | 0.25, on the full sum incl. tariffs and elafgift | Momsloven LBK nr. 209 af 27/02/2024 § 33 ("Afgiften udgør 25 pct. af afgiftsgrundlaget") and § 27 stk. 2 nr. 1 (afgifter indgår), <https://www.retsinformation.dk/eli/lta/2024/209> | 2026-12-07 | true |
| 17 | Sell-side Energinet fee (`feed_in_fees_dkk_kwh`) | 0.009 | **0.0053** (2026), 0.0042 (2027, not applied) | DataHub, Energinet code 45012 "Balancetarif for produktion" | 2026-12-07 | true |
| 18 | Sell-side DSO feed-in tariff C (new `feed_in_tariff_dkk_kwh`) | not modelled | Radius **0.004158**, N1 **0.011157**, Cerius **0.008429** (2026); 2027: 0.004307 / 0.017757 / 0.009838 | DataHub codes DT_C_I, "C INDF", 30_C_I "Nettarif indfødning C" | 2026-12-07 | true |
| 19 | No elafgift on exported electricity | rule | confirmed: elafgift is levied on electricity consumed in Denmark | Elafgiftsloven § 1, LBK nr. 1284 af 3/11/2023, <https://www.retsinformation.dk/eli/lta/2023/1284> | 2026-12-07 | true |
| 20 | No VAT on private sale of surplus electricity | rule | confirmed for sellers below the registration threshold of 50.000 kr./år (they may opt to register, § 49) | Momsloven § 48 stk. 1 | 2026-12-07 | true |
| 21 | Income tax on sale | not computed (note only) | not verified; the engine does not compute it | — | — | false (out of scope) |
| 22 | Elhandler-tillæg (supplier markup, buy) | 0.04 (default, user-editable) | no regulated value; contract-specific market price | none (no primary source for a market price) | 2026-12-07 | **false** (assumption) |
| 23 | Elhandler fee on bought-back surplus (sell) | 0 (not modelled) | contract-specific, often a few øre/kWh | none | 2026-12-07 | **false** (not modelled) |

## How the values are applied

- **DSO tariffs** are year-indexed since `claude/clean-dso-years` (2026 and the
  published 2027 sheets, later years hold 2027 flat; N1's 2027 season change
  is modelled). See [nettariffer.md](nettariffer.md). The text below describes
  the state before that change. Before it, DSO tariffs were not year-indexed in
  the engine: the 2026 tariff in force
  on the retrieval date was used for every lifetime year (real terms). For Radius
  and Cerius the 2026 tariff started on 1/4 2026; January–March 2026 still had
  the 2025 tariff (Radius 0.0976/0.2929/0.8788, Cerius 0.106463/0.319389/0.958167
  winter). 2027 tariffs (published, not applied):
  - Radius: winter 0.115933/0.3478/1.043399, summer 0.115933/0.1739/0.452139
  - N1 (131): winter 0.098327/0.29498/0.884941, summer 0.098327/0.14749/0.383474
    (N1 also moves the summer season to May–October in 2027)
  - Cerius: winter 0.123319/0.369957/1.109871, summer 0.123319/0.184978/0.480944
- **Energinet** is year-indexed like elafgift (`2026`, `2027`, `default`); the
  lifetime loop shifts each year's buy prices by the elafgift **and** Energinet
  difference to year 1 (same approach as `claude/clean-improvements`).
- **Sell price** = spot − (Energinet balancetarif for produktion + the site
  DSO's "Nettarif indfødning C").
- Fixed subscriptions (DSO net subscription, Energinet/elhandler subscriptions)
  do not depend on consumption timing and are not modelled.

## Notes on other branches

- `claude/fix-elafgift-2026` / `claude/clean-improvements` used 7.2 + 4.3 øre for
  2026 (confirmed) and 10.5 øre total for 2027 split pro rata (6.57 + 3.93). The
  published 2027 split is **4.9 system + 5.6 net**; the total (10.5) was right.
- The 2028 elafgift of 72.7 øre (2026 prices) used on those branches is confirmed.

## Not verified

- Nominal elafgift from 2028 (depends on future index regulation; the law text
  sets the rate only until 31/12 2029). The engine uses the 2026-price level.
- Energinet tariffs from 2028 (not published; 2027 level assumed).
- Supplier (elhandler) markup and buy-back fees: market prices, no primary source.
- Income tax on electricity sales (not computed by the engine).
- skm.dk's rate tables (redirect to svmn.dk, not reachable from this environment);
  the law text and skat.dk were used instead.
