"""In-memory sliding-window rate limiter keyed by (bucket, client IP).

Per-process only: with several uvicorn workers each worker keeps its own
counters, so the effective limit is `limit × workers`. Good enough as a
first line of abuse resistance; put a shared limiter (reverse proxy, Redis)
in front for real deployments.
"""

from __future__ import annotations

import math
import threading
import time
from collections import deque

from .settings import RateLimit

_MAX_TRACKED_KEYS = 50_000


class RateLimiter:
    def __init__(self, clock=time.monotonic) -> None:
        self._clock = clock
        self._hits: dict[tuple[str, str], deque[float]] = {}
        self._lock = threading.Lock()

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()

    def hit(self, bucket: str, client: str, rule: RateLimit, cost: int = 1) -> float | None:
        """Record `cost` units; return None if allowed, else seconds until retry."""
        if rule.limit <= 0:
            return None
        now = self._clock()
        cutoff = now - rule.window_s
        key = (bucket, client)
        with self._lock:
            window = self._hits.get(key)
            if window is None:
                if len(self._hits) >= _MAX_TRACKED_KEYS:
                    self._evict(cutoff)
                window = self._hits[key] = deque()
            while window and window[0] <= cutoff:
                window.popleft()
            if len(window) + cost > rule.limit:
                if cost > rule.limit or not window:
                    return float(rule.window_s)
                idx = min(len(window) - 1, len(window) + cost - rule.limit - 1)
                return max(window[idx] - cutoff, 0.001)
            window.extend([now] * cost)
            return None

    def blocked(self, bucket: str, client: str, rule: RateLimit) -> float | None:
        """Like hit() but records nothing: retry seconds if the quota is used up."""
        if rule.limit <= 0:
            return None
        cutoff = self._clock() - rule.window_s
        with self._lock:
            window = self._hits.get((bucket, client))
            if not window:
                return None
            while window and window[0] <= cutoff:
                window.popleft()
            if len(window) < rule.limit:
                return None
            return max(window[len(window) - rule.limit] - cutoff, 0.001)

    def _evict(self, cutoff: float) -> None:
        stale = [k for k, w in self._hits.items() if not w or w[-1] <= cutoff]
        for k in stale:
            del self._hits[k]
        if len(self._hits) >= _MAX_TRACKED_KEYS:
            self._hits.clear()


def retry_after_header(seconds: float) -> str:
    return str(max(1, math.ceil(seconds)))
