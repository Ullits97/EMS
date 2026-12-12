"""Reuse of identical work in the simulation (faster battery sizing).

The widget's "Anbefal størrelse" flow sends one simulate request per battery
(x PV) candidate, and every request simulates 15 lifetime years for two
strategies. Profiling that flow showed three kinds of work that are repeated
with identical inputs and therefore identical results:

1. ``YearReuse.clipped`` - the dispatch prologue (PV surplus and residual
   load clipped to the battery's power caps, converted to Python lists) is
   the same for every lifetime year of one strategy: it depends on the
   dispatch context and the power caps, not on the degraded capacity.
   Computed once per request and strategy instead of once per year.
2. ``YearReuse.account`` - a year in which the battery never acts (empty
   dispatch trace, e.g. self-consumption without PV) has a battery-
   independent result: the accounting then only sums the no-battery
   import/export. Years with the same strategy, plan and price shift reuse
   the first such result instead of re-running the full-year accounting.
3. ``LifetimeCache`` - the lifetime simulation does not depend on the
   economic inputs (prices of battery/PV, battery name, PV ownership,
   realism factor, discount rate). A bounded, thread-safe LRU keyed on all
   *other* request fields (plus the reference-data token) lets a request
   that differs only in those fields (e.g. the same battery with an edited
   price, or "har solceller" vs. "overvejer solceller") reuse the lifetime
   simulation. Concurrent requests for the same key compute it once.

All three reuse results computed by the very same code from the very same
inputs, so outputs are bit-identical (tests/test_reuse.py compares cached and
uncached results byte for byte). Configure with env vars (read on first use):

    BESSCALC_LIFETIME_CACHE_SIZE  max cached lifetime simulations (default 128; 0 = off)

``set_enabled(False)`` switches all three off (tests compare both paths).
This module must not import ``.simulate`` at import time (simulate imports it).
"""

from __future__ import annotations

import dataclasses
import json
import os
import threading
from collections import OrderedDict
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

import numpy as np

from .custom_load import key_dump  # eloverblik hook

if TYPE_CHECKING:
    from .simulate import LifetimeRaw

SIZE_ENV = "BESSCALC_LIFETIME_CACHE_SIZE"
DEFAULT_SIZE = 128

# Request fields that only enter the economics, never simulate_lifetime (nor
# the optimal strategy's lifetime: `optimal_dispatch` only decides whether it
# is computed). `discount_rate` is not one of them: it discounts the value of
# capacity in the dispatch wear cost (wear.py).
ECONOMIC_ONLY_FIELDS = {
    "battery": ("name", "price_dkk_installed"),
    "pv": ("price_dkk_installed", "ownership"),
    "scenario": ("realism_factor", "optimal_dispatch", "price_scenarios"),
}

_enabled = True


def set_enabled(enabled: bool) -> None:
    """Switch all reuse on/off (off = the plain per-year computation)."""
    global _enabled
    _enabled = enabled
    clear_lifetime_cache()


def is_enabled() -> bool:
    return _enabled


# --- 1 + 2: within one simulate_lifetime call ----------------------------------


class YearReuse:
    """Per-call memo for the lifetime year loop (not shared between calls)."""

    def __init__(self) -> None:
        self._clipped: dict[tuple, tuple[Any, tuple[list, list]]] = {}
        self._idle: dict[tuple, Any] = {}

    def clipped(self, ctx, battery) -> tuple[list, list] | None:
        """(PV surplus, residual load) clipped to the power caps, as lists."""
        if not _enabled:
            return None
        key = (id(ctx), battery.power_step_kwh, battery.discharge_step_kwh)
        entry = self._clipped.get(key)
        if entry is None or entry[0] is not ctx:  # entry keeps ctx alive: ids stay unique
            lists = (
                np.minimum(ctx.pvs, battery.power_step_kwh).tolist(),
                np.minimum(ctx.res, battery.discharge_step_kwh).tolist(),
            )
            entry = (ctx, lists)
            self._clipped[key] = entry
        return entry[1]

    def account(self, trace, key: tuple, compute: Callable[[], Any]):
        """compute(), or the stored result of an idle year with the same key.

        `key` must identify the dispatch context and the price set (strategy,
        price shift, plan id); with an empty trace nothing else enters the
        year's result.
        """
        if not _enabled or len(trace.t) != 0:
            return compute()
        run = self._idle.get(key)
        if run is None:
            run = compute()
            self._idle[key] = run
        return run


# --- 3: across requests ----------------------------------------------------------


def lifetime_key(request, token: tuple) -> str:
    """Canonical key from every request field that can affect simulate_lifetime."""
    data = key_dump(request)  # eloverblik hook: series digest instead of the values
    for section, fields in ECONOMIC_ONLY_FIELDS.items():
        part = data.get(section)
        if isinstance(part, dict):
            for name in fields:
                part.pop(name, None)
    return json.dumps([data, repr(token)], sort_keys=True, separators=(",", ":"))


def _copy_aging(path):
    return dataclasses.replace(path, soh=list(path.soh), efc=list(path.efc))


def _copy_raw(raw):
    """Fresh containers so callers can never alter the cached entry
    (LifetimeRaw of A/B′, or OptimalLifetime of strategy C)."""
    if not hasattr(raw, "no_pv_years"):  # optimal_lifetime.OptimalLifetime
        return dataclasses.replace(
            raw,
            years=[dataclasses.replace(r) for r in raw.years],
            exact_years=list(raw.exact_years),
            aging=_copy_aging(raw.aging),
        )
    return dataclasses.replace(
        raw,
        years={name: [dataclasses.replace(r) for r in runs] for name, runs in raw.years.items()},
        no_pv_years=list(raw.no_pv_years),
        aging={name: _copy_aging(p) for name, p in raw.aging.items()},
    )


class LifetimeCache:
    """Thread-safe LRU of lifetime simulations with single-flight misses."""

    def __init__(self, maxsize: int) -> None:
        self.maxsize = maxsize
        self._data: OrderedDict[str, LifetimeRaw] = OrderedDict()
        self._inflight: dict[str, threading.Event] = {}
        self._lock = threading.Lock()
        self.hits = 0
        self.misses = 0

    def get_or_compute(self, key: str, compute: Callable[[], LifetimeRaw]) -> LifetimeRaw:
        while True:
            with self._lock:
                raw = self._data.get(key)
                if raw is not None:
                    self._data.move_to_end(key)
                    self.hits += 1
                    return _copy_raw(raw)
                event = self._inflight.get(key)
                if event is None:  # this thread computes; others wait for it
                    event = self._inflight[key] = threading.Event()
                    self.misses += 1
                    break
            event.wait()  # then re-check (an error leaves no entry: we compute)
        try:
            raw = compute()
            with self._lock:
                self._data[key] = _copy_raw(raw)
                self._data.move_to_end(key)
                while len(self._data) > self.maxsize:
                    self._data.popitem(last=False)
            return raw
        finally:
            with self._lock:
                self._inflight.pop(key, None)
            event.set()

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
                "hits": self.hits,
                "misses": self.misses,
            }


def _size_from_env() -> int:
    raw = os.environ.get(SIZE_ENV, "").strip()
    try:
        return max(0, int(raw)) if raw else DEFAULT_SIZE
    except ValueError:
        return DEFAULT_SIZE


_cache: LifetimeCache | None = None
_cache_lock = threading.Lock()


def get_lifetime_cache() -> LifetimeCache:
    global _cache
    with _cache_lock:
        if _cache is None:
            _cache = LifetimeCache(_size_from_env())
        return _cache


def clear_lifetime_cache(reset: bool = False) -> None:
    """Drop cached lifetime simulations (reset=True also re-reads the env)."""
    global _cache
    with _cache_lock:
        if reset:
            _cache = None
        elif _cache is not None:
            _cache.clear()


def cached_lifetime(request, options, compute: Callable) -> LifetimeRaw:
    """compute(request, options), reused across requests with equal physics.

    Only plain requests are cached (options=None); advanced-mode runs carry
    EngineOptions and always compute.
    """
    cache = get_lifetime_cache()
    if options is not None or not _enabled or cache.maxsize <= 0:
        return compute(request, options)
    from .simulate import _reference_token  # lazy: simulate imports this module

    key = lifetime_key(request, _reference_token(request.site.price_area))
    return cache.get_or_compute(key, lambda: compute(request, options))


def cached_optimal(request, options, compute: Callable):
    """compute(request, options) for strategy C (optimal_lifetime.py), reused
    across requests with equal physics like `cached_lifetime` (same key, own
    namespace; same size limit). Plain requests only."""
    cache = get_lifetime_cache()
    if options is not None or not _enabled or cache.maxsize <= 0:
        return compute(request, options)
    from .simulate import _reference_token  # lazy: simulate imports this module

    key = "optimal:" + lifetime_key(request, _reference_token(request.site.price_area))
    return cache.get_or_compute(key, lambda: compute(request, options))
