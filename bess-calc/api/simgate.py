"""Per-worker admission control for CPU-bound simulations (opt-in).

A simulation is ~2 s of pure-Python CPU (sensitivity ~7 s). The endpoints
are sync, so FastAPI runs them in its threadpool (40 threads); without a
limit, every in-flight simulation in a worker shares one GIL. Under load
that means processor sharing: N concurrent requests all take ~N x 2 s,
nothing finishes early, and cheap requests (catalog, /health) queue for the
GIL behind them.

`SimulationGate` bounds that:

* at most `concurrency` simulations compute at once per worker; the rest
  wait FIFO-ish on a semaphore (first come, first finished: lower median
  latency than processor sharing at the same throughput);
* at most `max_waiting` requests wait; beyond that the request is shed with
  503 + Retry-After immediately instead of piling up threads;
* a waiter gives up after `wait_timeout_s` (503);
* single-flight: concurrent identical requests (same cache key) compute
  once; the followers wait for the leader and read its result from the
  cache.

Results are unchanged: the gate only decides *when* `run_simulation` runs.
Disabled (no-op) unless BESSCALC_SIM_CONCURRENCY > 0.
"""

from __future__ import annotations

import os
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Callable, Iterator, TypeVar

T = TypeVar("T")


class GateBusy(Exception):
    """Raised when a simulation cannot be admitted (queue full / timed out)."""

    def __init__(self, retry_after_s: float) -> None:
        super().__init__("simulation queue full")
        self.retry_after_s = retry_after_s


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer, got {raw!r}") from exc


@dataclass(frozen=True)
class GateSettings:
    concurrency: int = 0  # 0 = gate disabled (default: unchanged behaviour)
    max_waiting: int = 32
    wait_timeout_s: float = 60.0

    @classmethod
    def from_env(cls) -> GateSettings:
        return cls(
            concurrency=_env_int("BESSCALC_SIM_CONCURRENCY", 0),
            max_waiting=_env_int("BESSCALC_SIM_MAX_WAITING", 32),
            wait_timeout_s=float(_env_int("BESSCALC_SIM_WAIT_TIMEOUT_S", 60)),
        )


class SimulationGate:
    def __init__(self, settings: GateSettings | None = None) -> None:
        self.settings = settings or GateSettings()
        self.enabled = self.settings.concurrency > 0
        self._sem = threading.BoundedSemaphore(max(1, self.settings.concurrency))
        self._lock = threading.Lock()
        self._waiting = 0
        self._inflight: dict[str, threading.Event] = {}
        self.shed = 0
        self.deduped = 0
        self._local = threading.local()  # re-entrancy: nested runs reuse the slot

    def stats(self) -> dict:
        with self._lock:
            return {
                "concurrency": self.settings.concurrency,
                "waiting": self._waiting,
                "inflight_keys": len(self._inflight),
                "shed": self.shed,
                "deduped": self.deduped,
            }

    def _busy(self) -> GateBusy:
        with self._lock:
            self.shed += 1
        # Rough hint: a few simulations' worth of time.
        return GateBusy(retry_after_s=5.0)

    @contextmanager
    def _slot(self) -> Iterator[None]:
        with self._lock:
            full = self._waiting >= self.settings.max_waiting
            if not full:
                self._waiting += 1
        if full:
            raise self._busy()
        try:
            acquired = self._sem.acquire(timeout=self.settings.wait_timeout_s)
        finally:
            with self._lock:
                self._waiting -= 1
        if not acquired:
            raise self._busy()
        self._local.holding = True
        try:
            yield
        finally:
            self._local.holding = False
            self._sem.release()

    def holding(self) -> bool:
        """True inside a slot on this thread (nested runs must not re-queue)."""
        return getattr(self._local, "holding", False)

    def run(self, key: str, compute: Callable[[], T], lookup: Callable[[], T | None]) -> T:
        """Run `compute` inside a slot. If an identical request (`key`) is
        already computing, wait for it and return `lookup()` instead (falls
        back to computing if that finds nothing, e.g. the leader failed).
        Raises GateBusy when the queue is full or the wait times out."""
        if not self.enabled or self.holding():
            return compute()
        while True:
            with self._lock:
                event = self._inflight.get(key)
                leader = event is None
                if leader:
                    event = self._inflight[key] = threading.Event()
                else:
                    self.deduped += 1
            if leader:
                try:
                    with self._slot():
                        return compute()
                finally:
                    with self._lock:
                        self._inflight.pop(key, None)
                    event.set()
            if not event.wait(timeout=self.settings.wait_timeout_s):
                raise self._busy()
            found = lookup()
            if found is not None:
                return found
