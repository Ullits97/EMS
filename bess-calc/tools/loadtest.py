"""Load test for the BESS calculator API (asyncio + httpx, no extra deps).

Simulates widget visitors as closed-loop "virtual users". Each user loops
over sessions picked from a weighted mix that mirrors what the widget and
API clients actually send:

    single    catalog -> one /simulate with include_sensitivity (one product)
    sweep     catalog -> parallel /simulate for every battery x PV package
              ("anbefal størrelse"), then /simulate + sensitivity for the best
    lazy      catalog -> /simulate -> /sensitivity (lazy-loaded block)
    batch     /simulate/batch with every catalog product (API integrators)
    lead      a single session followed by POST /leads

Inputs vary the way real visitors do: consumption is drawn from a skewed
distribution and rounded to 500 kWh, so popular inputs repeat (cache hits)
while the tail stays unique. `--unique` disables rounding (worst case: every
request is a cache miss).

Run from bess-calc/ against a server started with rate limits disabled,
otherwise you mostly measure the 429 path:

    BESSCALC_RATE_SIMULATE=0 BESSCALC_RATE_LEADS=0 \\
    BESSCALC_LEADS_DB=/tmp/loadtest-leads.db \\
      uvicorn api.main:app --port 8900 --workers 2 &
    python tools/loadtest.py --url http://127.0.0.1:8900 --users 8 --duration 120

Never point it at production: it writes leads and burns CPU.

Output: per-endpoint count, errors, throughput and p50/p95/max latency,
X-Cache hit rate, /health probe latency under load, and (with --pids or
--match) peak RSS of the server processes. `--json FILE` writes the raw
summary for later comparison.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import statistics
import sys
import time
from collections import defaultdict
from dataclasses import dataclass, field

import httpx

# --- input generation --------------------------------------------------------

PROFILES = ["base", "base", "base_ev", "base_hp", "base_ev_hp"]
ORIENTATIONS = ["S", "S", "SE_SW", "E_W"]
AREAS = ["DK1", "DK2"]
DSOS = ["n1", "radius", "cerius"]


def _annual_kwh(rng: random.Random, unique: bool) -> float:
    # Log-normal-ish around a typical Danish house (4-6 MWh), long tail up.
    value = min(max(rng.lognormvariate(8.6, 0.35), 2000.0), 20000.0)
    return round(value, 1) if unique else float(round(value / 500.0) * 500)


def make_inputs(rng: random.Random, unique: bool) -> dict:
    """The visitor's answers (everything except battery / PV choice)."""
    area = rng.choice(AREAS)
    dso = rng.choice(["n1"] if area == "DK1" else ["radius", "cerius"])
    return {
        "consumption": {"annual_kwh": _annual_kwh(rng, unique), "profile": rng.choice(PROFILES)},
        "site": {"price_area": area, "dso": dso},
        "orientation": rng.choice(ORIENTATIONS),
        "existing_pv_kwp": rng.choice([None, None, 4.0, 6.0, 8.0]),
    }


def build_request(inputs: dict, battery: dict, pv_kwp: float | None) -> dict:
    req = {
        "battery": {k: v for k, v in battery.items() if v is not None},
        "consumption": dict(inputs["consumption"]),
        "site": dict(inputs["site"]),
        "scenario": {"tax_scenario": "low_2026_27"},
    }
    if pv_kwp:
        req["pv"] = {"kwp": pv_kwp, "orientation": inputs["orientation"]}
    return req


# --- measurement ---------------------------------------------------------------


@dataclass
class Stats:
    latencies: dict[str, list[float]] = field(default_factory=lambda: defaultdict(list))
    errors: dict[str, dict[str, int]] = field(default_factory=lambda: defaultdict(lambda: defaultdict(int)))
    cache: dict[str, int] = field(default_factory=lambda: defaultdict(int))
    sessions: dict[str, int] = field(default_factory=lambda: defaultdict(int))
    session_latency: dict[str, list[float]] = field(default_factory=lambda: defaultdict(list))

    def record(self, name: str, seconds: float, status: int | str, x_cache: str | None) -> None:
        if status == 200:
            self.latencies[name].append(seconds)
            for tag in (x_cache or "").split(","):
                if tag:
                    self.cache[tag.strip()] += 1
        else:
            self.errors[name][str(status)] += 1


class Client:
    def __init__(self, http: httpx.AsyncClient, stats: Stats, timeout: float) -> None:
        self.http = http
        self.stats = stats
        self.timeout = timeout

    async def call(self, name: str, method: str, path: str, body: dict | None = None) -> dict | None:
        start = time.perf_counter()
        try:
            resp = await self.http.request(method, path, json=body, timeout=self.timeout)
        except httpx.HTTPError as exc:
            self.stats.record(name, time.perf_counter() - start, type(exc).__name__, None)
            return None
        self.stats.record(name, time.perf_counter() - start, resp.status_code, resp.headers.get("x-cache"))
        return resp.json() if resp.status_code == 200 else None


def _metric(result: dict | None) -> float:
    return (result or {}).get("npv_dkk", float("-inf")) if isinstance(result, dict) else float("-inf")


async def session(kind: str, c: Client, rng: random.Random, tenant: str, unique: bool) -> None:
    inputs = make_inputs(rng, unique)
    if kind == "batch":
        catalog = c.catalog_cache
        reqs = [build_request(inputs, b, inputs["existing_pv_kwp"]) for b in catalog["products"]]
        await c.call("batch", "POST", "/api/v1/simulate/batch", {"tenant_id": tenant, "requests": reqs})
        return

    catalog = await c.call("catalog", "GET", f"/api/v1/tenants/{tenant}/catalog") or c.catalog_cache
    batteries = catalog["products"]
    if kind == "sweep":
        pvs = [inputs["existing_pv_kwp"]] if inputs["existing_pv_kwp"] else [p["kwp"] for p in catalog["pv_products"]]
        combos = [(b, kwp) for b in batteries for kwp in pvs]
        results = await asyncio.gather(
            *(
                c.call("simulate", "POST", "/api/v1/simulate", {"tenant_id": tenant, "request": build_request(inputs, b, kwp)})
                for b, kwp in combos
            )
        )
        best = max(range(len(combos)), key=lambda i: _metric(results[i]))
        battery, kwp = combos[best]
    else:
        battery, kwp = rng.choice(batteries), inputs["existing_pv_kwp"] or rng.choice([None, 6.0])

    body = {"tenant_id": tenant, "request": build_request(inputs, battery, kwp)}
    if kind == "lazy":
        await c.call("simulate", "POST", "/api/v1/simulate", body)
        await c.call("sensitivity", "POST", "/api/v1/sensitivity", body)
    else:
        await c.call("simulate+sens", "POST", "/api/v1/simulate", {**body, "include_sensitivity": True})

    if kind == "lead":
        contact = {"name": "Load Test", "email": f"loadtest+{rng.randrange(10**9)}@example.invalid"}
        await c.call("lead", "POST", f"/api/v1/tenants/{tenant}/leads", {"contact": contact, "request": body["request"]})


MIX = {"single": 0.40, "sweep": 0.25, "lazy": 0.15, "batch": 0.10, "lead": 0.10}


async def user(uid: int, c: Client, args, deadline: float) -> None:
    rng = random.Random(args.seed * 1000 + uid)
    kinds, weights = zip(*MIX.items())
    await asyncio.sleep(rng.uniform(0, args.ramp))
    while time.monotonic() < deadline:
        kind = rng.choices(kinds, weights)[0]
        start = time.perf_counter()
        await session(kind, c, rng, args.tenant, args.unique)
        c.stats.sessions[kind] += 1
        c.stats.session_latency[kind].append(time.perf_counter() - start)
        await asyncio.sleep(rng.uniform(*args.think))


async def health_probe(c: Client, deadline: float) -> None:
    while time.monotonic() < deadline:
        await c.call("health", "GET", "/health")
        await asyncio.sleep(2.0)


# --- process memory ----------------------------------------------------------


def _rss_mb(pid: int) -> float | None:
    try:
        with open(f"/proc/{pid}/status") as fh:
            for line in fh:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) / 1024
    except OSError:
        return None
    return None


def find_pids(pattern: str) -> list[int]:
    pids = []
    for entry in os.listdir("/proc"):
        if not entry.isdigit() or int(entry) == os.getpid():
            continue
        try:
            with open(f"/proc/{entry}/cmdline", "rb") as fh:
                cmd = fh.read().replace(b"\0", b" ").decode(errors="replace")
        except OSError:
            continue
        if pattern in cmd:
            pids.append(int(entry))
    return pids + _descendants(pids)


def _descendants(roots: list[int]) -> list[int]:
    """Worker processes (uvicorn/gunicorn children don't repeat the cmdline)."""
    parent: dict[int, int] = {}
    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        try:
            with open(f"/proc/{entry}/stat") as fh:
                parent[int(entry)] = int(fh.read().rsplit(")", 1)[1].split()[1])
        except (OSError, IndexError, ValueError):
            continue
    found, frontier = [], set(roots)
    while frontier:
        children = [pid for pid, ppid in parent.items() if ppid in frontier and pid not in found]
        found += children
        frontier = set(children)
    return found


async def rss_sampler(pids: list[int], peak: dict[int, float]) -> None:
    while True:
        for pid in pids:
            rss = _rss_mb(pid)
            if rss is not None:
                peak[pid] = max(peak.get(pid, 0.0), rss)
        await asyncio.sleep(1.0)


# --- report ------------------------------------------------------------------


def pct(values: list[float], q: float) -> float:
    if not values:
        return float("nan")
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(round(q * (len(ordered) - 1))))]


def summarize(stats: Stats, elapsed: float, peak_rss: dict[int, float]) -> dict:
    endpoints = {}
    for name in sorted(set(stats.latencies) | set(stats.errors)):
        lat = stats.latencies.get(name, [])
        endpoints[name] = {
            "ok": len(lat),
            "errors": dict(stats.errors.get(name, {})),
            "rps": round(len(lat) / elapsed, 3),
            "p50_ms": round(pct(lat, 0.50) * 1000, 1) if lat else None,
            "p95_ms": round(pct(lat, 0.95) * 1000, 1) if lat else None,
            "max_ms": round(max(lat) * 1000, 1) if lat else None,
            "mean_ms": round(statistics.fmean(lat) * 1000, 1) if lat else None,
        }
    hits, misses = stats.cache.get("HIT", 0), stats.cache.get("MISS", 0)
    total_ok = sum(len(v) for k, v in stats.latencies.items() if k != "health")
    return {
        "elapsed_s": round(elapsed, 1),
        "requests_ok": total_ok,
        "throughput_rps": round(total_ok / elapsed, 3),
        "sessions": dict(stats.sessions),
        "session_p50_s": {k: round(pct(v, 0.5), 2) for k, v in stats.session_latency.items()},
        "session_p95_s": {k: round(pct(v, 0.95), 2) for k, v in stats.session_latency.items()},
        "cache_hit_rate": round(hits / (hits + misses), 3) if hits + misses else None,
        "endpoints": endpoints,
        "peak_rss_mb": {str(pid): round(mb) for pid, mb in sorted(peak_rss.items())},
    }


def print_report(summary: dict) -> None:
    print(f"\nelapsed {summary['elapsed_s']} s, {summary['requests_ok']} ok requests, "
          f"{summary['throughput_rps']} req/s, cache hit rate {summary['cache_hit_rate']}")
    print(f"sessions: {summary['sessions']}")
    print(f"session p50 s: {summary['session_p50_s']}")
    print(f"session p95 s: {summary['session_p95_s']}")
    print(f"\n{'endpoint':<15}{'ok':>6}{'err':>6}{'req/s':>8}{'p50 ms':>10}{'p95 ms':>10}{'max ms':>10}")
    for name, e in summary["endpoints"].items():
        err = sum(e["errors"].values())
        print(f"{name:<15}{e['ok']:>6}{err:>6}{e['rps']:>8}{e['p50_ms'] or '-':>10}{e['p95_ms'] or '-':>10}{e['max_ms'] or '-':>10}"
              + (f"   {e['errors']}" if err else ""))
    if summary["peak_rss_mb"]:
        print(f"\npeak RSS MB per process: {summary['peak_rss_mb']} "
              f"(total {sum(summary['peak_rss_mb'].values())})")


async def main(args) -> dict:
    stats = Stats()
    pids = list(args.pids or []) + (find_pids(args.match) if args.match else [])
    peak: dict[int, float] = {}
    async with httpx.AsyncClient(base_url=args.url, limits=httpx.Limits(max_connections=None)) as http:
        c = Client(http, stats, args.timeout)
        resp = await http.get(f"/api/v1/tenants/{args.tenant}/catalog")
        resp.raise_for_status()
        c.catalog_cache = resp.json()
        start = time.monotonic()
        deadline = start + args.duration
        sampler = asyncio.create_task(rss_sampler(pids, peak)) if pids else None
        tasks = [user(i, c, args, deadline) for i in range(args.users)]
        tasks.append(health_probe(c, deadline))
        await asyncio.gather(*tasks)
        elapsed = time.monotonic() - start
        if sampler:
            sampler.cancel()
    return summarize(stats, elapsed, peak)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--url", default="http://127.0.0.1:8000")
    p.add_argument("--tenant", default="demo")
    p.add_argument("--users", type=int, default=8, help="concurrent virtual users")
    p.add_argument("--duration", type=float, default=60.0, help="seconds to start new sessions")
    p.add_argument("--ramp", type=float, default=5.0, help="spread user start over N seconds")
    p.add_argument("--think", type=float, nargs=2, default=(2.0, 6.0), metavar=("MIN", "MAX"),
                   help="think time between a user's sessions, seconds")
    p.add_argument("--timeout", type=float, default=180.0, help="per-request timeout, seconds")
    p.add_argument("--unique", action="store_true", help="no input rounding: ~every request misses the cache")
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--pids", type=int, nargs="*", help="server PIDs to sample RSS from")
    p.add_argument("--match", help="sample RSS of processes whose cmdline contains this text")
    p.add_argument("--json", help="also write the summary as JSON to this file")
    return p.parse_args(argv)


if __name__ == "__main__":
    args = parse_args()
    summary = asyncio.run(main(args))
    print_report(summary)
    if args.json:
        with open(args.json, "w") as fh:
            json.dump(summary, fh, indent=2)
    sys.exit(0)
