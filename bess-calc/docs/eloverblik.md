# Eget forbrug fra Eloverblik (custom load series)

The customer can replace the standard consumption profile with their own
metered consumption, downloaded from [eloverblik.dk](https://eloverblik.dk)
(DataHub's customer portal). The required path is a **file upload** that is
parsed entirely in the browser; the Eloverblik customer **API** is documented
below as a design note only.

Code: `widget/src/eloverblik/` (parse, align, xlsx, calendar, request),
`widget/src/components/EloverblikUpload.tsx`, engine
`engine/src/besscalc/custom_load.py`, browser engine `standalone/custom_load.js`.
Sample files: `data/samples/eloverblik/` (synthetic, made by
`ingestion/build_eloverblik_samples.py`).

## 1. The export format (Måledata)

What the customer does (Energinet's guide [E1], pages 5–7):

1. Log in on eloverblik.dk (MitID) and tick the box at the far right of the
   metering point ("Hvis overskriften er inaktiv, skal du klikke på boksen
   længst til højre for målepunktet"). Several metering points can be ticked;
   linked child points are included in the same file.
2. "Hent data" → datatype **"Måledata = forbrug"**.
3. Period (both dates inclusive, only the period in which the person was the
   customer on the metering point) and **tidsopløsning**: År, Måned, Dag, Time,
   Kvarter. In the 2023 guide, Kvarter is noted as applying "pt. kun
   nettoafregning og produktionsmålepunkter"; asking for a finer resolution
   than the meter has returns the meter's actual resolution (e.g. hourly
   values for a quarter request on an hourly meter).
4. **Filformat**: Excel (`Meterdata.xlsx`) or CSV. Large Excel exports are
   split over several sheets ("Hvis grænsen nås, oprettes i stedet flere ark").

### Columns

The guide's screenshot of `Meterdata.xlsx` [E1, p. 7] shows:

| Column | Header | Example |
|---|---|---|
| A | `MålepunktsID` | `578040000000002297` (18 digits, GSRN) |
| B | `Fra_dato` | `01-02-2021 00:00:00` |
| C | `Til_dato` | `01-03-2021 00:00:00` |
| D | `Mængde` | `89,4` (kWh) |
| E | `Måleenhed` | `KWH` |
| F | `Kvalitet` | `Målt` |
| G | `Type` | `Tidsserie` |

The CSV export has the same columns, **semicolon separated with decimal
comma** and dates as `DD-MM-YYYY HH:MM:SS`, e.g.
`571313161100187650;01-01-2023 00:00:00;01-01-2023 01:00:00;0,11;KWH;Målt;Tidsserie`
(community parser [C1]). A community test fixture also shows the English UI's
headers `Metering_point_ID;From_date;To_date;Volume;Measuring_unit` and a
leading tab before the id [C2]; both are accepted.

### Time zone, DST, resolution, quality

* The file's times are **Danish local wall-clock time** [C1] (the API, in
  contrast, uses UTC throughout [E2]). On the autumn DST day the 02:00 hour
  therefore appears twice, on the spring day it is missing; [C1] notes its own
  simple parser is "wrong during the switch from CEST to CET". Our parser
  counts repeated wall-clock times per metering point: the first occurrence is
  CEST, the second CET (rows are in time order), so every reading gets a
  unique UTC instant. `Til_dato` is not used (it can read `02:00 → 02:00` on
  the autumn day); the resolution is the most common step between readings.
* Resolution: hourly (`PT1H`) or quarter-hourly (`PT15M`) for time series;
  day/month/year are aggregates [E2]. Daily or coarser files are rejected with
  a request to download "Time" or "Kvarter". Mixed files (e.g. hourly before a
  meter switched to 15 min) are aggregated to hours.
* Quantities have at most 3 decimals, unit `KWH` [E2]. Any other unit is
  rejected.
* Quality codes [E2]: A04 Målt, A03 Estimeret, A02 Mangler (no quantity),
  A05 Ufuldstændig (aggregate with a missing part), A01 Korrigeret (no longer
  used). In the file they appear as Danish text (`Målt`, …). `Mangler` /
  `Ufuldstændig` / empty amounts are treated as gaps; `Estimeret` is used and
  counted in the summary.
* Encoding: UTF-8 (with or without BOM); Windows-1252 is accepted as fallback.

### Multiple metering points, PV owners

The file can contain several metering points (rows tagged by
`MålepunktsID`); the time-series file does **not** say which type a point is.
DataHub's metering point types [E2] include E17 Forbrugsmålepunkt, E18
Produktionsmålepunkt and child points such as D06 "Leveret til net", D07
"Forbrugt fra net", D04 "Overskudsproduktion", D09 "Egenproduktion", D12
"Brutto forbrug". The widget therefore lists every point with its kWh and
lets the customer choose per point: *Forbrug (købt fra nettet)*, *Solgt til
nettet* or *Brug ikke*. Defaults: a point with practically no energy at night
(< 1 % between 22 and 04) is a production/export point; the largest other
point is consumption; further consumption-like points default to *Brug ikke*
(child points can duplicate the parent, so summing them blindly would double
count).

A PV owner's household meter measures **grid exchange**, not consumption:
own solar self-consumption never passes the meter. Detection: an export point
in the file, or — for an import-only file — more than 30 % of summer
(April–August) midday (11–15) hours below 0.05 kWh/h, which a household
without PV practically never shows. The widget then warns if the customer has
not answered "Ja, jeg har solceller".

## 2. Calendar alignment (browser)

1. Window: whole local days, the **latest 365 days** of the consumption
   point(s); a partial last day is dropped.
2. Coverage: at least **335 days** (~11 months) with readings, otherwise an
   error asks for 11–12 months.
3. Gaps (missing slots, also whole days): filled from the same slot ±1…4
   weeks (nearest available), else with the mean of that time of day. The
   summary reports filled hours, days without data and estimated readings.
4. Each local day becomes a wall-clock profile (24 or 96 values); the repeated
   autumn hour is averaged, the skipped spring hour interpolated.
5. Each day of the **reference year** (`REFERENCE_YEAR` in
   `widget/src/eloverblik/calendar.ts`, checked against
   `data/reference/meta.json` by `engine/tests/test_custom_load.py`) takes the
   source day with the **same weekday** nearest in season (cyclic day-of-year
   distance; ≤ 3 days for a full year; ties prefer the more recent day). Import
   and export use the same source day. Public holidays are not aligned.
6. The reference year is emitted slot by slot in local time, so its DST days
   have 23 / 25 hours like the engine's index: 8760 hourly or 35040 quarter
   values (rounded to 0.1 Wh).

## 3. Engine / API

`consumption` gains optional fields (all omitted ⇒ unchanged behaviour and
byte-identical output):

| Field | Meaning |
|---|---|
| `series_kwh` | kWh per slot of the reference year in local time from 1 January 00:00: 8760 hourly or 35040 quarter values; 8784 / 35136 (leap year) accepted, 29 February dropped |
| `export_series_kwh` | metered export (production point), same length |
| `series_net_of_pv` | `true`: `series_kwh` is measured after own PV (implied by an export series) |
| `series_info` | computed by the engine: `sha256`, `points`, `resolution_minutes`, `net_of_pv`, `annual_export_kwh` |

Validation (pydantic, mirrored in `standalone/custom_load.js`): lengths as
above (max 35136 values per series — the size limit), finite non-negative
numbers (strings, booleans, NaN rejected), at most 100 kW average per slot,
total > 0, export same length, export ⇒ net, net ⇒ `pv` present.
`annual_kwh` is derived (left-to-right sum of the values used) and may be
omitted. Hourly values are spread evenly over the four quarters.

### How PV in the data is handled

* **Gross** (no PV, or the PV answer "Jeg overvejer solceller", or "Ja" with
  "Solcellerne var i drift i hele perioden" unticked): load = series; PV is
  modelled from kWp as usual.
* **Net with export** (correct reconstruction): metered import `I`, export
  `E`, modelled PV `P_m` → `P = max(P_m, E − I)`, `load = I − E + P`. Without
  a battery the simulated grid exchange per slot equals the metered `I − E`
  (netted within the slot), the load is never negative, and the modelled PV is
  only raised where the measurement proves more production. The battery thus
  sees the customer's real surplus and residual load.
* **Net without export**: the surplus is unknown. The engine uses `I` as the
  load and credits **no PV surplus** (PV array = 0 in the dispatch), so
  self-consumption savings are **underestimated** (a lower bound) while
  arbitrage/tariff savings on the import are kept. The assumptions say so and
  the widget asks for the production point. (Adding modelled PV to a net
  series would double count self-consumption; estimating the surplus from the
  model alone mixes a different weather year with metered data.)

### Caching and privacy

* `input_echo` never contains the values: `series_kwh`, `export_series_kwh`
  and `series_net_of_pv` are dropped, `series_info` (digest) stays. The echo
  validates (lead submission) but cannot be simulated again (422 / "send selve
  måleserien").
* Cache keys (`api/simcache.py`, the lifetime cache in `reuse.py`) use
  `custom_load.key_dump`: the values are replaced by `series_info.sha256` plus
  a marker that values were sent. The engine's array caches key on the digest.
* Leads (`api/leads.py`) store request and result without series values
  (only the digest and the derived annual kWh), even if a client posts them.
* Standalone demo: the file, the series and the calculation stay in the
  browser tab (in-page engine; leads are in-memory only and compacted too).
* The API process holds the series only while computing and, bounded, in its
  in-memory caches (digest-keyed arrays, ≤ 32 entries); nothing is written to
  disk. The metering point id never leaves the browser. A reverse proxy
  should allow request bodies of ~1.5 MB (two 35040-value series).

## 4. Eloverblik customer API (design note, not implemented)

`api.eloverblik.dk` was **not reachable** from the build environment (proxy
refusal, 2026-12-08), so only the file upload is implemented. From the
technical description [E3]:

* Base URL `https://api.eloverblik.dk/customerapi/` (Swagger:
  `/customerapi/index.html`); `GET /api/isalive` (503 when unavailable).
* The customer creates a **refresh token** (JWT) in the Eloverblik portal.
  `GET /api/token` with `Authorization: Bearer <refresh token>` returns a
  **data access token valid for 24 hours**, sent as
  `Authorization: Bearer <access token>` on all data calls.
* `GET /api/meteringpoints/meteringpoints?includeAll={bool}` lists the
  customer's metering points; `POST /api/meteringpoints/meteringpoint/getdetails`
  returns master data (incl. `typeOfMP`, e.g. E17/E18/D06/D07 [E2]).
* `POST /api/meterdata/gettimeseries/{dateFrom}/{dateTo}/{aggregation}` with
  dates `YYYY-MM-DD`, aggregation `Actual | Quarter | Hour | Day | Month |
  Year` and a body listing metering point ids. Only the previous 5 years +
  the current year are available. The response holds one
  `MyEnergyData_MarketDocument` per point → `TimeSeries` (`businessType` A04
  consumption / A01 production) → one `Period` per day (UTC `timeInterval`,
  `resolution` PT15M/PT1H) → `Point` (`position` 1–96,
  `out_Quantity.quantity`, `out_Quantity.quality` A01–A05) [E2, E3].

Design if enabled later: a server-side endpoint that takes the refresh token
once (never stored), fetches the last 12 months with `Hour` (or `Actual`) for
the chosen points, maps positions to UTC instants (`start + (position−1) ×
resolution`) and returns readings in the same `MeterPoint` shape the browser
parser produces, so the alignment above and the request stay unchanged.
Because the API is UTC-based, the DST ambiguity of the file does not arise.
The token would have to transit the operator's server (or a browser CORS
call, if Eloverblik allows it — unverified), which is a privacy and security
decision for the operator; the upload path avoids it.

## Sources

* [E1] Energinet, *Eloverblik – Visning af forbrug* (doc. 23/01389-3), PDF,
  https://energinet.dk/media/wiepitns/visning-af-forbrug.pdf — retrieved
  2026-12-08 (export dialog, Meterdata.xlsx columns and example).
* [E2] Energinet DataHub, *Customer and third party API for DataHub
  (Eloverblik) – data description* (doc. 19/11830-2, 24 June 2024),
  https://energinet.dk/media/4beb0pgg/customer-and-third-party-api-for-datahub-eloverblik-data-description_validfrom_20240626.pdf
  — retrieved 2026-12-08 (metering point types, resolutions, quality codes,
  UTC, 3 decimals, KWH).
* [E3] Energinet DataHub, *Customer and third party API for DataHub
  (Eloverblik) – technical description* (doc. 19/11830-1, revision history to
  27-03-2025),
  https://energinet.dk/media/3ykdgxol/customer-and-third-party-api-for-datahub-eloverblik-technical-description.pdf
  — retrieved 2026-12-08 (endpoints, tokens, 5-year limit).
* [C1] Community parser of the CSV export (header, `;`, `DD-MM-YYYY
  HH:MM:SS`, Danish time and the DST caveat),
  https://github.com/lemmih/house/blob/HEAD/solar/src/meter_data_csv.rs —
  retrieved 2026-12-08. Not an official specification.
* [C2] Community test fixture with the English headers,
  https://github.com/petermefrandsen/energy-utilisation (file
  `src/lib/engine/engine.test.ts`) — retrieved 2026-12-08. Not official.

Not verified (no access to a real export from this environment): the exact
CSV quoting/BOM, the text of non-"Målt" quality values in files, and how the
CSV writes the repeated autumn hour. The parser is tolerant on all three; the
first real customer file should be checked against these assumptions.
