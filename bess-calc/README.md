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

## Optional: Tax deduction

Off by default. Lets a tenant show Danish tax effects on the investment:
**håndværkerfradrag** (labour share of the installation, per-adult annual cap,
tax value of the deduction) and generic **subsidy/discount lines**. When
enabled and the user ticks "Medregn håndværkerfradrag", payback and NPV (battery
strategies, PV-only and the PV+battery package) are computed on the *net*
investment; the gross figures are returned in `result.tax_deduction.gross_*`.

Enable per tenant in `api/tenants/<id>.yaml`:

```yaml
tax_deduction: true            # default false
tax_deduction_settings:        # optional
  labour_share_battery: 0.15   # labour share of the battery price (default from engine config)
  labour_share_pv: 0.25
  subsidies:                   # applied to the battery price
    - label_da: "Kampagnerabat"
      amount_dkk: 2000
    - label_da: "Tilskud"
      pct_of_battery_price: 5
```

The catalog then exposes `tax_deduction`, the widget shows a "Fradrag og tilskud"
block (checkbox + number of adults + disclaimer), and `/simulate` honours a
`request.tax_deduction = {"haandvaerkerfradrag": true, "adults": 2}` block.
Labour shares and subsidies always come from the tenant, never the client. With
the flag off the block is dropped and output is byte-identical.

Dated parameters (cap per person, tax value rate, source, `verified: false`)
live in `engine/src/besscalc/config/tax_deduction.yaml`. **All values are
unverified.** Whether a battery qualifies is uncertain: public sources suggest
only together with a solar installation, so by default (`battery_requires_pv:
true`) the battery's labour only counts when the request includes PV. Verify
caps, tax value, battery eligibility and the labour-share assumptions before
external use.
