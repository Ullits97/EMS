# BESS Calculator (white-label)

Simulation-based home battery (BESS) economics calculator for the Danish
market: a deterministic Python engine, a FastAPI backend, and an embeddable
React widget. See `SPEC.md` for the full spec; code and comments are English,
end-user UI text is Danish.

> **Data status:** the committed reference datasets under `data/reference/`
> are **synthetic placeholders** (flagged in `meta.json` and warned about in
> every result). Run the ingestion scripts below on a machine with network
> access, and populate the `TODO verify` tariff/tax rates in
> `engine/src/besscalc/config/`, before showing results to anyone — see
> "Going live with real data" below.

## Quickstart

```bash
# 1. Engine (Python 3.11+)
pip install -e engine[dev]

# 2. Reference data (offline synthetic fallback; see "Real data" below)
python ingestion/build_synthetic_reference.py
python ingestion/build_consumption.py

# 3. Tests
python -m pytest engine/tests api/tests

# 4. API + demo
pip install fastapi uvicorn
uvicorn api.main:app --port 8000
# open http://localhost:8000/demo  (uses the committed widget bundle)
```

The `/demo` page serves `widget/embed/demo.html`, a fake installer site that
embeds the widget via the script-tag contract:

```html
<div id="bess-calc" data-tenant="demo" data-api="http://localhost:8000"></div>
<script src="http://localhost:8000/widget.js"></script>
```

## Going live with real data (one command)

On a machine that can reach `api.energidataservice.dk` and
`re.jrc.ec.europa.eu`:

```bash
python tools/go_live.py --year 2025
```

It runs, stopping at the first failure:

1. **fetch** — `ingestion/fetch_spot.py --year 2025` (Energi Data Service:
   hourly `Elspotprices` + 15-min `DayAheadPrices`, merged, DKK/MWh → DKK/kWh)
   and `ingestion/fetch_pv.py --year 2025` (PVGIS, UTC hours mapped onto the
   reference year, hourly kWh split into quarters). Each download is
   validated **before anything is written** (`ingestion/validation.py`):
   35,040 / 35,136 15-min rows (8,760 / 8,784 hourly before upsampling), no
   gaps/duplicates/NaN, DST days with 92/100 slots, DKK/kWh units, plausible
   price range and PV yield/solar-noon timing. On success `meta.json` gets
   `synthetic: false` (once *both* spot and PV are real), source URLs and
   fetch timestamps; raw responses go to `data/raw/` (gitignored).
2. **validate** — `ingestion/validate_reference.py` re-checks every committed
   Parquet, their common year, and `meta.json`.
3. **update goldens** — `engine/tests/update_goldens.py` (real data changes
   the expected results; review the diff).
4. **test** — `python -m pytest engine/tests api/tests -q`.
5. **check config** — `tools/check_config.py --strict` fails until every
   tariff/tax value is `verified: true` and unexpired.

`--skip-fetch` starts at step 2 (data fetched elsewhere); `--skip-goldens`,
`--skip-tests` are also available. Then review
`git diff engine/tests/golden_expected.json data/reference/` and commit.
The steps can also be run individually with the commands above.

### Tariff/tax provenance

Every value in `engine/src/besscalc/config/{tariffs,taxes}.yaml` carries
`source` (official publication + URL), `valid_from`, `valid_to` and
`verified` (schema in the `tariffs.yaml` header; the engine loader strips
these, so legacy plain numbers still load). All are `verified: false` and
the URLs were written without network access. To verify: open the source,
correct value/dates, set `verified: true` (DSO bands share one YAML anchor
per price sheet), then

```bash
python tools/check_config.py            # list unverified / expired / source-less values
python tools/check_config.py --strict   # exit 1 while anything is open (CI / go-live gate)
```

The engine adds **one** consolidated Danish line to `assumptions[]` when the
reference data is synthetic (starts with `ADVARSEL`), when used rates are
unverified (`… ikke verificeret …`), or when a simulated year lies outside a
rate's validity (rate extrapolated unchanged). `GET /health` includes a short
`data` summary; `GET /api/v1/data-status` reports the full provenance
(synthetic flag, `meta.json`, spot data years/rows per area, config
verification counts by file).

## Widget development

```bash
cd widget
npm install
npm run build     # -> dist/widget.js (single IIFE bundle, committed)
```

## Layout

```
engine/      Python simulation engine (besscalc package + tests)
data/        reference-year Parquets (committed) + raw downloads (ignored) + leads.db (local, ignored)
ingestion/   one-off data-fetch/build/validation scripts (runtime never calls the network)
tools/       operator tools: check_config.py (provenance gate), go_live.py
api/         FastAPI app + per-tenant YAML config (api/tenants/<id>.yaml)
widget/      React 18 + Vite embeddable widget + embed/demo.html
```

## Multi-tenant

One YAML per tenant in `api/tenants/` (branding + battery product catalog).
No auth/admin UI in the MVP; copy `demo.yaml` to onboard a tenant.

## Lead capture (proof of concept)

A deliberate exception to the "no database" MVP stance (SPEC §13/§40), scoped
to prove out sales value for installers: when a customer opts in with
contact info on the widget's result screen, it's saved to a local SQLite DB
(`data/leads.db`, gitignored — never committed, contains PII) and the
tenant's installer is emailed a summary. Config, all optional/env-based:

- Per tenant, in `api/tenants/<id>.yaml`, add a `leads:` block with
  `notify_email` (where new-lead emails go) and `api_key` (required as the
  `X-Leads-Key` header on `GET /api/v1/tenants/<id>/leads`). Omit the block
  entirely to leave lead capture off for that tenant (`leads_enabled: false`
  in the public catalog response, which the widget uses to hide the form).
- `BESSCALC_LEADS_DB` — override the SQLite file path (default `data/leads.db`).
- `SMTP_HOST`/`SMTP_PORT`/`SMTP_USER`/`SMTP_PASSWORD`/`SMTP_FROM` — outbound
  mail server. If `SMTP_HOST` is unset, sending is skipped (logged) rather
  than failing the request, so local dev/demo works without a real mailbox.

## Open items for the product owner (SPEC §14)

- Populate real tariff rates (`tariffs.yaml`) and elafgift values (`taxes.yaml`) — all marked `TODO verify` / `verified: false`; `tools/check_config.py` lists them.
- Verify feed-in fees and prosumer sell-side tax treatment.
- Replace synthetic reference data with a real reference year.
- Provide real tenant branding and priced battery products.
- Legal review of the disclaimer wording before external use.
