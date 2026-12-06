# Operations guide (operator)

For whoever runs the BESS calculator API and onboards installers
("tenants"). Installer-facing documentation (Danish) is in
[`installatoer.md`](installatoer.md). All commands run from `bess-calc/`.

## 1. Environment variables

| Variable | Default | Purpose |
|---|---|---|
| `BESSCALC_DATA_DIR` | `data/reference` | Directory with the reference Parquets + `meta.json`. |
| `BESSCALC_LEADS_DB` | `data/leads.db` | SQLite file for captured leads (PII). Put it on persistent, backed-up storage in production. |
| `SMTP_HOST` | unset | Outbound mail server. **Unset = lead emails are skipped** (a warning is logged; the lead is still stored). |
| `SMTP_PORT` | `587` | STARTTLS is always used. |
| `SMTP_USER` / `SMTP_PASSWORD` | unset | Login, only if both are set. |
| `SMTP_FROM` | `SMTP_USER` or `noreply@bess-calc.local` | Sender address. Use a domain with SPF/DKIM set up, or mails land in spam. |

Not configurable via env (code constants, `api/main.py`):

- `DEMO_MODE = True` — allow-all CORS plus the `/demo` and `/widget.js`
  routes. The widget is served from `/widget.js` *only* in demo mode; if you
  turn it off, serve `widget/dist/widget.js` from your web server/CDN and
  restrict CORS to the installers' origins.

## 2. Deploying the API

Requirements: Python 3.11+, the engine's dependencies (`pandas`, `numpy`,
`pydantic` v2, `pyyaml`, `pyarrow`) plus `fastapi` and `uvicorn`.

```bash
python -m venv .venv && . .venv/bin/activate
pip install ./engine fastapi uvicorn
export BESSCALC_LEADS_DB=/var/lib/bess-calc/leads.db
export SMTP_HOST=smtp.example.com SMTP_USER=... SMTP_PASSWORD=... SMTP_FROM=beregner@example.com
uvicorn api.main:app --host 0.0.0.0 --port 8000 --workers 2
```

- Put it behind a TLS-terminating reverse proxy (nginx, Caddy, a PaaS
  router). Installer sites are https, so the API **must** be https or
  browsers block it as mixed content.
- Health check: `GET /health` → `{"status": "ok", "engine_version": ...}`.
- A simulation takes up to ~2 s of CPU; "anbefal størrelse" runs one per
  catalog product (× PV packages) in parallel, so size workers accordingly.
- The runtime never calls the network except SMTP.
- Every worker reads tenant YAMLs lazily and caches them (`lru_cache`):
  **new** tenants are picked up without a restart, but **edits** to an
  existing tenant need a restart/reload of all workers.
- The widget bundle `widget/dist/widget.js` is committed; rebuild with
  `cd widget && npm install && npm run build` only when the widget changes.

## 3. Adding a tenant (installer)

1. Collect from the installer: company name, logo URL (https; SVG/PNG,
   transparent background), brand colour (hex), contact phone/email, the
   email address for leads, and their battery products with **installed
   price incl. VAT**. Optional: PV packages (`name,kwp,price_dkk_installed`).
2. Put the batteries in a CSV (Excel export with `;` and decimal comma
   is fine):

   ```csv
   name,capacity_kwh,power_kw,price_dkk_installed,cycle_life
   Kompakt 5 kWh,5,3,32000,6000
   Standard 10 kWh,10,5,52000,6000
   ```

   Optional columns: `roundtrip_efficiency`, `depth_of_discharge`,
   `calendar_degradation_pct_yr`, `cycle_life`, `lifetime_years` (defaults
   0.92 / 0.90 / 1.5 / 6000 / 15).
3. Generate the tenant file:

   ```bash
   python tools/new_tenant.py --id solfix --name "Solfix ApS" \
     --primary-color "#0b5394" --logo-url https://solfix.dk/logo.svg \
     --contact-email kontakt@solfix.dk --contact-phone "+45 12 34 56 78" \
     --batteries solfix-batteries.csv --notify-email leads@solfix.dk
   ```

   Or `python tools/new_tenant.py --interactive` to be prompted. Use
   `--dry-run` to see the YAML without writing it.

   The tool:
   - requires a lower-case slug id (`a-z`, `0-9`, `-`, ≤ 64 chars) — it
     becomes the filename, the URL segment and `data-tenant`;
   - validates against the API's own pydantic models plus plausibility
     ranges (capacity 1–100 kWh, power 0.5–50 kW, price 5k–1M DKK, cycle
     life 500–20 000, efficiency ≥ 0.70, …; hard limits are errors, unusual
     values warnings);
   - warns if white text on the primary colour is below WCAG AA (4.5:1) —
     the widget's buttons and badges use white text;
   - never overwrites an existing tenant (exit code 3);
   - generates a random leads key when `--notify-email` is given, prints it
     once and writes only its SHA-256 (`leads.api_key_sha256`) to the YAML.
     Send the key to the installer over a secure channel. Alternatively
     `--leads-api-key-env BESSCALC_LEADS_KEY_SOLFIX` writes `api_key_env`
     and the API reads the key from that env var (min. 16 chars; lead
     listing is disabled while it is unset).
4. Validate and review: `python tools/validate_tenants.py` and read the
   YAML diff.
5. Commit `api/tenants/<id>.yaml` and deploy. Send the installer
   `docs/installatoer.md` plus their snippet:

   ```html
   <div id="bess-calc" data-tenant="solfix" data-api="https://API-HOST"></div>
   <script src="https://API-HOST/widget.js"></script>
   ```

6. Smoke test: `curl https://API-HOST/api/v1/tenants/solfix/catalog`.

Note: tenant files never contain the leads key itself, only a digest or
an env var name (a legacy plain `api_key` still works but is flagged by
the validator and logged at startup). Rotate a key by replacing
`api_key_sha256` (`python -c "import hashlib,sys;print(hashlib.sha256(sys.argv[1].encode()).hexdigest())" NEWKEY`)
or the env var value, then restart the API. Repeated wrong keys from one
IP are locked out for a while (HTTP 429).

### Validating in CI

```bash
python tools/validate_tenants.py            # exit 1 on any error
python tools/validate_tenants.py --strict   # also fail on warnings
```

It also validates the file against the API's own `TenantConfig` model
(unknown keys are errors — the API refuses them), checks that no two
tenants share a leads key (same digest or same env var), and that no
tenant file uses the `.yml` extension (the API only loads `.yaml`). The
committed demo tenant has one expected warning (placeholder logo).

### Editing / removing a tenant

Edit the YAML by hand, run `validate_tenants.py`, restart the API.
Removing the file makes the catalog return 404 and the widget shows a
connection error on the installer's site — tell the installer to remove
the snippet first. Their leads stay in the DB (see §5).

## 4. Updating reference data and goldens

The committed reference data is **synthetic** (`data/reference/meta.json`
has `"synthetic": true`, and every result carries a warning). To switch to
real data (needs network access):

```bash
python ingestion/fetch_spot.py --year 2025   # Energi Data Service -> spot_dk1/dk2.parquet
python ingestion/fetch_pv.py                 # PVGIS -> pv_profiles.parquet
python ingestion/build_consumption.py        # synthetic standard consumption profiles
```

Tariffs and taxes live in `engine/src/besscalc/config/tariffs.yaml` and
`taxes.yaml`; values marked `TODO verify` must be checked against the
DSOs' price sheets and current law before external use.

Any change to reference data, tariffs, taxes or engine logic changes
results, so re-baseline the golden regression cases:

```bash
python engine/tests/update_goldens.py
git diff engine/tests/golden_expected.json   # review: are the changes expected?
PYTHONPATH=engine/src python -m pytest engine/tests api/tests -q
```

Commit the data, the config and `golden_expected.json` together, with a
note on why the numbers moved. Bump `ENGINE_VERSION` in
`engine/src/besscalc/__init__.py` when results change, so stored leads
(which embed `engine_version` and `input_echo`) remain attributable.

## 5. Leads database: backups and retention

`BESSCALC_LEADS_DB` is a single SQLite file holding customer names,
phone numbers and emails (PII, GDPR). It is gitignored; never commit it.

- **Backup** (safe while the API is running):

  ```bash
  sqlite3 "$BESSCALC_LEADS_DB" ".backup '/backups/leads-$(date +%F).db'"
  ```

  Run it daily (cron/systemd timer), encrypt the copies, store them off
  the host, and test a restore occasionally
  (`sqlite3 /backups/leads-….db 'select count(*) from leads'`).
  Don't just `cp` the file during writes.
- **Restore:** stop the API, copy the backup to `BESSCALC_LEADS_DB`,
  start the API.
- **Retention:** agree a retention period with the installers (they are
  the data controllers for their leads) and delete older rows, e.g.
  `DELETE FROM leads WHERE created_at < '2026-01-01';` — remember backups
  age out too.
- **Per-tenant export / deletion request:**
  `GET /api/v1/tenants/<id>/leads` (or `/leads.csv`) with `X-Leads-Key`, or
  `sqlite3 … "DELETE FROM leads WHERE tenant_id='<id>' AND email='…'"`.
- Use one DB file per deployment; do not share it across hosts (SQLite on
  network filesystems is unreliable).
