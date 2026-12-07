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
# 1. Engine (Python 3.11+) — or `make install` for the pinned CI toolchain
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

Consumption profiles are synthetic by design and built offline with
`python ingestion/build_consumption.py` (base household, EV, heat pump); they
are not part of `go_live.py`.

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

The engine adds **one** consolidated line to `assumptions[]` (Danish, or
English with `language: "en"`; text in `texts.py`) when the reference data is
synthetic (starts with `ADVARSEL` / `WARNING`), when used rates are
unverified (`… ikke verificeret …` / `… not verified …`), or when a simulated year lies outside a
rate's validity (rate extrapolated unchanged). `GET /health` includes a short
`data` summary; `GET /api/v1/data-status` reports the full provenance
(synthetic flag, `meta.json`, spot data years/rows per area, config
verification counts by file).

## Price sensitivity

The engine replays one reference year for the whole lifetime. Two opt-in
tools show how much results depend on future prices:

- `scenario.spot_escalation_rate` / `scenario.tariff_escalation_rate`
  (fractions per year, default 0 = unchanged results) escalate spot prices
  and DSO + Energinet tariffs from year 2.
- `POST /api/v1/simulate` with `"include_sensitivity": true` (or
  `POST /api/v1/sensitivity` for the block alone) adds savings, payback and
  NPV under named cases — spot ×0.7/×1.3, tariffs ×0.8/×1.2, the other tax
  scenario, discount rate ±2 pp — plus a tornado ranking and a
  price-uncertainty envelope. Price cases simulate only the first year of
  each elafgift regime and follow the base run's year-to-year trajectory
  otherwise (`besscalc/sensitivity.py`); measured NPV error vs. full
  lifetime runs on the golden cases is < 1% of the battery price.

## Widget development

```bash
cd widget
npm ci
npm test          # Vitest unit tests for the pure modules (src/*.test.ts)
npm run build     # -> dist/widget.js (single IIFE bundle, committed)
```

The build is byte-for-byte deterministic, so CI rebuilds the bundle and fails
if the committed `dist/widget.js` differs: rebuild and commit it whenever you
change widget source.

## Developer tooling

All commands run from `bess-calc/`. `make` (or `make help`) lists targets:

| Target              | What it does                                                        |
|---------------------|---------------------------------------------------------------------|
| `make install`      | `pip install -r requirements-dev.txt` + `npm ci` in `widget/`       |
| `make test`         | pytest for `engine/tests` and `api/tests`                           |
| `make lint`         | `ruff check engine api ingestion`                                   |
| `make cov`          | tests with coverage, fails under 85 % (`COV_MIN=…` to override)     |
| `make goldens`      | re-baseline golden outputs (`engine/tests/update_goldens.py`)       |
| `make widget`       | widget type-check + Vitest + build                                  |
| `make widget-check` | `make widget`, then fail if the committed bundle is stale           |
| `make demo`         | API + demo page with `--reload` on `PORT` (default 8000)            |
| `make docker`       | build the `bess-calc` Docker image                                  |
| `make ci`           | lint + cov + widget-check, i.e. what CI runs (minus Docker)         |

The Makefile sets `PYTHONPATH=engine/src`, so the engine needn't be
pip-installed; pass `PYTHON=/path/to/python` to use a specific interpreter.

**Dependencies.** `requirements.txt` pins the runtime stack (engine + API,
used by the Docker image); `requirements-dev.txt` adds pytest, coverage and
ruff. `engine/pyproject.toml` keeps the looser ranges for the package itself.
Lint rules are set explicitly in `ruff.toml` (E4/E7/E9/F, line length 100)
so they don't drift with ruff's changing defaults.

**CI.** `.github/workflows/bess-calc.yml` (repo root) runs on pushes and pull
requests touching `bess-calc/**` with three jobs:

- *Python 3.11*: ruff, then pytest with `--cov=besscalc --cov-fail-under=85`.
- *Node 22 widget*: `npm ci`, `tsc --noEmit`, `npm test`, `npm run build`,
  and a check that `widget/dist/widget.js` matches the fresh build.
- *Docker*: builds the image and smoke-tests `/health`, the demo catalog,
  `/demo`, `/widget.js` and one `/api/v1/simulate` call.

**Docker.**

```bash
docker build -t bess-calc .
docker run --rm -p 8000:8000 bess-calc     # http://localhost:8000/demo
```

The image is `python:3.11-slim` running uvicorn on port 8000 as a non-root
user. It contains the engine, API, tenant configs, `data/reference` and a
widget bundle built from source in a Node stage. Lead captures go to
`/app/var/leads.db` (`BESSCALC_LEADS_DB`); mount a volume there to keep them.
Override the reference data with `BESSCALC_DATA_DIR` plus a mounted volume.

### Postcode → price area / grid company

`widget/src/data/postcodes.json` maps every Danish postcode (Copenhagen street
codes 1000–1999 as blocks) to town, price area and most likely grid company
(DSO). It is generated by `widget/scripts/build_postcodes.py` — edit the
script, then run `python scripts/build_postcodes.py` from `widget/`.
Price area follows the Great Belt: 1xxx–4xxx (Zealand, Lolland-Falster, Møn,
Bornholm, small islands) = DK2, 5xxx–9xxx (Funen, Jutland, Ærø, Samsø, Anholt,
Læsø) = DK1.

**The DSO assignment is UNVERIFIED** (written without network access) —
TODO verify against Green Power Denmark / Energinet DSO area data. Only N1,
Radius and Cerius have tariffs; for any other DSO the widget says so in Danish,
uses N1 (DK1) or Cerius (DK2) tariffs as an approximation, and sends
`site.dso_display_name` so the API's `assumptions[]` names the real DSO and the
approximation. Users can override the DSO in a select.

### Widget smoke test (Playwright)

`widget/e2e/smoke.mjs` drives the `/demo` page of an already running API in
Chromium at 1280px and 360px: validation messages, keyboard tooltips, focus
moving to the result, the aria-live announcement, disclaimer/assumptions
visibility, no horizontal overflow, "back" keeping the input, and the
API-error / API-down states. It starts nothing itself and needs `playwright`
resolvable by Node (e.g. a global install plus `NODE_PATH`).

```bash
uvicorn api.main:app --port 8000 &          # from bess-calc/, PYTHONPATH=engine/src
BESS_API_URL=http://localhost:8000 node widget/e2e/smoke.mjs
# optional: SCREENSHOT_DIR=/tmp/shots CHROMIUM_PATH=/path/to/chromium
```

Note: the happy path submits the lead form only empty (to check validation),
so it never writes to the leads DB.

### Result report and share link

Result sharing (widget only, no backend involved):

- **Gem / print rapport** opens an installer-branded, A4 print-optimised
  report (`ResultReport.tsx`, `report.css`) and uses the browser's own
  print-to-PDF; no PDF library. While it is open, the print stylesheet hides
  the host page so only the report prints.
- **Kopiér link til resultatet** copies the page URL with the form inputs in
  the hash (`#bc_v=1&bc_pc=…`, see `shareLink.ts`). Opening it restores the
  inputs and recalculates. Only inputs are encoded, never results or contact
  details; malformed, old-version or catalog-mismatched hashes are ignored.
## Standalone browser demo (no server)

`standalone/` is a serverless version of the demo for sharing as a static
page: the unchanged `widget/dist/widget.js` runs against a fetch shim
(`standalone/shim.js`) that answers every API call the widget makes
(`/catalog`, `/simulate`, `POST`/`GET /leads`) in-page, using a JavaScript
port of the engine (`standalone/engine.js`).

```bash
cd widget && npm run build && cd ..      # only if widget source changed
python standalone/build.py               # -> standalone/dist/ (gitignored, ~4.7 MB)
python -m http.server 8000 -d standalone/dist   # open http://localhost:8000/
```

- `build.py` exports the reference data and config through the engine's own
  loaders (`reference.json` = config + tenant catalog, `reference-data.json` =
  Float64 arrays as base64, since some static hosts refuse `.bin` files) and
  copies the page, engine, shim and widget bundle. `--tenant <id>` picks
  another `api/tenants/<id>.yaml`; `--out` another folder.
- Publish by uploading the folder's six files to any static host (GitHub
  Pages, Netlify, S3, a claude.ai artifact with the data files as supporting
  files). It must be served over HTTP(S); `file://` blocks the data fetches.
- Leads are kept in memory in the browser tab only; the page says so in
  Danish next to the lead form and lists them in a "Demo-indbakke". Nothing
  is sent anywhere. `GET /leads` in the shim takes `X-Leads-Key: demo`.
- The JS engine must stay in lockstep with `besscalc`:
  `engine/tests/test_standalone_parity.py` runs it under Node on the golden
  cases, edge cases and seeded random configs and compares every result
  field with the Python engine (1e-9 relative, 1e-6 absolute near zero;
  skipped without `node`; `BESSCALC_PARITY_RANDOM=25` for a wider sweep). Port any engine change to `engine.js` in the same commit.

> **Status: out of date.** `engine.js` mirrors the engine as of `main`. The
> engine has since gained dispatch lookahead rules (discharge reserve,
> grid-charge target), per-strategy cycle degradation, synthetic EV/heat-pump
> load profiles (new `consumption_profiles.parquet` columns), price
> escalation, DSO approximation, the sensitivity analysis and English texts.
> Porting all of that was not feasible in the integration branch, so
> `build.py` currently fails on the new consumption-profile data and
> `test_standalone_parity.py` is skipped with that reason. Port the engine
> (and re-enable the test) before publishing the standalone demo again.

## Layout

```
engine/      Python simulation engine (besscalc package + tests)
data/        reference-year Parquets (committed) + raw downloads (ignored) + leads.db (local, ignored)
ingestion/   one-off data-fetch/build/validation scripts (runtime never calls the network)
tools/       operator tools: check_config.py (provenance gate), go_live.py, new_tenant.py, validate_tenants.py
api/         FastAPI app + per-tenant YAML config (api/tenants/<id>.yaml)
widget/      React 18 + Vite embeddable widget + embed/demo.html
standalone/  serverless browser demo: JS engine port, fetch shim, build script
```

## Multi-tenant

One YAML per tenant in `api/tenants/` (branding + battery product catalog).
No auth/admin UI in the MVP. Onboard a tenant with
`python tools/new_tenant.py` (validates, never overwrites) and check all
tenant files with `python tools/validate_tenants.py` (CI-friendly exit code).
Operator guide: `docs/operations.md`; installer guide (Danish):
`docs/installatoer.md`.

## Languages (da default, en)

End-user text is Danish by default; English is available. The widget picks
`data-lang="da|en"` on the embed div, else the tenant's `default_language`,
else `da`; listing `languages: [da, en]` in the tenant YAML shows a DA/EN
toggle. Widget strings live in `widget/src/i18n.ts` (the `en` dict is typed
from `da`, so `npm run typecheck` fails on a missing key). Engine texts
(assumptions incl. degradation, consumption split, DSO approximation and
price projection lines; sizing hints; disclaimer; sensitivity assumptions and
labels) live in `engine/src/besscalc/texts.py`; pass `"language": "en"` on
`POST /api/v1/simulate`, `/simulate/batch` or `/sensitivity` (default `da`,
byte-identical to before; pinned by `engine/tests/legacy_danish_texts.json`).
The language is part of the result-cache key. Sensitivity cases/tornado bars
keep `label_da` (always Danish) and add `label` in the requested language.
Lead notification emails stay Danish (installer-facing).

## Lead capture (proof of concept)

A deliberate exception to the "no database" MVP stance (SPEC §13/§40), scoped
to prove out sales value for installers: when a customer opts in with
contact info on the widget's result screen, it's saved to a local SQLite DB
(`data/leads.db`, gitignored — never committed, contains PII) and the
tenant's installer is emailed a summary. Config, all optional/env-based:

- Per tenant, in `api/tenants/<id>.yaml`, add a `leads:` block with
  `notify_email` (where new-lead emails go) and `api_key_env` (name of an env
  var holding the key, min. 16 chars, required as the `X-Leads-Key` header on
  `GET /api/v1/tenants/<id>/leads`; or `api_key_sha256`). For the demo tenant:
  `export BESSCALC_LEADS_KEY_DEMO=<random string>`. Omit the block
  entirely to leave lead capture off for that tenant (`leads_enabled: false`
  in the public catalog response, which the widget uses to hide the form).
- `BESSCALC_LEADS_DB` — override the SQLite file path (default `data/leads.db`).
- `SMTP_HOST`/`SMTP_PORT`/`SMTP_USER`/`SMTP_PASSWORD`/`SMTP_FROM` — outbound
  mail server. If `SMTP_HOST` is unset, sending is skipped (logged) rather
  than failing the request, so local dev/demo works without a real mailbox.
  `SMTP_SSL=1` for implicit TLS (port 465).

## API hardening / deployment config

See [`api/SECURITY.md`](api/SECURITY.md) for the security review. Env vars
(all optional; defaults keep the local demo working):

| Variable | Default | Meaning |
|---|---|---|
| `BESSCALC_DEMO_MODE` | `1` | Demo routes (`/demo`, `/widget.js`) and allow-all CORS fallback |
| `BESSCALC_CORS_ORIGINS` | – | Comma-separated allowed origins; overrides tenant `allowed_origins` |
| `BESSCALC_MAX_BODY_BYTES` | `262144` | Request body limit (413 above) |
| `BESSCALC_RATE_SIMULATE` / `_WINDOW_S` | `120` / `60` | Simulations per IP per window (batch items count individually) |
| `BESSCALC_RATE_LEADS` / `_WINDOW_S` | `5` / `600` | Lead submissions per IP per window |
| `BESSCALC_TRUST_PROXY_HEADERS` | `0` | Use the last `X-Forwarded-For` hop as client IP (only behind a proxy you control) |
| `BESSCALC_SIM_CACHE_SIZE` | `512` | LRU size of the simulation result cache (0 = off) |
| `BESSCALC_BATCH_MAX_ITEMS` | `32` | Max requests in `POST /api/v1/simulate/batch` |
| `BESSCALC_TENANTS_DIR` | `api/tenants` | Tenant YAML directory (validated at startup) |

All errors share one JSON shape: `{"error": {"code", "message"}, "detail"}`.
`POST /api/v1/simulate/batch` (`{"tenant_id", "requests": [...]}` →
`{"results": [...]}`) runs a whole "anbefal størrelse" sweep in one call; the
widget does not use it yet.

### Installer leads inbox (`/admin`)

`GET /admin` serves a self-contained Danish page (`api/static/admin.html`, no
build step). The installer enters tenant id + leads key (kept in
`sessionStorage` only, i.e. forgotten when the tab closes) and gets a
sortable/filterable lead table, counts (this month, per status, average
expected savings), a detail panel with status workflow
(Ny/Kontaktet/Tilbud sendt/Vundet/Tabt) + internal note, and CSV export.
Backing endpoints, all behind the same `X-Leads-Key` check
(`require_leads_key` in `api/main.py`: env-var/SHA-256 key, constant-time
compare, per-IP lockout after repeated failures):

- `PATCH /api/v1/tenants/<id>/leads/<lead_id>` — body `{"status": ..., "note": ...}`
  (either or both; status ∈ `new|contacted|offer_sent|won|lost`, note ≤ 4000 chars).
- `GET /api/v1/tenants/<id>/leads.csv` — Danish-Excel CSV (UTF-8 BOM, `;`
  separator, decimal comma). Text cells starting with `= + - @` (or tab/CR)
  are prefixed with `'` to block formula injection — so e.g. a phone
  number entered as `+45…` exports as `'+45…`.

The `status`/`note`/`updated_at` columns are added to existing `leads.db`
files automatically on first connect (`ALTER TABLE … ADD COLUMN`); old rows
read as status `new`.

## Open items for the product owner (SPEC §14)

- Populate real tariff rates (`tariffs.yaml`) and elafgift values (`taxes.yaml`) — all marked `TODO verify` / `verified: false`; `tools/check_config.py` lists them.
- Verify the postcode → DSO mapping (`widget/scripts/build_postcodes.py`) and add tariffs for more DSOs.
- Verify feed-in fees and prosumer sell-side tax treatment.
- Replace synthetic reference data with a real reference year.
- Provide real tenant branding and priced battery products.
- Legal review of the disclaimer wording before external use.

## Optional: embed options (iframe, multiple widgets, WordPress)

Nothing changes for existing embeds; everything below is opt-in. Full
installer guide (Danish, incl. Wix/Squarespace/Webflow): `docs/embedding.md`.

- **Snippet generator:** `GET /embed-snippet` — pick tenant + method
  (script / iframe / WordPress) and copy the code.
- **iframe:** `GET /embed/{tenant}` serves a minimal page hosting the widget
  (`?bg=transparent`, `?lang=xx` passed through as `data-lang`). Include
  `GET /embed/iframe-resizer.js` on the host page and mark the iframe with
  `data-bess-calc-iframe` to auto-size it (postMessage handshake, strict
  origin/source checks both ways; widget side in `widget/src/embedBridge.ts`,
  active only on the `/embed` page via `data-bess-embed`). Optional per-tenant
  `embed.allowed_origins` in the tenant YAML adds a CSP `frame-ancestors`
  allowlist. Env: `BESSCALC_EMBED_WIDGET_URL`, `BESSCALC_EMBED_API_BASE`.
- **Multiple widgets / own container:** any element with `data-bess-calc`
  (plus the classic `#bess-calc`) is mounted; including `widget.js` twice
  does not double-mount. Known limitation: form element ids (`bc-postcode`
  etc.) repeat per instance, so label-click focus targets the first widget.
- **WordPress:** plugin in `integrations/wordpress/bess-calc/` (no build):
  `[bess_calc tenant="x" method="script|iframe" bg="transparent"]`, settings
  under *Settings → BESS Beregner*. `api/tests/test_embed.py` runs `php -l` +
  a stubbed shortcode smoke test when `php` is installed (skipped otherwise).
- **E2E:** `uvicorn api.main:app --port 8190` then
  `API=http://localhost:8190 HOST_PORT=8191 node widget/e2e/embed-options.e2e.cjs`.

## Optional: observability and funnel analytics

Insight for the operator and installers without collecting personal data.
Everything is off by default; with nothing set, responses are unchanged.
Code: `api/observability.py` (middleware, `/metrics`, endpoints),
`api/analytics.py` (SQLite counts), `widget/src/analytics.ts`, `tools/stats.py`.

**Operator (env vars on the API process):**

- `BESSCALC_ACCESS_LOG=1` — one JSON line per request on stderr
  (logger `bess-calc.access`): `request_id`, `method`, `route` (template,
  e.g. `/api/v1/tenants/{tenant_id}/leads` — never the raw path or query),
  `status`, `duration_ms`, `tenant` (known tenant id, else `unknown`/`-`).
  Never bodies or headers. Responses get an `X-Request-ID` header (a valid
  incoming one is reused, otherwise generated).
- `BESSCALC_LOG_IPS=1` — also log the client IP (off by default). Note that
  uvicorn's own access log prints IPs; run with `--no-access-log` if you
  rely on the JSON log instead.
- `BESSCALC_METRICS=1` — enables `GET /metrics` (Prometheus text format):
  `besscalc_http_requests_total{method,route,status,tenant}`,
  `besscalc_simulate_duration_seconds` (histogram per tenant) and
  `besscalc_analytics_events_total{tenant,event}`. Counters are in-memory
  per process. `BESSCALC_METRICS_TOKEN=<secret>` requires
  `Authorization: Bearer <secret>`.

**Per-tenant funnel analytics:** add `analytics: true` at the top level of
`api/tenants/<id>.yaml`. The catalog then includes `"analytics": true` and
the widget sends anonymous events (`widget_loaded`, `calculation_started`,
`result_shown`, `lead_form_opened`, `lead_submitted`) to
`POST /api/v1/tenants/<id>/events` as `{"event": "..."}` (text/plain, no
cookies, no ids). Without the flag the widget makes no extra requests and
the endpoint answers 404. Only daily counts per tenant and event are stored,
in `data/analytics.db` (override with `BESSCALC_ANALYTICS_DB`). IPs are used
only transiently (salted hash, in memory) for a simple rate limit of 60
events/min per client and 3000/min per tenant.

**Installer stats:** `GET /api/v1/tenants/<id>/stats` with the same
`X-Leads-Key` as the leads list returns counts and conversion rates for the
last 30 and 90 days. Operators can use the CLI on the server:

```bash
python tools/stats.py                       # all tenants, 30 + 90 days
python tools/stats.py --tenant demo --days 7 --json
```

## Optional: GDPR for lead capture

Off by default (existing tenants, API responses and widget unchanged). Per
tenant in `api/tenants/<id>.yaml`:

```yaml
privacy_policy_url: "https://installer.dk/privatlivspolitik"
gdpr:
  require_consent: true   # POST /leads without consent -> 422 (default false)
  retention_days: 365     # used by tools/purge_leads.py
```

- Either key makes the catalog expose a public `gdpr` object, and the widget's
  lead form then shows an unticked Danish consent checkbox naming the
  installer as data controller (linking the privacy policy); the form can't be
  sent without it. Consent timestamp + text version are stored with the lead.
- `PYTHONPATH=engine/src python tools/purge_leads.py [--dry-run] [--delete]`
  anonymises (or deletes) leads older than `retention_days`; idempotent, run it
  daily from cron.
- Data subject rights (`X-Leads-Key` required):
  `GET /api/v1/tenants/<id>/leads/<lead_id>/export` and
  `DELETE /api/v1/tenants/<id>/leads/<lead_id>[?mode=anonymise]`.
- New DB columns are added automatically to existing `leads.db` files.
- The demo tenant ships with the block commented out, since enforcing consent
  would reject the existing consent-less lead tests/clients.

Roles, stored data and a privacy-policy template (Danish, **needs lawyer
review**): `docs/gdpr.md`.

## Optional: Financing view

Shows homeowners what the system costs per month on a loan / installer
financing next to the expected monthly savings. Off unless a tenant opts in;
without it, catalog and simulate responses are byte-identical to before.

- **Tenant:** add a `financing:` block to `api/tenants/<id>.yaml` (see
  `demo.yaml`, which has it on, and `api/financing_config.py` for all keys):
  `offered: true`, `default_interest_rate_pct`, `terms_years`,
  `default_term_years`, `default_down_payment_pct`, `establishment_fee_dkk`,
  `partner_name`, `partner_text_da`. Only when `offered: true` is the block
  returned by `GET /catalog` as `financing`; the widget then shows a
  "Finansiering" toggle on the result step (udbetaling / løbetid / rente).
- **API/engine:** add `request.financing = {down_payment_dkk, term_years,
  annual_interest_rate (fraction), establishment_fee_dkk}` to
  `POST /api/v1/simulate`; the result gets a `financing` block
  (`besscalc/financing.py`): monthly annuity payment, ÅOP, total interest /
  credit cost / repayable, average and year-1 monthly savings (low/high, same
  realism blend as the headline), year-1 net monthly effect, break-even year
  and NPV with financing, plus a year-by-year cashflow. The financed price is
  battery + PV when the PV is priced (package savings), else battery only.
  Validation: rate ≤ 25 %, ÅOP ≤ 35 % (Danish rate cap), term 1–25 years,
  down payment < price. Requires pydantic ≥ 2.11 (`exclude_if`).
- Shown as an *illustrative example, not a credit offer*; have the wording
  and the partner text legally reviewed before real use.

## Optional: Netydelser via aggregator (grid services)

An opt-in, clearly labelled scenario for selling part of the battery as
ancillary services (FCR-D up/down, FCR-N, mFRR) through an aggregator. Off by
default: without the settings below, API output is byte-identical.

- **Widget:** add `grid_services_offered: true` to the tenant YAML
  (`api/tenants/<id>.yaml`; commented-out example in `demo.yaml`). The input
  step then shows a "Tilmeld netydelser (aggregator)" checkbox; when ticked,
  the result shows a separate "Netydelser via aggregator (scenarie)" section
  with the net extra per year as a range. Headline savings, payback and NPV
  are never changed by it.
- **API:** add an optional block to the simulation request, e.g.
  `"grid_services": {"enabled": true, "product": "fcr_d_up", "share": 0.5,
  "aggregator_share": 0.6}` (`aggregator_share` = the owner's payout share;
  optional `soc_band_low`/`soc_band_high`, `contracted_hours_per_day`).
  The result gets a `grid_services` block (revenue range, lost household
  savings, wear cost, net effect per strategy) plus Danish assumption lines.
- **Model** (`engine/src/besscalc/grid_services.py`): a second simulation
  with a reduced "household" battery (power x (1 - share), usable energy minus
  the reserved SoC band) gives the lost household savings; revenue = reserved
  MW x hours x availability x capacity price x owner share, low/high with a
  declining price path, minus a wear cost for activation cycling.
- **Assumptions:** `engine/src/besscalc/config/grid_services.yaml` holds
  synthetic `TODO verify` capacity prices; check them against Energinet's
  ancillary-service data (Energi Data Service `FcrNdDK2`, `mFRRCapacityMarket`)
  and real aggregator terms before showing the scenario to customers.

## Optional: size comparison

Shows the result's battery side by side with its nearest smaller and larger
catalog sizes (2–3 packages): capacity/power, price, savings per year,
payback, NPV, plus the marginal value of each upgrade step ("De ekstra 5 kWh
koster X kr. og sparer Y–Z kr. over levetiden"). Off by default.

- Enable per tenant with a top-level `size_comparison: true` in
  `api/tenants/<id>.yaml` (enabled in `demo.yaml`). When false/absent the
  field is omitted from the catalog response and the widget behaves exactly
  as before.
- When enabled it replaces the battery NPV comparison table on the result
  screen. In "Anbefal størrelse" mode the already-simulated catalog results
  are reused (no extra requests); when the user picked a specific battery, a
  "Sammenlign batteristørrelser" button simulates the neighbouring sizes
  (same household inputs, catalog prices) on demand.
- Logic lives in `widget/src/sizeComparison.ts` (tests:
  `cd widget && npm test`), UI in `widget/src/components/SizeComparison.tsx`
  and `SizeComparison.css` (stacked cards below 520 px).
- Lifetime savings in the marginal-value sentence are nominal (undiscounted);
  NPV is shown alongside for the discounted view.

## Optional: Capacity tariff (effektbetaling) scenario

A **hypothetical** what-if for capacity-based grid tariffs (DKK per kW of peak
demand) that Danish DSOs have discussed for households. No such household
tariff is in force today; every design and rate in
`engine/src/besscalc/config/capacity_tariffs.yaml` is illustrative and marked
`TODO verify` (sources to check are listed in the file). Off by default:
without the new fields all outputs are unchanged.

- **API/engine:** add `"capacity_tariff": {"design_id": "monthly_peak_17_21", "enabled": true}`
  to the simulation request (designs: `monthly_peak_17_21`,
  `winter_monthly_peak_1h_17_21`, `annual_peak_1h`). The result then gets a
  `capacity_tariff` block (year 1, per strategy: charge without battery / with
  battery / with peak shaving, peak-shaving savings, lost arbitrage, net extra
  savings, monthly thresholds and peaks; plus an `extra_savings_dkk_low/high`
  range for price-optimized dispatch) and Danish assumption lines. The
  peak-shaving overlay (`engine/src/besscalc/capacity_tariff.py`) runs on top
  of the normal dispatch plan: it keeps a reserve for the peak window, caps
  grid import at a per-month threshold chosen by a simple search, and enforces
  the same energy-balance invariant. It adds roughly 1 s per request.
- **Widget:** per tenant, in `api/tenants/<id>.yaml`:

  ```yaml
  capacity_tariff_scenarios: true
  capacity_tariff_design: monthly_peak_17_21   # optional; default from meta.default_design
  ```

  The input step then shows a "Vis scenarie med effektbetaling" checkbox, and
  the result shows one line with the extra savings range.

## Optional: meter data upload (Eloverblik)

Lets the homeowner upload their own hourly (or 15-min) consumption CSV from
eloverblik.dk instead of the synthetic standard profile. Off by default; enable
per tenant in `api/tenants/<id>.yaml`:

```yaml
meter_data_upload: true
```

- The catalog then returns `meter_data_upload: true` and `reference_year`
  (both fields are omitted when off), and the widget shows "Brug dit eget
  forbrug fra Eloverblik" in the input step with a short how-to.
- The CSV is parsed in the browser (`widget/src/meterData.ts`): semicolon or
  comma delimited, decimal comma, Danish/ISO timestamps, DST days, duplicates,
  hourly or 15-min. The latest 12 months are mapped onto the reference year
  by season with weekdays aligned. Gaps are filled by profile-shape
  interpolation (warning shown); more than 20 % missing is rejected. Only the
  aligned series is sent to `/simulate`, and it is removed before a lead is
  stored.
- Engine/API: optional `request.consumption.consumption_series` (8760 hourly
  or 35040 15-min kWh values; non-negative, at most 50 kW per slot, at most
  100,000 kWh/yr). It replaces the synthetic profile and sets `annual_kwh` to
  its sum. A Danish assumption line says own data was used. `/simulate`
  returns 422 if a tenant sends a series without opting in. When nothing is
  sent, outputs are identical.
- PV caveat: Eloverblik data is grid **import**. If PV was already installed
  during the measured period, the data is net of PV self-consumption, and the
  engine then adds PV production on top. Self-consumption, and so savings,
  may be underestimated. The result includes this caveat whenever PV is
  present, and the widget shows it next to the upload.
- Test fixtures are fabricated (`widget/scripts/make_meter_fixtures.py`).
  Run the tests with `cd widget && npm test`.

## Optional: Et døgn med batteriet (day view)

Shows homeowners what the battery actually does on 2–3 representative days
from simulation year 1 (sunny summer day, dark winter weekday, day with the
largest price spread): a collapsible "Se et døgn med batteriet" section with
day tabs, a strategy toggle, an SVG chart (load/PV, charge/discharge, SoC,
price on a right-hand axis), an auto-generated Danish caption and an hourly
data table. Off by default.

- Widget: add `day_view: true` at the top level of `api/tenants/<id>.yaml`.
  The catalog then returns `day_view: true` and the widget sends
  `include_day_samples: true` with each simulation.
- API/engine only: set `"include_day_samples": true` in the simulation
  request; the result gains `day_samples` (96 quarter-hour values per series,
  3 decimals, about 20–25 kB). Selection logic: `engine/src/besscalc/day_samples.py`.

Without the flag the request echo and result are byte-identical to before
(no `day_samples`/`include_day_samples` keys) and goldens are unchanged.
Price-optimized days show perfect-foresight dispatch (before the realism
factor); SoC is % of the usable window.

## Optional: Alternativer til et batteri (flex alternatives)

A fairness check: compares the battery with cheaper flexibility the household
may already have — price-smart EV charging (charging moved to the cheapest
slots of a 17–07 plug-in window, same energy per noon-to-noon period) and
price-smart heat pump control (25% of heat-pump load shifted up to 3 h within
the day) — and re-runs the battery simulation on the shifted load to show the
battery's remaining value. Profiles without an EV/heat pump report "not
applicable". Off by default; with it off, all outputs are byte-identical.

- **API:** set `"include_flex_alternatives": true` inside `request` on
  `POST /api/v1/simulate`. The result then carries a `flex_alternatives`
  object (savings interval, cost and payback per alternative, the battery's
  value alone and on top of the flexibility, Danish `summary_da` and
  `assumptions`). Roughly doubles the request time (one extra lifetime run).
- **Widget:** add `flex_alternatives: true` to the tenant YAML
  (`api/tenants/<id>.yaml`). The catalog then exposes the flag, the widget
  requests the analysis and shows a collapsible "Billigere alternativer"
  section on the result screen.
- **Tuning:** `engine/src/besscalc/config/flex_alternatives.yaml` (plug-in
  window, charger power, flexible share/shift hours, availability factors,
  smart-charger/controller costs). The EV / heat-pump parts come from the
  same component split as the simulated load (`components/consumption.py`);
  own meter data cannot be split, so the analysis then reports "not
  applicable". Texts follow `language` (`label`/`note`/`summary`, with the
  Danish `*_da` fields kept).

## Optional: advanced installer mode

Off unless configured. A tenant opts in with an `advanced_mode` block in
`api/tenants/<id>.yaml` (`enabled: true` plus `key_sha256` or `key_env`), and
the server needs `BESSCALC_INSTALLER_SECRET` (HMAC secret for short-lived
installer tokens; unset = installer mode disabled). The widget then shows a
discreet "Installatør" link (or use `?installer=1` / `data-mode="installer"`)
that unlocks an "Avanceret" tab with many more battery/PV/EV/heat-pump/grid/
economics parameters and a quote builder. `/api/v1/simulate` accepts the
optional `request.advanced` block only with a valid `X-Installer-Token`
(403 otherwise; the same holds for `/sensitivity`, `/simulate/batch` and
lead submission); without the block, outputs are byte-identical. The committed
demo tenant has the mode off; for a local try, add the block with
`key_env: "BESSCALC_DEMO_INSTALLER_KEY"` to a tenant file, then:

```bash
export BESSCALC_INSTALLER_SECRET=local-demo-secret BESSCALC_DEMO_INSTALLER_KEY=demo-installer-1234
uvicorn api.main:app --port 8000   # http://localhost:8000/demo?installer=1
```

Installer guide (Danish): `docs/advanced-mode.md`. Engine: `besscalc/advanced.py`
resolves the overrides into an effective request (optional physics fields on
the core models, part of the cache keys) that runs through the normal
`run_simulation` path; API: `api/installer.py`; widget: `src/advanced/`.
Widget unit tests: `cd widget && npm test`.

## Optional: optimised dispatch (strategy C)

An opt-in third control strategy, **"Optimeret styring (avanceret)"**: the
battery is re-planned every day at 13:00 (when next-day spot prices are
published) with exact dynamic programming over the state of charge, using
forecast PV/load, and settled on the actual flows with the same accounting
as A/B. A perfect-foresight reference is reported next to it. Design,
research notes and benchmark: `docs/dispatch-optimization.md`. Off by default:
nothing changes for tenants/requests that don't ask for it.

- Enable per tenant: add `optimal_dispatch: true` to `api/tenants/<id>.yaml`.
  The catalog then carries `"optimal_dispatch": true` and the widget shows C as
  a third column with an explanation (da/en) under the A/B comparison; only the
  shown result requests C, never the sizing sweep.
- API: `POST /api/v1/simulate` with `"strategies": ["optimal"]` (403 if the
  tenant has not enabled it). The response adds `strategies.optimal` and an
  `optimal_dispatch` diagnostics object (perfect-foresight savings, capture
  share, cycles) plus five assumption lines (da/en via `texts.py`). The
  standard part of the response is identical to the plain response.
- Engine: `besscalc.optimal_economics.run_simulation_optimal(request, language)`;
  C uses the same Battery physics, booking and calendar + cycle aging as A/B.
  Tuning (realism factor 0.95, wear cost, forecast error, SoC grid) lives in
  `engine/src/besscalc/config/optimal_dispatch.yaml`.
- Benchmark: `PYTHONPATH=engine/src python engine/tests/bench_optimal.py`.
- Cost: adds ~2 s per request on a loaded 4-core machine (4 exact years +
  perfect-foresight reference; other years interpolated). No new dependencies.

## Optional: installer tenant settings page

A self-service settings page in the installer admin, at `/admin/settings`
(linked as "Indstillinger" from the leads inbox, same tenant id + leads key
login). The installer can edit their own tenant: company name, primary colour
and logo URL (with a live branding preview), the battery product list and
prices (technical fields of existing products are kept, new ones get the
standard defaults), and each optional widget feature (size comparison, day
view, flex alternatives, financing, Eloverblik upload, grid services,
capacity tariff, optimised dispatch, analytics) with a short Danish
explanation. The page also shows the real calculator (`/embed/<id>`) as it
looks with the saved configuration.

- **Off for writing by default:** without `BESSCALC_TENANT_EDIT=1` the page is
  read-only and `PUT` answers 403. `PUT ...?dry_run=true` (validate only) works
  in both modes.
- **API:** `GET /api/v1/tenants/<id>/settings` and
  `PUT /api/v1/tenants/<id>/settings` (header `X-Leads-Key`, same guard and
  lockout as the leads endpoints). The PUT must send the `version` it loaded
  (409 if the file changed meanwhile).
- **Save:** merges only the editable keys into the YAML (leads keys, GDPR,
  embed origins etc. are untouched), validates with `TenantConfig` and, in a
  repo checkout, with `tools/tenant_schema.py` (errors block with 422,
  warnings are shown), copies the previous file to
  `api/tenants/.backups/<id>-<UTC>.yaml` (last 20 kept), writes atomically
  (temp file + fsync + rename) and drops the tenant caches. With editing on,
  every worker process re-checks tenant file mtimes per request, so saves are
  seen by all workers.
- **Caveats:** YAML comments in an edited file are lost (the backup keeps
  them). In Docker, mount `api/tenants` as a volume or edits vanish on
  redeploy; the image has no `tools/`, so only `TenantConfig` validation runs.
  The calculator preview needs `/widget.js` (demo mode) or
  `BESSCALC_EMBED_WIDGET_URL`.

```bash
export BESSCALC_LEADS_KEY_DEMO=demo-leads-key-123456 BESSCALC_TENANT_EDIT=1
uvicorn api.main:app --port 8000   # http://localhost:8000/admin/settings
```

Code: `api/tenant_settings.py`, `api/static/tenant-settings.html`;
tests: `api/tests/test_tenant_settings.py`.
