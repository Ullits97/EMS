# Security review (whole app, December 2026)

Scope: everything on `claude/improve-all-plus-features` as of commit
`87e084a`: the FastAPI backend (`api/`), installer token / advanced mode,
leads capture + `/admin` inbox + CSV export, GDPR export/erase/retention,
meter-data upload, embed options (`/embed/{tenant}`, iframe resizer,
`/embed-snippet`, WordPress plugin), analytics/metrics, CORS and security
headers, rate limiting and request bounds, the widget (XSS, postMessage,
share links), secrets handling and the Dockerfile. The earlier API review in
`api/SECURITY.md` (findings 1-13) was re-checked; its fixes still hold.

Regression tests for every fixed finding are in
`api/tests/test_security_hardening.py` (test names carry the finding id).
With no new configuration, every simulation/catalog/lead output is unchanged
and the golden/parity tests pass without re-baselining.

Severity is for a production deployment of the PoC (public widget, real
installer leads). Status: **fixed**, **fixed (opt-in)**, **accepted**
(known, low impact, or a deployment matter) or **needs decision** (product /
operator call).

## Findings

| # | Area | Finding | Severity | Status |
|---|---|---|---|---|
| S1 | Installer mode | `/installer/verify` lockout keyed on the socket IP, ignoring `BESSCALC_TRUST_PROXY_HEADERS`: behind a reverse proxy five wrong keys from anyone locked **every** installer of that tenant out for 10 min. Every verify call also inserted an entry into the failure table (unbounded memory growth). | Medium | fixed |
| S2 | Installer mode | A non-ASCII `X-Installer-Token` made `str.encode("ascii")` / `hmac.compare_digest` raise: unauthenticated 500 on `/simulate`, `/sensitivity`, `/simulate/batch`, lead submission. | Low | fixed |
| S3 | Installer mode | No minimum length for the installer key (`key_env`) or for `BESSCALC_INSTALLER_SECRET`. Verify is only rate-limited per IP, so a short key is guessable from many IPs; a guessed secret lets anyone mint tokens for every tenant. Now both must be ≥ 16 chars (same rule as the leads key), else installer mode is unavailable with a Danish status message. | Medium | fixed |
| S4 | Installer mode | Rotating an installer key did not revoke outstanding tokens (valid up to 2 h; only rotating the global secret did). The HMAC now also covers the tenant's current key digest. | Low | fixed |
| S5 | Admin inbox | `/admin` had no Content-Security-Policy although it keeps the leads key in `sessionStorage` and renders customer PII. No XSS was found (all rendering uses `textContent`; verified with an `<img onerror>` name in Chromium), so this is defence in depth: `default-src 'none'`, script only by SHA-256 of the page's own inline script, `connect-src 'self'`, `frame-ancestors 'none'`, `base-uri`/`form-action 'none'`. | Medium | fixed |
| S6 | Leads | One lead row stored by an older engine version (e.g. before `degradation` became required) failed model validation on read, so `GET /leads`, `leads.csv` and the inbox returned 500 for the whole tenant: the installer lost access to all leads, including for data-subject requests. Such rows now get a best-effort summary from the stored JSON. | Medium (availability) | fixed |
| S7 | CSV export | Formula-prefix check missed values with leading whitespace / line breaks (`" =HYPERLINK(…)"`, `"\n=1+1"`) in the free-text note and the client-chosen battery name; some importers trim and then evaluate. | Low | fixed |
| S8 | DoS / cost | Every simulation cost one rate-limit unit, but sensitivity (~3x CPU), strategy C (~4x), flex alternatives (~3x), grid services and the capacity-tariff scenario cost much more, and the per-tenant catalog flags for those features are not enforced server-side (see S13). Extras now cost additional units of the same `simulate` bucket; plain requests still cost exactly 1. Escape hatch: `BESSCALC_RATE_WEIGHTED=0`. | Medium | fixed |
| S9 | DoS / cost | Simulations run as sync handlers on the shared 40-thread pool; a handful of clients within their per-IP limits can occupy all threads for seconds each, starving `/health` (→ orchestrator restarts) and every other endpoint. New `BESSCALC_MAX_CONCURRENT_SIMS=N` rejects the (N+1)th concurrent simulation-type POST with 503 + `Retry-After`. | Medium | fixed (opt-in); **needs decision** on a production default (recommend N = CPU cores per worker) |
| S10 | Analytics | The anonymous event limiter (60/min per client) ignored the proxy setting, so behind a proxy all visitors shared one bucket and events were silently dropped. | Low | fixed |
| S11 | Dockerfile | The image runs as non-root `app` (good) but left `BESSCALC_ANALYTICS_DB` at `/app/data/analytics.db`, which `app` cannot write: opt-in analytics events returned 500 in the container. Now `/app/var/analytics.db`. | Low | fixed |
| S12 | Notifications | `smtplib` STARTTLS / `SMTP_SSL` used Python's default *unverified* TLS context: the SMTP password and each lead's name/phone/email could be intercepted by an on-path attacker. Now `ssl.create_default_context()` (certificate + hostname); `SMTP_TLS_VERIFY=0` is an explicit, logged escape hatch. | Medium | fixed |
| S13 | API | Tenant feature flags `day_view`, `flex_alternatives`, `grid_services_offered`, `capacity_tariff_scenarios` only drive the widget UI; any client can request those computations for any tenant. Not a confidentiality issue (public reference data), and the cost is covered by S8, but enforcing them would change API behaviour for existing clients. | Low | needs decision |
| S14 | Embed | `/embed-snippet` lists every tenant id publicly (who the operator's installer customers are). | Low | needs decision (e.g. free-text field outside demo mode) |
| S15 | Embed | `/embed/{tenant}` can be framed by any site unless the tenant sets `embed.allowed_origins` (then `frame-ancestors` is sent). Clickjacking the lead form requires the victim to type their own contact data, so impact is low. | Low | accepted; recommend `embed.allowed_origins` for every production tenant |
| S16 | Embed / WordPress | The script embed (and the WordPress plugin's default) loads `widget.js` from the API origin into the installer's page with full page privileges; the URL is unversioned so Subresource Integrity is impossible. Whoever controls the API host controls the installer's site. | Low | needs decision (versioned bundle + SRI, or recommend iframe) |
| S17 | Leads / GDPR | A lead stores the full simulation request; with meter-data upload that includes the household's 8 760 hourly consumption values (personal data that reveals daily routines), which the installer never needs in full. | Low | needs decision (data minimisation: drop `consumption_series` from stored leads, keep annual kWh) |
| S18 | Leads / GDPR | Installer access is one static shared key per tenant (kept in `sessionStorage` by `/admin`); no users, no audit log of who exported/erased what. | Medium | needs decision (carried over from `api/SECURITY.md`) |
| S19 | Metrics | `BESSCALC_METRICS=1` without `BESSCALC_METRICS_TOKEN` exposes request counts per tenant publicly. | Low | accepted (opt-in, documented); set the token |
| S20 | API | `/docs`, `/openapi.json` and `/health` (tenant count, cache stats, demo flag) are public in production; `GET /installer` reveals whether a tenant has advanced mode. | Info | accepted |
| S21 | Headers | No HSTS and no CSP on JSON/`/embed` responses (only `nosniff` + `Referrer-Policy`; `/embed` sends `frame-ancestors` when configured). JSON responses are not rendered; the embed page has no user-controlled content (all attributes escaped, `lang` validated). | Info | accepted; set HSTS at the TLS proxy |
| S22 | Rate limiting | All limiters are per process and in memory (limits × workers; reset on restart). Leads-key lockout is per IP across tenants; without `BESSCALC_TRUST_PROXY_HEADERS=1` behind a proxy one attacker locks out every installer. | Low | accepted (documented in `api/SECURITY.md`); configure the proxy setting / rate-limit at the proxy |
| S23 | Supply chain | Docker base images are tag-pinned, not digest-pinned; Python deps are version-pinned without hashes; npm uses `package-lock.json` + `npm ci`. | Low | accepted |

### Reviewed, no issue found

- **SQL injection**: all values are bound parameters; the only dynamic SQL
  fragments are fixed column-name literals (leads update, GDPR anonymise).
- **Path traversal**: tenant ids are a strict slug and the resolved file must
  sit directly in the tenants dir (`tenant_config._tenant_path`); `/embed`
  applies its own slug check before touching the file system.
- **Widget XSS**: React rendering only, no `dangerouslySetInnerHTML`; tenant
  URLs (`logo_url`, `cta_url`, `privacy_policy_url`) are scheme-checked in the
  tenant schema; the share-link hash parser accepts only whitelisted values.
- **postMessage**: the iframe bridge answers only `window.parent` from an
  allowed origin and posts heights to that origin only; the host-side resizer
  checks both `event.source` and `event.origin`.
- **WordPress plugin**: tenant/API settings sanitised, all output escaped
  (`esc_url`, `esc_attr`), settings page capability-checked.
- **GDPR export/erase**: behind the same leads-key guard and lockout, scoped
  by `tenant_id` in every query; `DELETE` is not allowed cross-origin by CORS.
- **Meter data**: lengths (8 760 / 35 040), finiteness, sign, per-slot and
  annual bounds validated server-side; tenant opt-in enforced (422); parsing
  happens in the browser with a 20 MB file cap.
- **Input bounds**: body ≤ 256 KiB (also chunked), numbers finite and bounded,
  strings ≤ 120 chars, batch ≤ 32 items, lifetime ≤ 30 years.
- **Secrets**: no keys, passwords or databases committed; tenant files hold
  env-var names or SHA-256 digests only; key comparisons are constant time.
- **Notifications**: header injection blocked, PII never logged.
- **Errors**: uniform payload, no paths/stack traces, validation errors do not
  echo submitted values.

## New configuration (all optional)

| Env var | Default | Effect |
|---|---|---|
| `BESSCALC_MAX_CONCURRENT_SIMS` | `0` (off) | Max concurrent simulation-type POSTs per process; overflow gets 503 + `Retry-After: 2`. |
| `BESSCALC_RATE_WEIGHTED` | on | `0` charges every simulation 1 unit again (S8). |
| `SMTP_TLS_VERIFY` | on | `0` disables SMTP certificate verification (self-signed relay only). |

Behaviour changes with no configuration: installer keys/secrets shorter than
16 chars now disable installer mode (S3); SMTP certificates are verified
(S12); requests with expensive extras consume more of the per-IP simulate
quota (S8); `/admin` sends a CSP header (S5).
