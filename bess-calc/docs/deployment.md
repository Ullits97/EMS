# Production deployment

How to run the BESS calculator API for real traffic: sizing, process model,
reverse proxy/TLS, configuration, backups and health checks. Complements
[`operations.md`](operations.md) (tenants, data updates, retention) and
[`../api/SECURITY.md`](../api/SECURITY.md). All paths are relative to
`bess-calc/`.

## 1. What the load looks like

| Request | Cost (one core, uncached) | Notes |
|---|---|---|
| `GET /api/v1/tenants/{id}/catalog` | ~2 ms | YAML parsed once per worker (`lru_cache`). |
| `GET /health` | ~15 ms | Re-validates every tenant file on each call. |
| `POST /api/v1/simulate` | **~2 s** | Pure-Python 15-year dispatch; holds the GIL. |
| `POST /api/v1/simulate` + `include_sensitivity` | **~7 s** | Base run + 4 sensitivity drivers. |
| `POST /api/v1/sensitivity` | ~7 s | Shares the cache with the above. |
| `POST /api/v1/simulate/batch` | ~2 s × items | Items run one after the other. |
| `POST .../leads` | ~2 s (or ~0 if cached) | Re-simulates the request server-side. |

A widget visitor who presses *Beregn* with "anbefal størrelse" sends up to
9 parallel `/simulate` calls (3 batteries × 3 PV packages for the demo
tenant) plus one `/simulate` with sensitivity for the winner: **~25 s of
CPU per uncached session**. A single-product visitor costs ~7 s. Everything
is deterministic, so repeat inputs are served from the per-worker LRU cache
(`X-Cache: HIT`, < 10 ms).

Consequences:

* Throughput is bounded by **cores**, not by I/O: roughly
  `cores / 2 s` uncached simulations per second. On a 4-core box that is
  ~2 simulations/s, i.e. ~6-8 full sizing sessions per minute when nothing
  is cached.
* A Python worker runs one simulation at a time (GIL). Extra workers only
  help up to the number of cores.
* The simulate endpoints are sync, so FastAPI runs them in its threadpool:
  the event loop is **not** blocked, but all simulations in a worker share
  one GIL. Without admission control (section 4) N concurrent requests in a
  worker each take ~N × 2 s and cheap requests (catalog, `/health`) wait for
  the GIL behind them.

## 2. Measured numbers

Measured with `tools/loadtest.py` (6 virtual users, 120 s, think time
2-6 s, default traffic mix, rate limits off) on a 4-vCPU / 16 GB Linux VM.
**Caveat:** the VM was shared with other CPU-heavy jobs (load average 8-22
on 4 cores during the runs), so absolute numbers are pessimistic and the
run-to-run noise is ±20 %; compare rows measured back-to-back. Every run
was saturated (offered load > capacity) and had a ~0 % cache hit rate:
visitors' inputs (consumption, profile, area, DSO, PV, battery) rarely
repeat within minutes.

| Config | req/s (ok) | `/simulate` p50 / p95 | +sensitivity p50 / p95 | single session p50 | catalog p50 / p95 | `/health` p50 / p95 | peak RSS / worker |
|---|---|---|---|---|---|---|---|
| 1 worker | 0.35 | 34.2 s / 36.1 s | 48.1 s / 60.4 s | 49.9 s | 78 ms / 1.04 s | 247 ms / 971 ms | 1141 MB |
| 2 workers | 0.48 | 16.0 s / 26.2 s | 28.2 s / 52.6 s | 19.6 s | 37 ms / 207 ms | 130 ms / 404 ms | n/a |
| 4 workers | 0.51 | 16.1 s / 21.0 s | 25.4 s / 39.7 s | 25.5 s | 27 ms / 93 ms | 100 ms / 517 ms | n/a |
| 1 worker + gate | 0.32 | 32.5 s / 47.9 s | 25.9 s / 51.4 s | 30.5 s | 17 ms / 68 ms | 46 ms / 251 ms | 1266 MB |
| 2 workers + gate | 0.46 | 24.4 s / 45.5 s | 20.4 s / 32.4 s | 23.1 s | 15 ms / 61 ms | 80 ms / 267 ms | 917-1028 MB |
| 4 workers + gate | 0.61 | 10.1 s / 33.5 s | 13.4 s / 31.8 s | 14.8 s | 19 ms / 367 ms | 54 ms / 402 ms | 802-889 MB |
| **back-to-back pair (load 8-12):** | | | | | | | |
| 4 workers | 0.57 | 24.6 s / 28.9 s | 22.4 s / 32.7 s | 27.1 s | 29 ms / 224 ms | 102 ms / 756 ms | 696-1056 MB |
| 4 workers + gate | 0.68 | 13.2 s / 29.1 s | 15.1 s / 27.7 s | 16.1 s | 18 ms / 89 ms | 66 ms / 181 ms | 618-967 MB |
| 2 workers + gate + `MALLOC_ARENA_MAX=2` | 0.78* | 12.3 s / 22.7 s | 12.0 s / 29.4 s | 16.0 s | 17 ms / 50 ms | 38 ms / 133 ms | 692-722 MB |

"gate" = `BESSCALC_SIM_CONCURRENCY=1`. *measured while the VM was
quieter (load 8), so the throughput is not comparable; the memory is.
(RSS for the 2/4-worker baseline rows was not captured: the first version
of the script only sampled the master process.)

Findings:

1. **CPU is the bottleneck, nothing else.** A `/simulate` miss is ~2 s of
   pure-Python dispatch loop (`simulate.dispatch_year`, ~65 % of the time)
   that holds the GIL. Throughput scales with cores, not with workers
   beyond cores or with threads. The event loop is never blocked: the
   endpoints are sync and FastAPI runs them in its threadpool.
2. **Without a gate, a worker does processor sharing.** Up to 40 requests
   per worker compute concurrently, so every request takes about
   "requests in flight × 2 s" and nothing finishes early; the catalog and
   `/health` queue for the GIL (health p95 up to ~1 s). With
   `BESSCALC_SIM_CONCURRENCY=1` simulations run one at a time per worker
   (FIFO): median latency roughly halves at 4 workers, catalog/health stay
   fast, throughput is equal or slightly better. The tail (p95) is similar,
   as expected for FIFO vs. sharing at the same capacity.
3. **The result cache rarely hits for real traffic** (0 % in all runs). It
   helps repeat visits and re-renders of the same input, not load. Raising
   `BESSCALC_SIM_CACHE_SIZE` buys little.
4. **Memory per worker is ~0.6 GB single-threaded, 0.7-1.3 GB under
   concurrent load.** The engine memoizes per-site plans (`lru_cache`,
   ~7 MB each, up to 32) and glibc creates a malloc arena per threadpool
   thread. `MALLOC_ARENA_MAX=2` cut peak RSS by ~25-30 % (≈ 700 MB/worker)
   with no measurable slowdown.
5. **Bursts are large.** One "anbefal størrelse" click is up to 9 parallel
   simulations plus a ~7 s sensitivity run. A 4-core box completes roughly
   one uncached sizing session every ~8-10 s; plan capacity in sessions per
   minute, not requests per second.

## 3. Recommended setup

**Workers.** `workers = number of cores` (physical/vCPU available to the
container), not `2 × cores + 1`: requests are CPU-bound. On a 2-vCPU VM
use 2 workers, on 4 vCPU use 4. More workers than cores only add memory
and contention.

**Memory.** Budget **~1.2 GB per worker** (≈ 120 MB after import, ~600 MB
warm and single-threaded, up to 1.3 GB under concurrent load), or ~0.8 GB
per worker with `MALLOC_ARENA_MAX=2` (recommended; set it in the
environment). 4 workers → 4-5 GB container limit (3.5-4 GB with
`MALLOC_ARENA_MAX=2`). The result cache itself is small (512 entries,
a few MB); it is per worker.

**Admission control.** Set `BESSCALC_SIM_CONCURRENCY=1` (section 4). It
does not change any result, keeps `/health` and the catalog responsive and
lowers median latency under overload.

**Process manager.** Either `uvicorn --workers N` (simplest; used in the
Docker image) or gunicorn with uvicorn workers if you want
`max_requests` recycling and graceful reloads:

```bash
gunicorn api.main:app -k uvicorn.workers.UvicornWorker -w 4 \
  --bind 0.0.0.0:8000 --timeout 120 --graceful-timeout 30 \
  --max-requests 2000 --max-requests-jitter 200
```

(gunicorn is not in `requirements.txt`; `pip install gunicorn` in the image
if you use it.) Each worker keeps its own result cache, rate-limit counters
and metrics.

**Timeouts.** A sensitivity request can take 7 s on an idle core and much
longer under load. Use ≥ 120 s upstream timeouts at the proxy (and the
gunicorn `--timeout`), otherwise the proxy returns 504 for work the API is
still doing.

**Scaling out.** Instances are stateless except for the SQLite leads DB.
To run more than one host, either keep leads on one "primary" instance
(route `POST /leads` and the `/leads*` admin endpoints there) or move leads
to a shared database first. SQLite on NFS/SMB is not supported.

## 4. Admission control (`BESSCALC_SIM_CONCURRENCY`)

Opt-in per-worker gate around cache-missing simulations (`api/simgate.py`).
Off by default (no behaviour change).

| Variable | Default | Meaning |
|---|---|---|
| `BESSCALC_SIM_CONCURRENCY` | `0` (off) | Max simulations computing at once per worker. `1` is right for CPU-bound workers; `2` hides a little latency on hyper-threaded cores. |
| `BESSCALC_SIM_MAX_WAITING` | `32` | Max requests queued per worker; beyond that → `503` with `code: "busy"` and `Retry-After: 5`. Keep below the threadpool size (40) so catalog/health always get a thread; keep ≥ ~2 sizing sweeps (2 × 9). |
| `BESSCALC_SIM_WAIT_TIMEOUT_S` | `60` | A queued request gives up after this long (`503 busy`). |

With the gate on, identical concurrent requests (same cache key, e.g. two
visitors with the default inputs) compute once; the others wait and read
the result from the cache (`X-Cache: HIT`). Cache hits never queue.
Results are byte-identical with and without the gate (tested in
`api/tests/test_simgate.py`).

## 5. Reverse proxy and TLS

The API must be served over https (installer sites are https; browsers
block mixed content). Terminate TLS at a reverse proxy and forward to the
workers on a private port.

Set `BESSCALC_TRUST_PROXY_HEADERS=1` behind exactly one proxy: the API
takes the **last** `X-Forwarded-For` entry as the client IP (the one your
proxy appended). Without it every visitor shares the proxy's IP and hits the
per-IP rate limit together. With more than one proxy hop, make the outer
proxy overwrite (not append) the header.

nginx:

```nginx
limit_req_zone $binary_remote_addr zone=sim:10m rate=60r/m;

server {
    listen 443 ssl http2;
    server_name api.example.dk;
    ssl_certificate     /etc/letsencrypt/live/api.example.dk/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/api.example.dk/privkey.pem;

    client_max_body_size 300k;          # API limit is 256 KiB
    proxy_read_timeout   120s;          # sensitivity runs take seconds
    proxy_set_header Host              $host;
    proxy_set_header X-Forwarded-For   $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;

    location /api/v1/simulate {         # shared limit across workers/hosts
        limit_req zone=sim burst=20 nodelay;
        proxy_pass http://127.0.0.1:8000;
    }
    location /metrics { deny all; }     # or allow your scraper only
    location / { proxy_pass http://127.0.0.1:8000; }
}
```

Caddy (automatic Let's Encrypt):

```caddyfile
api.example.dk {
    request_body { max_size 300KB }
    reverse_proxy 127.0.0.1:8000 {
        transport http { read_timeout 120s }
    }
}
```

The built-in rate limiter is per worker (effective limit = limit ×
workers); the proxy's `limit_req` is the shared one.

## 6. Environment variables

Production essentials:

| Variable | Recommended | Why |
|---|---|---|
| `BESSCALC_DEMO_MODE` | `0` | Disables allow-all CORS fallback and the `/demo` page. Serve `widget.js` from a CDN/web server (or set it via `BESSCALC_EMBED_WIDGET_URL`). |
| `BESSCALC_CORS_ORIGINS` | installer origins, comma-separated | Or per-tenant `allowed_origins`. |
| `BESSCALC_TRUST_PROXY_HEADERS` | `1` behind one proxy | Real client IPs for rate limiting. |
| `BESSCALC_LEADS_DB` | `/var/lib/bess-calc/leads.db` | On a persistent, backed-up volume. |
| `BESSCALC_ANALYTICS_DB` | `/var/lib/bess-calc/analytics.db` | Only if tenants enable analytics. |
| `BESSCALC_SIM_CONCURRENCY` | `1` | Section 4. |
| `MALLOC_ARENA_MAX` | `2` | glibc setting; ~25-30 % less RSS per worker (section 2). |
| `BESSCALC_LEADS_KEY_<TENANT>` | ≥ 16 random chars | Per-tenant leads-inbox keys (if the tenant uses `api_key_env`). |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM` | your mail relay | Lead notifications; unset = no mails (leads still stored). |

Tuning (defaults are fine for most): `BESSCALC_RATE_SIMULATE` (120/min/IP,
batch items count individually), `BESSCALC_RATE_LEADS` (5 per 10 min),
`BESSCALC_SIM_CACHE_SIZE` (512 per worker), `BESSCALC_BATCH_MAX_ITEMS` (32),
`BESSCALC_MAX_BODY_BYTES` (256 KiB). Observability: `BESSCALC_ACCESS_LOG=1`,
`BESSCALC_METRICS=1` + `BESSCALC_METRICS_TOKEN` (per-worker counters; see
`api/observability.py`). Optional features: `BESSCALC_INSTALLER_SECRET`,
`BESSCALC_DATA_DIR`, `BESSCALC_TENANTS_DIR`.

Secrets (leads keys, SMTP password, installer/metrics secrets) belong in
your secret store / an env file with mode 600, never in the image or git.

## 7. Health checks

`GET /health` returns `{"status": "ok" | "degraded", ...}` with HTTP 200 in
both cases; `degraded` means reference data files are missing or a tenant
file is invalid. It costs ~15 ms of CPU (it re-reads tenant files).

* **Liveness / container `HEALTHCHECK`:** `GET /health`, interval 30 s,
  timeout ≥ 5 s (10 s if you run without the admission gate: under
  saturation a worker can take seconds to get the GIL), 3 retries.
* **Readiness / load-balancer check:** `GET /health` and require
  `"status":"ok"` in the body, so a host with missing data is taken out of
  rotation instead of returning 503 to visitors.
* **Synthetic check (monitoring):** `GET /api/v1/tenants/<tenant>/catalog`
  per live tenant every few minutes; alert on non-200.

## 8. Backups of the leads DB

`BESSCALC_LEADS_DB` holds PII (names, phones, emails). Details and
retention in [`operations.md` §5](operations.md#5-leads-database-backups-and-retention);
the short version:

```bash
# daily, safe while the API runs (uses SQLite's online backup API)
sqlite3 /var/lib/bess-calc/leads.db ".backup '/backups/leads-$(date +%F).db'"
gpg --encrypt -r ops@example.dk /backups/leads-$(date +%F).db && rm /backups/leads-$(date +%F).db
find /backups -name 'leads-*.db.gpg' -mtime +30 -delete
```

Ship the encrypted copies off-host, test a restore monthly
(`sqlite3 restored.db 'select count(*) from leads'`), never `cp` the live
file. Restore = stop API, put file back, start API. `python
tools/purge_leads.py` applies the GDPR retention period.

## 9. docker-compose example

```yaml
# docker-compose.yml (next to the bess-calc directory)
services:
  api:
    build: ./bess-calc
    image: bess-calc:latest
    restart: unless-stopped
    command: ["uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "4"]
    environment:
      BESSCALC_DEMO_MODE: "0"
      BESSCALC_CORS_ORIGINS: "https://www.installer-a.dk,https://installer-b.dk"
      BESSCALC_TRUST_PROXY_HEADERS: "1"
      BESSCALC_SIM_CONCURRENCY: "1"
      MALLOC_ARENA_MAX: "2"
      BESSCALC_LEADS_DB: /app/var/leads.db
      BESSCALC_ANALYTICS_DB: /app/var/analytics.db
      SMTP_HOST: smtp.example.dk
      SMTP_FROM: beregner@example.dk
    env_file: ./secrets.env          # SMTP_USER, SMTP_PASSWORD, BESSCALC_LEADS_KEY_* (chmod 600)
    volumes:
      - leads:/app/var
      - ./bess-calc/api/tenants:/app/api/tenants:ro   # edit tenants without rebuilding
    expose: ["8000"]
    deploy:
      resources:
        limits: { cpus: "4", memory: 4g }
    healthcheck:
      test: ["CMD", "python", "-c", "import urllib.request,sys; sys.exit(b'\"ok\"' not in urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=8).read())"]
      interval: 30s
      timeout: 10s
      retries: 3
      start_period: 20s

  caddy:
    image: caddy:2
    restart: unless-stopped
    ports: ["80:80", "443:443"]
    volumes:
      - ./Caddyfile:/etc/caddy/Caddyfile:ro
      - caddy_data:/data
    depends_on:
      api: { condition: service_healthy }

  backup:
    image: alpine:3.20
    restart: unless-stopped
    volumes:
      - leads:/data:ro
      - ./backups:/backups
    entrypoint: ["/bin/sh", "-c"]
    command:
      - apk add --no-cache sqlite >/dev/null &&
        while true; do
          sqlite3 /data/leads.db ".backup '/backups/leads-$$(date +%F).db'";
          find /backups -name 'leads-*.db' -mtime +14 -delete;
          sleep 86400;
        done

volumes:
  leads:
  caddy_data:
```

`Caddyfile` for this compose file:

```caddyfile
api.example.dk {
    request_body { max_size 300KB }
    reverse_proxy api:8000 {
        transport http { read_timeout 120s }
    }
}
```

Notes: the image already runs as an unprivileged user and writes only to
`/app/var`; the backup sidecar mounts the volume read-only and should be
followed by encryption + off-site copy (section 8). Tenant edits need a
restart (`docker compose restart api`) because tenant configs are cached
per worker.

## 10. Load testing

`tools/loadtest.py` (asyncio + httpx, no extra dependencies) replays the
widget's traffic mix against a running server: catalog, single
calculations with sensitivity, "anbefal størrelse" sweeps, lazy
sensitivity, batch calls and lead submissions, with realistic repeat
rates. Run it against a staging instance with rate limits disabled:

```bash
BESSCALC_RATE_SIMULATE=0 BESSCALC_RATE_LEADS=0 BESSCALC_LEADS_DB=/tmp/lt.db \
  uvicorn api.main:app --port 8900 --workers 4 &
python tools/loadtest.py --url http://127.0.0.1:8900 --users 6 --duration 120 \
  --match "port 8900" --json /tmp/lt.json
```

`--unique` makes every request a cache miss (worst case); `--match` samples
the server processes' RSS. It writes leads, so never aim it at production.
