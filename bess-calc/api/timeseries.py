"""POST /api/v1/simulate/timeseries — year-1 operation series, opt-in.

Same request body as /api/v1/simulate (plus an optional `strategies` filter);
returns the compact payload of `besscalc.timeseries.year1_timeseries`
(delta-encoded integers, ~1.9 MB JSON / ~0.3 MB gzip for three strategies).
The regular /simulate response is untouched.

Work is reused, never repeated: the engine takes year 1's dispatch traces
from the lifetime run that /simulate already did (`timeseries_store`), and
this module keeps the encoded, gzip-compressed bodies in a small LRU so a
repeated request is served from memory. Env vars (read on first use):

    BESSCALC_TIMESERIES_CACHE_SIZE  cached response bodies (default 8; 0 = off)

The body is sent gzip-compressed when the client accepts it (all browsers).
"""

from __future__ import annotations

import gzip
import json
import os
import threading
from collections import OrderedDict
from collections.abc import Callable

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

from besscalc.data import DataError
from besscalc.models import SimulationRequest
from besscalc.timeseries import year1_timeseries

from .installer import MSG_TOKEN_REQUIRED, _cfg, token_valid
from .simcache import cache_key, data_fingerprint
from .simlimit import limited

SIZE_ENV = "BESSCALC_TIMESERIES_CACHE_SIZE"
DEFAULT_SIZE = 8
PATH = "/api/v1/simulate/timeseries"


class ApiTimeseriesRequest(BaseModel):
    tenant_id: str = Field(default="demo", min_length=1, max_length=64)
    request: SimulationRequest
    strategies: list[str] | None = Field(
        default=None,
        max_length=3,
        description="Limit to these strategies (self_consumption, price_optimized, optimal); "
        "omitted = every strategy /simulate computes for the request",
    )


class _BodyCache:
    """Thread-safe LRU of gzip-compressed response bodies."""

    def __init__(self) -> None:
        self._data: OrderedDict[str, bytes] = OrderedDict()
        self._lock = threading.Lock()
        self.maxsize: int | None = None

    def size(self) -> int:
        if self.maxsize is None:
            raw = os.environ.get(SIZE_ENV, "").strip()
            try:
                self.maxsize = max(0, int(raw)) if raw else DEFAULT_SIZE
            except ValueError:
                self.maxsize = DEFAULT_SIZE
        return self.maxsize

    def get(self, key: str) -> bytes | None:
        with self._lock:
            body = self._data.get(key)
            if body is not None:
                self._data.move_to_end(key)
            return body

    def put(self, key: str, body: bytes) -> None:
        if self.size() <= 0:
            return
        with self._lock:
            self._data[key] = body
            self._data.move_to_end(key)
            while len(self._data) > self.size():
                self._data.popitem(last=False)

    def clear(self, reset: bool = False) -> None:
        with self._lock:
            self._data.clear()
            if reset:
                self.maxsize = None


body_cache = _BodyCache()


def _compute(args: tuple[SimulationRequest, list[str] | None]) -> bytes:
    request, strategies = args
    payload = year1_timeseries(request, strategies)
    raw = json.dumps(payload, separators=(",", ":")).encode()
    return gzip.compress(raw, compresslevel=6, mtime=0)


def install_timeseries(app: FastAPI, load_tenant_raw: Callable[[str], dict]) -> None:
    """Register the endpoint; `load_tenant_raw` raises 404 for unknown tenants.

    Requests with an `advanced` block need a valid installer token, exactly
    like /api/v1/simulate (api/installer.py)."""

    @app.post(PATH, summary="Year-1 operation time series (15-min, compact)")
    def simulate_timeseries(
        body: ApiTimeseriesRequest,
        accept_encoding: str | None = Header(default=None),
        x_installer_token: str | None = Header(default=None),
    ) -> Response:
        raw_tenant = load_tenant_raw(body.tenant_id)  # 404 on unknown tenant
        if body.request.advanced is not None and not (
            _cfg(raw_tenant).get("enabled") and token_valid(x_installer_token, body.tenant_id)
        ):
            raise HTTPException(status_code=403, detail=MSG_TOKEN_REQUIRED)
        strategies = sorted(set(body.strategies)) if body.strategies is not None else None
        key = cache_key(
            body.tenant_id + "|ts|" + json.dumps(strategies), body.request, data_fingerprint()
        )
        gz = body_cache.get(key)
        if gz is None:
            try:
                gz = limited(_compute)((body.request, strategies))
            except DataError as exc:
                raise HTTPException(status_code=503, detail=str(exc)) from exc
            body_cache.put(key, gz)
        headers = {"Vary": "Accept-Encoding"}
        if accept_encoding and "gzip" in accept_encoding.lower():
            headers["Content-Encoding"] = "gzip"
            return Response(gz, media_type="application/json", headers=headers)
        return Response(gzip.decompress(gz), media_type="application/json", headers=headers)
