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
