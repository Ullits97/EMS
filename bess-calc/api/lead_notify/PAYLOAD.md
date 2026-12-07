# Lead notification webhook: payload v1

When a customer submits contact info and the tenant has opted in
(`api/notify_config/<tenant_id>.yaml` with a `webhook:` block), the API POSTs
one JSON object to the configured URL **after** the lead response has been
sent (background task). Machine-readable schema: [`payload.schema.json`](payload.schema.json).

## Request

```
POST <webhook.url>
Content-Type: application/json; charset=utf-8
User-Agent: bess-calc-lead-notify/1
X-BessCalc-Event: lead.created
X-BessCalc-Delivery: 03029a25-d031-436b-8e21-7541a4cbf4c5
X-BessCalc-Timestamp: 1796659372
X-BessCalc-Signature: sha256=4079f5dd...
```

## Body

Flat, one level, stable snake_case keys, so every field shows up directly in
Zapier ("Webhooks by Zapier → Catch Hook") and Make ("Webhooks → Custom
webhook → Redetermine data structure") without nested-path mapping.

```json
{
  "schema_version": 1,
  "event": "lead.created",
  "delivery_id": "03029a25-d031-436b-8e21-7541a4cbf4c5",
  "sent_at": "2026-12-07T16:02:52.910905+00:00",
  "test": true,
  "tenant_id": "demo",
  "lead_id": 0,
  "lead_created_at": "2026-12-07T16:02:52.910846+00:00",
  "contact_name": "Test Testesen",
  "contact_phone": "+45 12 34 56 78",
  "contact_email": "test@example.dk",
  "annual_kwh": 5500.0,
  "battery_name": "Standard 10 kWh",
  "pv_kwp": 6.0,
  "annual_savings_dkk_low": 3200.0,
  "annual_savings_dkk_high": 4100.0,
  "npv_dkk": 8500.0,
  "payback_years_low": 11.5,
  "payback_years_high": 14.0,
  "summary_da": "Nyt lead fra batteriberegneren (nr. 0)\n\nKontaktoplysninger\n  Navn: Test Testesen\n ..."
}
```

| Field | Type | Notes |
|---|---|---|
| `schema_version` | int | `1`. New keys may be added without a bump; removals/renames bump it. |
| `event` | string | Always `lead.created` for now. |
| `delivery_id` | string (UUID) | Same on every retry of one delivery — use it to de-duplicate. |
| `sent_at` | ISO 8601 UTC | When the payload was built. |
| `test` | bool | `true` only for notifications sent with the test CLI (fictitious lead). Filter these out in your Zap/scenario. |
| `tenant_id` | string | Installer tenant id. |
| `lead_id` | int | Id in the calculator's lead DB (`0` for test sends). |
| `lead_created_at` | ISO 8601 UTC | |
| `contact_name` / `contact_phone` / `contact_email` | string or null | At least one is set for real leads. All `null` when `include_contact: false`. |
| `annual_kwh` | number | Customer's yearly consumption. |
| `battery_name` | string | Selected battery product. |
| `pv_kwp` | number or null | `null` = no solar. |
| `annual_savings_dkk_low` / `_high` | number | Expected yearly savings range, DKK. |
| `npv_dkk` | number | Net present value, DKK. |
| `payback_years_low` / `_high` | number or null | `null` = does not pay back within battery lifetime. |
| `summary_da` | string | Ready-to-use Danish multi-line summary (e.g. for a CRM note or Slack message). |

## Verifying the signature

`X-BessCalc-Signature` is `sha256=` + hex HMAC-SHA256 of
`"<X-BessCalc-Timestamp>.<raw request body>"`, keyed with the secret stored in
the env var named by `webhook.secret_env`. Reject timestamps older than ~5
minutes to prevent replays. Always compute over the raw bytes, before any
JSON parsing.

```python
import hashlib, hmac, time

def verify(secret: str, timestamp: str, raw_body: bytes, signature: str) -> bool:
    if abs(time.time() - int(timestamp)) > 300:
        return False
    mac = hmac.new(secret.encode(), timestamp.encode() + b"." + raw_body, hashlib.sha256)
    return hmac.compare_digest("sha256=" + mac.hexdigest(), signature)
```

Zapier/Make catch-hook URLs are unguessable secrets themselves and don't
verify signatures; that's fine — the signature is for your own receivers.

## Delivery semantics

- At-least-once; respond 2xx quickly. Any 2xx = delivered.
- Retried: network errors, timeouts, HTTP 408/425/429 and 5xx, with
  exponential backoff (`backoff_s`, then ×2 each time, max 60 s; a numeric
  `Retry-After` up to 60 s is honoured), up to `max_attempts` total.
- Not retried: other 4xx (fix the URL/receiver).
- Each attempt has its own fresh timestamp/signature; `delivery_id` is unchanged.
- Failures are logged by the API (logger `bess-calc.lead_notify.*`, lead id
  only, no contact details); the lead itself is always saved regardless.
