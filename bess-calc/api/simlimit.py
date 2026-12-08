"""Optional limit on concurrent simulation computations per API process.

The widget's "Anbefal størrelse" flow fires its simulate requests in
parallel (3 or 9 at once). The engine is CPU-bound Python, so under the GIL
the parallel requests do not run faster together; they contend for it, and
the switching overhead made the 9-request burst ~20% slower than running
the same requests one after another. With a limit of 1 the computations
queue instead, and the burst finishes sooner. Results are unchanged.

Off by default (unlimited, the original behavior). Configure with:
    BESSCALC_SIM_CONCURRENCY  max simultaneous computations per process (0/unset = unlimited)

Only cache misses take a slot: result-cache hits (simcache.py) never wait.
Trade-off: requests queue FIFO-ish instead of sharing the CPU, so a single
request arriving behind a large burst waits for the queued ones; each
waiting request holds a server worker thread.
"""

from __future__ import annotations

import os
import threading
from collections.abc import Callable
from typing import TypeVar

ENV = "BESSCALC_SIM_CONCURRENCY"

T = TypeVar("T")
R = TypeVar("R")

_slots: threading.BoundedSemaphore | None = None
_configured = False
_lock = threading.Lock()


def _read_env() -> int:
    raw = os.environ.get(ENV, "").strip()
    try:
        return max(0, int(raw)) if raw else 0
    except ValueError:
        return 0


def get_slots() -> threading.BoundedSemaphore | None:
    """The process-wide semaphore, or None when unlimited (read env once)."""
    global _slots, _configured
    with _lock:
        if not _configured:
            limit = _read_env()
            _slots = threading.BoundedSemaphore(limit) if limit > 0 else None
            _configured = True
        return _slots


def reset() -> None:
    """Re-read the env on next use (tests)."""
    global _slots, _configured
    with _lock:
        _slots = None
        _configured = False


def limited(compute: Callable[[T], R]) -> Callable[[T], R]:
    """Wrap compute so at most BESSCALC_SIM_CONCURRENCY calls run at once."""

    def run(arg: T) -> R:
        slots = get_slots()
        if slots is None:
            return compute(arg)
        with slots:
            return compute(arg)

    return run
