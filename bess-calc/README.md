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
