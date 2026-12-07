# API security review

Scope: `api/main.py`, `api/leads.py`, `api/notifications.py`,
`api/tenants/*.yaml`, as of engine 0.1.0. Tests for each item live in
`api/tests/test_security.py` and `api/tests/test_perf_ops.py`.

Follow-up whole-app review (installer mode, admin, embed, GDPR, Docker):
`docs/security-review.md`.

## Findings and fixes

| # | Finding (before) | Severity | Fix |
|---|---|---|---|
| 1 | Leads API key stored in plain text in the committed `demo.yaml` (`demo-leads-key-change-me`), so anyone with repo access could read any lead. | High | Keys come from an env var (`api_key_env`) or are stored as a SHA-256 digest (`api_key_sha256`). Env keys shorter than 16 chars disable listing. Plain `api_key` still works but logs a startup warning (never the value). Demo tenant uses `BESSCALC_LEADS_KEY_DEMO`. |
| 2 | `x_leads_key != expected_key` is a short-circuit string compare (timing side channel); unlimited guesses. | Medium | SHA-256 both sides, `hmac.compare_digest`. Failed attempts per IP limited to 10 / 10 min (429). |
| 3 | Lead contact fields had no length/format limits; any string (incl. CR/LF, megabytes) was stored and mailed. | Medium | `name` ≤ 100, `phone` pattern ≤ 30, `email` pattern ≤ 254, control characters rejected, NFC-normalised, unknown fields rejected. |
| 4 | Client-supplied `result` stored as-is, so an attacker could put forged savings/NPV figures into the installer's lead list and email. | Medium | The server recomputes the result from `request` (cache makes this cheap); `result` is accepted for compatibility but ignored. |
| 5 | Lead submission accepted for tenants with lead capture disabled. | Low | 403 unless the tenant has a `leads` block. |
| 6 | Email headers: `To` comes from config, nothing validated; a malformed `notify_email` could add recipients. | Low (stdlib already refuses CR/LF) | `notify_email` must be one plain address (schema + send-time check); every header value is checked for CR/LF/NUL; contact data only goes into the body and a validated `Reply-To`. Send failures log the lead id and exception class only (SMTP errors can echo addresses). Sending moved to a background task so a slow SMTP server can't stall the request. `SMTP_SSL=1` supported. |
| 7 | Path traversal in tenant ids. Existing filter (alnum/`-`/`_`, compare to original) was effectively safe, but unknown ids were echoed back in the 404. | Info | Strict slug `^[a-z0-9][a-z0-9_-]{0,63}$`, resolved path must sit directly in the tenants dir (blocks symlink escapes), 404 no longer echoes input. |
| 8 | SQL injection. | None found | All queries were already parameterised; kept, plus a regression test. `list_leads` gained a bounded `LIMIT`. New DB files are created `0600`. |
| 9 | CORS allow-all hard-coded (`DEMO_MODE = True`). | Medium (for production) | `BESSCALC_CORS_ORIGINS` (comma list) or per-tenant `allowed_origins`; allow-all only as the demo-mode fallback when nothing is configured. Methods/headers narrowed to `GET/POST/OPTIONS` and `Content-Type`/`X-Leads-Key`. With `BESSCALC_DEMO_MODE=0` and no origins, no CORS headers are sent and `/demo`, `/widget.js` are not mounted. |
| 10 | No request body limit; no numeric bounds (`annual_kwh: Infinity` was accepted with a 200; huge values could overflow to non-finite results). | Medium | ASGI middleware rejects bodies > 256 KiB with 413 (Content-Length and chunked). API-level bounds: all numbers finite and ≤ 1e8, strings ≤ 120 chars, capacity/power/kWp ≤ 1000, annual kWh ≤ 1e6. |
| 11 | No rate limiting: each `/simulate` is seconds of CPU, trivially DoS-able; leads endpoint spammable. | Medium | Per-IP sliding-window limiter: simulate 120/min (batch items count individually), leads 5/10 min, returns 429 + `Retry-After` + Danish message. `X-Forwarded-For` only honoured with `BESSCALC_TRUST_PROXY_HEADERS=1`. |
| 12 | Error responses leaked internals: `DataError` messages included absolute file paths; unhandled exceptions used Starlette's default. | Low | Uniform `{"error": {"code", "message"}, "detail"}` payload; 503/500 messages are generic Danish text; validation errors no longer echo submitted values (could contain PII). |
| 13 | Invalid tenant YAML only surfaced as a 500 on first request. | Ops | Pydantic schema (`extra="forbid"`, colour/URL/email checks); all files validated at startup with a per-file, per-field error list; `/health` reports `degraded`. |

Also added: `X-Content-Type-Options: nosniff` and `Referrer-Policy: no-referrer` on all responses.

## Remaining risks / not done

- **Lead access auth is a shared static key.** No users, roles, rotation,
  or audit log. Real installer access needs proper auth (OIDC/magic-link)
  and per-user audit trail before production.
- **GDPR.** No retention/deletion policy for `leads.db` (no purge job, no
  "delete my data" endpoint), no explicit consent field or privacy-notice
  link in the payload, data unencrypted at rest, no DPA with installers.
  Leads are full PII and must get a retention period (e.g. auto-delete
  after N months) and a lawful-basis record before going live.
- **Rate limiter is per process, in memory.** Multiple uvicorn workers
  multiply the limit; restarts reset it. Use a shared store or rate-limit
  at the reverse proxy for real deployments. Behind a proxy, set
  `BESSCALC_TRUST_PROXY_HEADERS=1` or every client shares one IP.
- **CORS is not authorisation.** Any non-browser client can still call the
  API for any tenant; per-tenant origin binding of `tenant_id` is not
  enforced server-side.
- **SQLite** is fine for a PoC but not for concurrent multi-worker writes
  or backups; no migrations.
- **Simulation CPU cost.** A cache miss costs seconds of CPU on a worker
  thread; the batch endpoint runs items sequentially. A process pool or
  job queue would be needed for higher load.
- **Uvicorn access logs** record client IPs and paths (no PII in paths),
  which is still personal data under GDPR; configure log retention.
- Dependencies are not pinned (no lockfile for the Python side).
