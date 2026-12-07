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

## Optional: Schedule export

Turns the calculator's price-optimized dispatch (strategy B — the same
`PriceOptimizedStrategy` and `defaults.yaml` quantiles the simulation uses)
into an operational next-day plan for a real battery. Off by default: with
the flag unset or `false`, the route answers 404 and nothing else changes.

Enable per tenant in `api/tenants/<id>.yaml`:

```yaml
schedule_export: true
```

`POST /api/v1/tenants/<id>/schedule` (add `?format=ha` for Home Assistant):

```jsonc
{
  "date": "2026-12-08",                       // optional, default: tomorrow (DK time)
  "spot_prices_dkk_kwh": [0.62, 0.58, ...],   // optional; 23/24/25 hourly or 92/96/100 15-min values, DKK/kWh ex VAT
  "battery": {"capacity_kwh": 10, "power_kw": 5, "roundtrip_efficiency": 0.92, "depth_of_discharge": 0.9},
  "soc_pct": 35,                              // current state of charge
  "load_kwh": 0.6,                            // per hour (scalar) or per slot (list)
  "pv_kwh": 0,                                // per hour (scalar) or per slot (list)
  "site": {"price_area": "DK1", "dso": "n1", "supplier_markup_dkk_kwh": 0.04, "tax_scenario": "low_2026_27"}
}
```

The JSON response has one entry per slot (`mode` = `charge` | `solar_charge`
| `discharge` | `idle`, `power_kw` (+charge / −discharge), `soc_end_pct`,
spot and all-in buy price) plus a `summary` (kWh moved, estimated savings vs.
no battery). Without `spot_prices_dkk_kwh` a built-in sample curve is used and
`price_source` is `"sample"`. Planning lives in
`engine/src/besscalc/schedule.py`, the route in `api/schedule.py`.

Fetch tomorrow's prices from Energi Data Service (published ~13:00; tries
`DayAheadPrices`, then legacy `Elspotprices`) and call the API; if the fetch
fails, the price field is omitted and the API's sample prices are used:

```bash
python ingestion/fetch_tomorrow_prices.py --area DK1 --soc 35 --capacity 10 --power 5 \
    --load 0.6 --api http://localhost:8000 --tenant demo --format ha
```

Home Assistant — REST sensor (`state` = mode of the current slot, or
`pending`/`expired` outside the plan day) and an example automation. Map the
modes to your own inverter's entities/services:

```yaml
rest:
  - resource: http://bess-calc.local:8000/api/v1/tenants/demo/schedule?format=ha
    method: POST
    headers: {Content-Type: application/json}
    payload: >-
      {"date": "{{ now().date() }}",
       "battery": {"capacity_kwh": 10, "power_kw": 5},
       "soc_pct": {{ states('sensor.battery_soc') | float(0) }},
       "load_kwh": 0.6}
    scan_interval: 900
    sensor:
      - name: Batteriplan
        unique_id: bess_schedule
        value_template: "{{ value_json.state }}"
        json_attributes_path: "$.attributes"
        json_attributes: [current_power_kw, next_change, next_mode, charge_hours, discharge_hours, estimated_savings_dkk, plan]

automation:
  - alias: Batteri følger dagsplan
    trigger:
      - platform: state
        entity_id: sensor.batteriplan
    action:
      - choose:
          - conditions: "{{ trigger.to_state.state == 'charge' }}"
            sequence:
              - service: select.select_option
                target: {entity_id: select.inverter_work_mode}
                data: {option: "Force charge"}
          - conditions: "{{ trigger.to_state.state == 'discharge' }}"
            sequence:
              - service: select.select_option
                target: {entity_id: select.inverter_work_mode}
                data: {option: "Self-use"}
          - conditions: "{{ trigger.to_state.state in ['idle', 'solar_charge'] }}"
            sequence:
              - service: select.select_option
                target: {entity_id: select.inverter_work_mode}
                data: {option: "Hold"}
```

The example re-plans *today* every 15 min from the live SoC (stable in
practice, since strategy B's slot ranking depends only on the day's prices).
Add `spot_prices_dkk_kwh` from an Energi Data Service/Nord Pool integration
to the payload for real operation — without it the sample curve is used.
Limitations: rule-based daily horizon (no cross-midnight optimisation), no
battery-to-grid export, load/PV are user-supplied forecasts, and energy
already stored is deducted from the day's grid-charge budget.
