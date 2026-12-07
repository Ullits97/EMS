# BESS Calculator (white-label)

Simulation-based home battery (BESS) economics calculator for the Danish
market: a deterministic Python engine, a FastAPI backend, and an embeddable
React widget. See `SPEC.md` for the full spec; code and comments are English,
end-user UI text is Danish.

> **Data status:** the committed reference datasets under `data/reference/`
> are **synthetic placeholders** (flagged in `meta.json` and warned about in
> every result). Run the ingestion scripts below on a machine with network
> access, and populate the `TODO verify` tariff/tax rates in
> `engine/src/besscalc/config/`, before showing results to anyone.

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

## Real data (one command each)

```bash
python ingestion/fetch_spot.py --year 2025   # Energi Data Service -> spot_dk1/dk2.parquet
python ingestion/fetch_pv.py                 # PVGIS -> pv_profiles.parquet
python ingestion/build_consumption.py        # synthetic standard profiles (offline)
```

After replacing reference data, re-baseline the golden regression tests:
`python engine/tests/update_goldens.py` and review the diff.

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
ingestion/   one-off data-fetch/build scripts (runtime never calls the network)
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

- Populate real tariff rates (`tariffs.yaml`) and elafgift values (`taxes.yaml`) — all marked `TODO verify`.
- Verify feed-in fees and prosumer sell-side tax treatment.
- Replace synthetic reference data with a real reference year.
- Provide real tenant branding and priced battery products.
- Legal review of the disclaimer wording before external use.

## Optional: CO2 impact

Off by default. When enabled for a tenant, `POST /api/v1/simulate` adds a
top-level `co2` block and the widget shows a small Danish section
"Klimaeffekt af batteriet (CO2, skøn)". With the flag off, responses are
byte-identical to before.

Enable per tenant in `api/tenants/<id>.yaml`:

```yaml
co2: true
# or override the embodied-CO2 assumption (kg CO2e per kWh capacity):
co2:
  enabled: true
  embodied_kg_per_kwh: 85
```

What it computes (`engine/src/besscalc/co2.py`), per dispatch strategy, year 1:

- **Operational kg CO2/year** = change in net grid exchange (import minus
  export) caused by the battery × hourly average CO2 intensity. It can be
  **positive** (more CO2): losses always add, and price-optimized dispatch
  follows price, not CO2. The import-only alternative and the average
  intensity at charge/discharge are included for transparency.
- **Embodied CO2** = capacity × `embodied_kg_per_kwh` (default 100 kg/kWh in
  `engine/src/besscalc/config/co2.yaml`, literature-based assumption, TODO
  verify / prefer the product's EPD), spread over the battery lifetime.
- Limitations: average (not marginal) intensity; reference-year CO2 profile
  for all years.

Data: `data/reference/co2_dk1.parquet` / `co2_dk2.parquet` (+ `co2_meta.json`).
The committed files are **SYNTHETIC** placeholders (the widget and API flag
them). Replace with real Energi Data Service data for the same year as the
spot prices:

```bash
python ingestion/fetch_co2.py --year 2025                       # CO2Emis (5-min -> 15-min)
python ingestion/fetch_co2.py --year 2025 --dataset DeclarationEmissionHour
python ingestion/build_synthetic_co2.py                         # offline fallback
```
