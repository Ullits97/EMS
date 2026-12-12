"""In-memory cache of simulation results (on by default).

The engine is deterministic, so a result is fully determined by the
normalized request, the engine version and the bundled config + reference
data. The cache key covers all of them plus the tenant id; the data
fingerprint uses (name, size, mtime) of every config/data file so a
re-ingest or config edit invalidates cached results without a restart.

On by default (512 entries). Configure with env vars (read once, on first use):
    BESSCALC_SIM_CACHE_SIZE   max number of cached results (default 512; 0 = off)
    BESSCALC_SIM_CACHE_TTL_S  seconds an entry stays valid (default 3600; 0 = no expiry)

Cached values are the SimulationResult objects returned by the engine, so a
hit serializes to exactly the same response body as the original miss.
Errors (e.g. DataError) are never cached.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from pathlib import Path

from besscalc import ENGINE_VERSION
from besscalc.custom_load import key_dump  # eloverblik hook
from besscalc.data import CONFIG_DIR, data_dir
from besscalc.models import SimulationRequest, SimulationResult

SIZE_ENV = "BESSCALC_SIM_CACHE_SIZE"
TTL_ENV = "BESSCALC_SIM_CACHE_TTL_S"
DEFAULT_SIZE = 512
DEFAULT_TTL_S = 3600.0


def data_fingerprint() -> str:
    """Cheap fingerprint of bundled config + reference data (stat only)."""
    h = hashlib.sha256()
    for directory in (CONFIG_DIR, data_dir()):
        directory = Path(directory)
        if not directory.is_dir():
            h.update(f"missing:{directory}".encode())
            continue
        for path in sorted(directory.iterdir()):
            if path.suffix not in {".yaml", ".parquet", ".json"}:
                continue
            st = path.stat()
            h.update(f"{path.name}:{st.st_size}:{st.st_mtime_ns};".encode())
    return h.hexdigest()


def cache_key(tenant_id: str, request: SimulationRequest, fingerprint: str) -> str:
    """Key from the *normalized* request (defaults filled, keys sorted)."""
    # eloverblik hook: a custom load series enters via consumption.series_info.sha256
    data = key_dump(request)
    canonical = json.dumps(data, sort_keys=True, separators=(",", ":"))
    payload = json.dumps([ENGINE_VERSION, fingerprint, tenant_id, canonical])
    return hashlib.sha256(payload.encode()).hexdigest()


class SimulationCache:
    """Thread-safe LRU with a max size and a per-entry TTL."""

    def __init__(
        self,
        maxsize: int,
        ttl_s: float = DEFAULT_TTL_S,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.maxsize = maxsize
        self.ttl_s = ttl_s
        self._clock = clock
        self._data: OrderedDict[str, tuple[float, SimulationResult]] = OrderedDict()
        self._lock = threading.Lock()
        self.hits = 0
        self.misses = 0

    @property
    def enabled(self) -> bool:
        return self.maxsize > 0

    def get(self, key: str) -> SimulationResult | None:
        with self._lock:
            entry = self._data.get(key)
            if entry is not None and self.ttl_s > 0 and self._clock() - entry[0] > self.ttl_s:
                del self._data[key]
                entry = None
            if entry is None:
                self.misses += 1
                return None
            self._data.move_to_end(key)
            self.hits += 1
            return entry[1]

    def put(self, key: str, result: SimulationResult) -> None:
        if not self.enabled:
            return
        with self._lock:
            self._data[key] = (self._clock(), result)
            self._data.move_to_end(key)
            while len(self._data) > self.maxsize:
                self._data.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._data.clear()
            self.hits = 0
            self.misses = 0

    def stats(self) -> dict:
        with self._lock:
            return {
                "size": len(self._data),
                "maxsize": self.maxsize,
                "ttl_s": self.ttl_s,
                "hits": self.hits,
                "misses": self.misses,
            }


def _env_number(name: str, default: float) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return max(0.0, float(raw))
    except ValueError:
        return default


def cache_from_env() -> SimulationCache:
    return SimulationCache(
        maxsize=int(_env_number(SIZE_ENV, DEFAULT_SIZE)),
        ttl_s=_env_number(TTL_ENV, DEFAULT_TTL_S),
    )


_cache: SimulationCache | None = None
_cache_lock = threading.Lock()


def get_cache() -> SimulationCache:
    global _cache
    with _cache_lock:
        if _cache is None:
            _cache = cache_from_env()
        return _cache


def set_cache(cache: SimulationCache | None) -> None:
    """Replace the process-wide cache (None = re-read env on next use)."""
    global _cache
    with _cache_lock:
        _cache = cache


def cached_simulation(
    tenant_id: str,
    request: SimulationRequest,
    compute: Callable[[SimulationRequest], SimulationResult],
) -> SimulationResult:
    """Return compute(request), served from the cache when enabled."""
    cache = get_cache()
    if not cache.enabled:
        return compute(request)
    key = cache_key(tenant_id, request, data_fingerprint())
    cached = cache.get(key)
    if cached is not None:
        return cached
    result = compute(request)
    cache.put(key, result)
    return result
