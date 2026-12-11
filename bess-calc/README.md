# BESS Calculator (white-label)

Simulation-based home battery (BESS) economics calculator for the Danish
market: a deterministic Python engine, a FastAPI backend, and an embeddable
React widget. See `SPEC.md` for the full spec; code and comments are English,
end-user UI text is Danish.

> **Data status:** the committed reference datasets under `data/reference/`
> are **real 2025 data** (`meta.json`: `"synthetic": false`, with source and
> retrieval date per dataset): day-ahead spot prices for DK1/DK2 from Energi
> Data Service (hourly until September, native 15-min from October 2025),
> PVGIS PV profiles, and DataHub household consumption profiles
> (`ingestion/fetch_consumption.py`). The **EV-charging block** added to the
> `base_ev` / `base_ev_hp` profiles is **still synthetic** (no public data
> isolates EV owners). Tariffs and taxes in `engine/src/besscalc/config/` are
> verified against DataHub and law text with per-value provenance; see
> `docs/rate-verification.md`. The synthetic generators remain as an offline
> fallback; a result computed on synthetic data carries a warning.

## Quickstart

```bash
# 1. Engine (Python 3.11+) — or `make install` for the pinned CI toolchain
pip install -e engine[dev]

# 2. Reference data: real 2025 data is committed. To rebuild it see "Real
#    data" below; offline synthetic fallback (overwrites the real data):
#    python ingestion/build_synthetic_reference.py
#    python ingestion/build_consumption.py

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

## Real data (one command each)

```bash
python ingestion/fetch_spot.py --year 2025   # Energi Data Service -> spot_dk1/dk2.parquet
python ingestion/fetch_pv.py                 # PVGIS -> pv_profiles.parquet
python ingestion/fetch_consumption.py        # DataHub (Energi Data Service) -> consumption_profiles.parquet
```

`fetch_consumption.py` builds the household profiles from DataHub's hourly
consumption of detached and terraced houses; the EV-charging block is the
seeded synthetic one from `build_consumption.py` (still the offline fallback).

After replacing reference data, re-baseline the golden regression tests:
`python engine/tests/update_goldens.py` and review the diff.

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

## Layout

```
engine/      Python simulation engine (besscalc package + tests)
data/        reference-year Parquets (committed) + raw downloads (ignored) + leads.db (local, ignored)
ingestion/   one-off data-fetch/build scripts (runtime never calls the network)
api/         FastAPI app + per-tenant YAML config (api/tenants/<id>.yaml)
widget/      React 18 + Vite embeddable widget + embed/demo.html
standalone/  serverless browser demo: JS engine port, fetch shim, build script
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

- Tariff and tax rates are verified (`docs/rate-verification.md`); keep them
  current when DSOs or Energinet publish new price lists (one DSO tariff is
  applied to every lifetime year; Energinet is year-indexed, held flat after
  2027).
- Reference data is real 2025 data, except the synthetic EV-charging block in
  the EV consumption profiles.
- Supplier buy-back fees for exported PV are contract specific and not included.
- Provide real tenant branding and priced battery products.
- Legal review of the disclaimer wording before external use.

## Simulation result cache

The engine is deterministic, so the API can keep recent `POST /api/v1/simulate`
results in memory and answer repeated identical calculations in a few ms
instead of ~1 s. On by default; configure with env vars:

- `BESSCALC_SIM_CACHE_SIZE` — max cached results per process (default `512`; `0` = off).
- `BESSCALC_SIM_CACHE_TTL_S` — entry lifetime in seconds (default `3600`; `0` = no expiry).

The key is the normalized request (defaults filled in, key order ignored) +
tenant id + engine version + a stat fingerprint of the bundled config and
reference data, so a config edit or data re-ingest invalidates entries without
a restart. Responses (body and headers) are identical on hit and miss; errors
are never cached. Each worker process has its own cache (see `api/simcache.py`).

## Optional: advanced installer mode

Off unless configured. A tenant opts in with an `advanced_mode` block in
`api/tenants/<id>.yaml` (`enabled: true` plus `key_sha256` or `key_env`), and
the server needs `BESSCALC_INSTALLER_SECRET` (HMAC secret for short-lived
installer tokens; unset = installer mode disabled). The widget then shows a
discreet "Installatør" link (or use `?installer=1` / `data-mode="installer"`)
that unlocks an "Avanceret" tab with many more battery/PV/EV/heat-pump/grid/
economics parameters and a quote builder. `/api/v1/simulate` accepts the
optional `request.advanced` block only with a valid `X-Installer-Token`
(403 otherwise); without the block, outputs are byte-identical. Local demo:

```bash
export BESSCALC_INSTALLER_SECRET=local-demo-secret BESSCALC_DEMO_INSTALLER_KEY=demo-installer-1234
uvicorn api.main:app --port 8000   # http://localhost:8000/demo?installer=1
```

The demo tenant has it enabled (`key_env: BESSCALC_DEMO_INSTALLER_KEY`; no key
is committed, so set both env vars above).

Installer guide (Danish): `docs/advanced-mode.md`. Engine: `besscalc/advanced.py`
resolves the overrides into a regular request plus internal
`besscalc/engine_options.py` knobs and runs the regular engine
(`run_simulation` -> `simulate_lifetime`), so advanced results use the same
prices, per-year tariffs/taxes, PV data and dispatch as normal calculations;
API: `api/installer.py`; widget: `src/advanced/`.
Widget unit tests: `cd widget && npm test`.

## End-to-end browser tests

Playwright suite in `e2e/` that drives the committed widget bundle
(`widget/dist/widget.js`) against a real API: input → result → lead
submission (read back through the leads API), validation and error paths,
"Ret indtastning", plus axe-core WCAG 2.1 A/AA scans and no-horizontal-scroll
checks. Every test runs at desktop (1280 px) and mobile (Pixel 5, 393 px)
width with the Danish UI.

```bash
cd e2e
npm ci
npx playwright install chromium   # once
npx playwright test --trace off   # API on E2E_PORT, default 8880
```

The suite starts its own API via `e2e/serve.py`: the test tenant
(`e2e/tenants/e2e-plain.yaml`) is copied into a throwaway temp directory and
leads go to a throwaway SQLite DB, so `api/tenants/` and `data/leads.db` are
never touched and no mail is sent. Tests assert structure and that the UI and
the API agree, never exact amounts, so new reference data or tariffs don't
break them. Rebuild the widget (`cd widget && npm run build`) first if you
changed its source. A second tenant (`e2e/tenants/e2e-installer.yaml`, the
plain one plus advanced mode with a throwaway key set by `serve.py`) covers
the installer journey: key login → "Avanceret" tab → calculation. CI: the
`e2e` job in `.github/workflows/bess-calc.yml`.

## Optional: existing solar panels

`PVSpec` accepts an optional `ownership` field: `"existing"` or `"considering"`.

- `"existing"` — the customer already owns the panels. The PV price is ignored
  (sunk cost): the battery investment is the battery price only, PV production
  is in both the with- and without-battery baseline, and `pv_economics` /
  `package_economics` are `null`. An extra assumption line explains this.
- `"considering"` or omitted — unchanged behaviour (PV price counts in the
  PV-alone and PV+battery package cases). Omitted `ownership` is not echoed
  back, so old requests give byte-identical responses.

```json
"pv": {"kwp": 6, "orientation": "S", "ownership": "existing"}
```

The widget asks "Har du solceller?" (Nej / Ja, jeg har solceller / Jeg overvejer
solceller); owners enter their own kWp and orientation, with no price field.

## Optional: faster sizing (reuse of identical work)

The widget's "Anbefal størrelse" flow sends one simulate request per battery
(× PV) candidate. Work that is identical across those requests or across the
lifetime years is now done once and reused. Outputs are **bit-identical**
(goldens, `parity_reference.json`, the standalone parity test and
`engine/tests/test_reuse.py`, which compares reused and plain results byte for
byte).

On by default, no configuration needed (`engine/src/besscalc/reuse.py`):

- the dispatch inputs clipped to the battery's power caps are built once per
  strategy instead of once per lifetime year;
- years in which the battery never acts (e.g. self-consumption without solar)
  are accounted once per price shift instead of every year;
- a bounded, thread-safe cache of lifetime simulations keyed on everything
  except the purely economic inputs (battery/PV price, battery name, PV
  ownership, realism factor, discount rate): editing a price and recalculating
  reuses the simulation. `BESSCALC_LIFETIME_CACHE_SIZE` (default 128 entries,
  about 6 kB each; `0` disables). Concurrent identical misses compute once.

The browser demo engine (`standalone/engine.js`) reuses the shifted prices,
no-battery baselines, B′ plans per price level and identical (strategy, state
of health, price level) years the same way.

Opt-in, off by default (`api/simlimit.py`): `BESSCALC_SIM_CONCURRENCY=1`
queues simulate computations per API process instead of letting the widget's
parallel requests contend for Python's GIL (result-cache hits never wait).
The trade-off is that a lone request arriving behind a large burst waits for
it, so it is a deployment choice.

Measured on the demo catalog, 4 cores (median wall time the user waits for,
widget requests fired in parallel; before / after defaults / with the limit):

| Widget flow                                          | before | after   | + limit 1 |
|------------------------------------------------------|--------|---------|-----------|
| Anbefal størrelse, no solar (3 requests)             | 0.72 s | 0.61 s  | 0.58 s    |
| Anbefal størrelse, "Jeg overvejer solceller" (9)     | 3.51 s | 3.13 s  | 2.65 s    |
| One chosen battery (1 request)                       | 0.26 s | 0.21 s  | 0.21 s    |
| Same battery again with an edited price (1 request)  | 0.24 s | 0.003 s | 0.003 s   |

## Optional: Avanceret prefill from Overblik

With installer mode on (`advanced_mode` in the tenant file), the "Avanceret" tab starts from what
is entered in "Overblik": postcode (price area + DSO), household type / annual kWh, solar (Nej / Ja, jeg
har solceller / Jeg overvejer solceller, kWp, orientation) and the chosen battery. Fields Overblik has
no value for keep the catalog values. A note "Udfyldt fra Overblik" with an "Opdatér fra Overblik"
button re-syncs; an edited form is never overwritten without confirmation. Avanceret also has a
postcode field (same validation and mapping as Overblik) and a "Har kunden solceller?" selector.

No API change: the request carries `site` and `pv.ownership` in the base request, so Beregn with no
overrides equals the Overblik result for the same inputs. Nothing to enable beyond installer mode;
tenants without it are unaffected.

## Optional: better dispatch (B′, cycle aging, Optimal styring (beta))

On by default since engine 0.2.0 (it changes the numbers; goldens and parity references were
regenerated on purpose, see the commit message for the old/new table):

- **B′ is the `price_optimized` strategy** (`dispatch/price_optimized.py`). It plans each day with
  the next day's first 12 hours as lookahead, keeps a discharge reserve for dearer residual load later
  on, and grid-charges only up to a target and only where a later load pays more than the price
  divided by the roundtrip efficiency. It replaces the original quantile rules and earns more on every
  golden case. Tuning lives in `config/defaults.yaml` (`strategy_b`).
- **Cycle aging** (`degradation.py`): SoH falls by the calendar rate plus `EFC · 20 % / cycle_life`
  each year, and each strategy ages along its own path. Every strategy in the result carries a
  `degradation` block (SoH per year, cycles, end-of-life year), and the assumptions list cycles and
  remaining capacity per strategy. Interval ends are sorted.
- **Optimal styring (beta)** (`strategies.optimal`; `dispatch/optimal.py`,
  `optimal_lifetime.py`, `config/optimal_dispatch.yaml`) is an exact DP over the SoC, re-solved daily
  at 13:00 on forecast PV/load (seeded forecast error) and executed against the actual series. It is
  computed when `scenario.optimal_dispatch` is unset and the household has PV, or when it is `true`;
  `false` switches it off. The result then has `optimal_dispatch` (why it was computed, realism factor,
  exact years). The installer tab's "Styring i overblikket" can pick it, which forces it.
- **Widget:** the result page compares Selvforbrug / Prisoptimeret / Optimal (beta) as cards with
  short explanations (stacked on phones). The chart has one bar per strategy. The headline stays on
  prisoptimeret styring. The size sweep ("Anbefal størrelse") sends `optimal_dispatch: false` for
  each candidate and asks once more for the winner with the default.
- **Caches:** the lifetime cache ignores the flag, since A/B′ do not depend on it. C has its own
  cache entry (`optimal:` prefix), and the API result cache keys on the full request.
- **Runtime** (one core, cold caches): A + B′ is about 1.2–1.5 s per request (was 0.3–0.8 s), and C
  adds about 1.1 s. In the browser demo (`standalone/engine.js`) A + B′ takes about 0.2 s and C about
  0.35 s more in Node. C is computed in the same pass.
- **Parity:** `standalone/engine.js` ports B′, aging and C bit for bit, with no extra tolerance for
  C. It sums the load scaling pairwise like numpy, writes the quantile out explicitly and reads the
  seeded PV forecast error from a data column that `build.py` exports (`pv_forecast_factor`).

## Optional: Systemydelser via aggregator

Off by default. A household cannot bid frequency reserves to Energinet itself: the minimum bid is
0.1–1 MW and units must be prequalified and bid by an aggregator. So the calculator models only what a
private battery owner can actually join through an aggregator (CheckWatt, 1KOMMA5°, nm1, …):
**FCR in DK1** and **FCR-D op / FCR-D ned in DK2**. FCR-N, aFRR and mFRR are listed but disabled, each
with a reason. Background, prices and sources (in Danish): [`docs/systemydelser.md`](docs/systemydelser.md).

- **How to switch it on:**
  - Overblik: tick "Systemydelser via aggregator" in the Batteri section. This uses the area's
    default market (FCR in DK1, FCR-D op in DK2) and default terms.
  - Avanceret: the "Systemydelser via aggregator" section picks the market, reserved kW, aggregator share and fixed fee,
    hours (whole day, night 22–6, day 6–22) and days.
  - API: add `"ancillary": {"market": "fcr_dk1"}` to `/simulate`. The optional fields are
    `reserved_kw`, `aggregator_share` (0.25), `fixed_fee_dkk_yr` (0), `start_hour`, `end_hour` and
    `days` (`all`, `weekdays` or `weekends`). Markets that households cannot use, or that do not
    exist in the area, give a 422 error.
- **Reserved capacity:** by default this is half the battery power, capped by Energinet's LER rules.
  - FCR: 1.25 × C power and 30 min of energy each way.
  - FCR-D: C plus 0.2 × C the other way and 20 min of energy.
  - In the reserved quarter-hours, all three strategies (A, B′ and C) must keep that power and SoC
    band free. This costs household savings ("tabt besparelse").
- **Revenue:**
  - The hourly capacity prices for 2025 are scaled to the 2026 level.
  - From there they fall 20 %/yr towards 50 %. This is an assumption, not a forecast; the values
    are in `config/ancillary.yaml`.
  - The aggregator's share is taken off.
  - Activated energy (Energinet's load factor) is valued at the household's own prices and counts as
    extra cycles.
- **Result:** the headline numbers stay the battery alone. The `ancillary` block, and the card
  "Systemydelser via aggregator", show:
  - revenue, lost savings, activation cost and the net gain;
  - totals, payback, NPV and remaining capacity with the reservation, for each strategy.
- **Data:** `data/reference/ancillary_prices.parquet` and `ancillary_meta.json` come from Energi
  Data Service. Refresh them with `python ingestion/fetch_ancillary.py`. The
  standalone demo carries the same prices and mirrors the calculation, and the parity tests cover it.
- **Runtime:** a request with ancillary simulates twice, without and with the reservation.
