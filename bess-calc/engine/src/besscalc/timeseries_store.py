"""Year-1 dispatch traces kept for the operation chart ("Drift over året").

The lifetime simulation already dispatches year 1 of every strategy at full
capacity; `simulate_lifetime` and the optimal solver hand that trace to
`remember_year1` (one hook line each), and `timeseries.year1_timeseries`
picks it up instead of dispatching the year again. Traces are the engine's
own `DispatchTrace` objects (active steps only), so nothing is copied.

Bounded LRU keyed by the request's physics (`reuse.lifetime_key`, the same
key the lifetime cache uses) plus the advanced-mode engine options. Env var
(read on first use):

    BESSCALC_TIMESERIES_STORE_SIZE  requests whose traces are kept (default 8; 0 = off)

This module must not import `.simulate` (simulate imports it).
"""

from __future__ import annotations

import os
import threading
from collections import OrderedDict
from typing import Any

SIZE_ENV = "BESSCALC_TIMESERIES_STORE_SIZE"
DEFAULT_SIZE = 8

_lock = threading.Lock()
_store: OrderedDict[str, dict[str, Any]] = OrderedDict()
_maxsize: int | None = None


def _size() -> int:
    global _maxsize
    if _maxsize is None:
        raw = os.environ.get(SIZE_ENV, "").strip()
        try:
            _maxsize = max(0, int(raw)) if raw else DEFAULT_SIZE
        except ValueError:
            _maxsize = DEFAULT_SIZE
    return _maxsize


def store_key(life) -> str:
    """Physics key of a `simulate.LifetimeInputs` (memoised on the object)."""
    key = getattr(life, "_year1_store_key", None)
    if key is None:
        from .reuse import lifetime_key

        key = lifetime_key(life.request, life.token) + "|" + repr(life.opts)
        life._year1_store_key = key
    return key


def remember_year1(life, strategy: str, trace) -> None:
    """Keep year 1's dispatch trace of `strategy` (full-capacity battery)."""
    if _size() <= 0:
        return
    key = store_key(life)
    with _lock:
        entry = _store.get(key)
        if entry is None:
            entry = _store[key] = {}
        entry[strategy] = trace
        _store.move_to_end(key)
        while len(_store) > _size():
            _store.popitem(last=False)


def lookup_year1(life, strategy: str):
    """The stored trace, or None."""
    if _size() <= 0:
        return None
    key = store_key(life)
    with _lock:
        entry = _store.get(key)
        if entry is None:
            return None
        _store.move_to_end(key)
        return entry.get(strategy)


def clear(reset: bool = False) -> None:
    """Drop all traces (`reset` also re-reads the size env var)."""
    global _maxsize
    with _lock:
        _store.clear()
        if reset:
            _maxsize = None


def stats() -> dict:
    with _lock:
        return {"size": len(_store), "maxsize": _size()}
