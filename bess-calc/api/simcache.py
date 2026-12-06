"""LRU cache for simulation results.

The engine is deterministic, so a result is fully determined by the
canonical request, the engine version, and the bundled config + reference
data. The key covers all three; the data fingerprint uses (name, size,
mtime) of every config/data file so a re-ingest or config edit invalidates
cached results without a restart.
"""

from __future__ import annotations

import hashlib
import json
import threading
from collections import OrderedDict
from pathlib import Path

from besscalc import ENGINE_VERSION
from besscalc.data import CONFIG_DIR, data_dir
from besscalc.models import SimulationRequest, SimulationResult


def data_fingerprint() -> str:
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


def cache_key(request: SimulationRequest, fingerprint: str) -> str:
    canonical = json.dumps(request.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(f"{ENGINE_VERSION}|{fingerprint}|{canonical}".encode()).hexdigest()


class SimulationCache:
    def __init__(self, maxsize: int) -> None:
        self.maxsize = maxsize
        self._data: OrderedDict[str, SimulationResult] = OrderedDict()
        self._lock = threading.Lock()
        self.hits = 0
        self.misses = 0

    def get(self, key: str) -> SimulationResult | None:
        with self._lock:
            result = self._data.get(key)
            if result is None:
                self.misses += 1
                return None
            self._data.move_to_end(key)
            self.hits += 1
            return result

    def put(self, key: str, result: SimulationResult) -> None:
        if self.maxsize <= 0:
            return
        with self._lock:
            self._data[key] = result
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
            return {"size": len(self._data), "maxsize": self.maxsize, "hits": self.hits, "misses": self.misses}
