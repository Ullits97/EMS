"""Simulation result cache (api/simcache.py), on by default."""

import copy
import os
import sys
import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from besscalc.models import SimulationRequest  # noqa: E402

from api import main, simcache  # noqa: E402
from api.tests.test_api import VALID_BODY  # noqa: E402

client = TestClient(main.app)


@pytest.fixture(autouse=True)
def _reset_cache():
    simcache.set_cache(None)
    yield
    simcache.set_cache(None)


@pytest.fixture
def counted(monkeypatch):
    """Count real engine runs behind the API."""
    calls = []
    real = main.run_simulation

    def wrapped(request):
        calls.append(request)
        return real(request)

    monkeypatch.setattr(main, "run_simulation", wrapped)
    return calls


def _variant(**battery) -> dict:
    req = copy.deepcopy(VALID_BODY["request"])
    req["battery"].update(battery)
    return req


# --- behaviour through the API ----------------------------------------------------


def test_on_by_default(monkeypatch, counted):
    monkeypatch.delenv(simcache.SIZE_ENV, raising=False)
    monkeypatch.delenv(simcache.TTL_ENV, raising=False)
    client.post("/api/v1/simulate", json=VALID_BODY)
    client.post("/api/v1/simulate", json=VALID_BODY)
    assert len(counted) == 1  # second identical call served from the cache
    stats = simcache.get_cache().stats()
    assert (stats["maxsize"], stats["ttl_s"]) == (512, simcache.DEFAULT_TTL_S)
    assert (stats["hits"], stats["misses"], stats["size"]) == (1, 1, 1)


def test_disabled_with_zero_size(monkeypatch, counted):
    monkeypatch.setenv(simcache.SIZE_ENV, "0")
    client.post("/api/v1/simulate", json=VALID_BODY)
    client.post("/api/v1/simulate", json=VALID_BODY)
    assert len(counted) == 2
    assert simcache.get_cache().stats()["size"] == 0


def test_miss_and_hit_are_byte_identical_to_uncached(monkeypatch, counted):
    monkeypatch.setenv(simcache.SIZE_ENV, "0")
    uncached = client.post("/api/v1/simulate", json=VALID_BODY)
    assert uncached.status_code == 200

    monkeypatch.setenv(simcache.SIZE_ENV, "16")
    simcache.set_cache(None)
    miss = client.post("/api/v1/simulate", json=VALID_BODY)
    hit = client.post("/api/v1/simulate", json=VALID_BODY)

    assert len(counted) == 2  # uncached + miss; the hit never ran the engine
    for resp in (miss, hit):
        assert resp.status_code == 200
        assert resp.content == uncached.content
        assert dict(resp.headers) == dict(uncached.headers)
    stats = simcache.get_cache().stats()
    assert (stats["hits"], stats["misses"], stats["size"]) == (1, 1, 1)


def test_different_request_is_a_miss(counted):
    simcache.set_cache(simcache.SimulationCache(maxsize=16))
    client.post("/api/v1/simulate", json=VALID_BODY)
    other = {"tenant_id": "demo", "request": _variant(capacity_kwh=11)}
    client.post("/api/v1/simulate", json=other)
    assert len(counted) == 2


def test_errors_are_not_cached(monkeypatch):
    simcache.set_cache(simcache.SimulationCache(maxsize=16))
    from besscalc.data import DataError

    def boom(request):
        raise DataError("missing data")

    monkeypatch.setattr(main, "run_simulation", boom)
    assert client.post("/api/v1/simulate", json=VALID_BODY).status_code == 503
    assert simcache.get_cache().stats()["size"] == 0
    # unknown tenant still 404s before the cache is consulted
    ghost = client.post("/api/v1/simulate", json={**VALID_BODY, "tenant_id": "ghost"})
    assert ghost.status_code == 404


# --- key ----------------------------------------------------------------------------


def test_key_uses_normalized_request():
    explicit_defaults = copy.deepcopy(VALID_BODY["request"])
    explicit_defaults["scenario"]["discount_rate"] = 0.04
    a = SimulationRequest.model_validate(VALID_BODY["request"])
    b = SimulationRequest.model_validate(explicit_defaults)
    reordered = SimulationRequest.model_validate(dict(reversed(list(VALID_BODY["request"].items()))))
    key = simcache.cache_key
    assert key("demo", a, "fp") == key("demo", b, "fp") == key("demo", reordered, "fp")
    c = SimulationRequest.model_validate(_variant(capacity_kwh=11))
    assert key("demo", a, "fp") != key("demo", c, "fp")
    assert key("demo", a, "fp") != key("demo", a, "other-fp")
    assert key("demo", a, "fp") != key("other", a, "fp")


def test_key_distinguishes_optimal_dispatch_flag():
    """Unset (auto), true and false give different results, so different keys."""
    keys = set()
    for flag in (None, True, False):
        body = copy.deepcopy(VALID_BODY["request"])
        if flag is not None:
            body["scenario"]["optimal_dispatch"] = flag
        keys.add(simcache.cache_key("demo", SimulationRequest.model_validate(body), "fp"))
    assert len(keys) == 3


def test_key_includes_engine_version(monkeypatch):
    req = SimulationRequest.model_validate(VALID_BODY["request"])
    before = simcache.cache_key("demo", req, "fp")
    monkeypatch.setattr(simcache, "ENGINE_VERSION", "9.9.9")
    assert simcache.cache_key("demo", req, "fp") != before


def test_data_fingerprint_changes_when_data_changes(tmp_path, monkeypatch):
    data = tmp_path / "ref"
    data.mkdir()
    (data / "meta.json").write_text("{}", encoding="utf-8")
    monkeypatch.setenv("BESSCALC_DATA_DIR", str(data))
    fp1 = simcache.data_fingerprint()
    assert simcache.data_fingerprint() == fp1
    (data / "meta.json").write_text('{"synthetic": false}', encoding="utf-8")
    os.utime(data / "meta.json", ns=(1, 1))
    assert simcache.data_fingerprint() != fp1
    monkeypatch.setenv("BESSCALC_DATA_DIR", str(tmp_path / "missing"))
    assert simcache.data_fingerprint() != fp1


# --- limits / thread safety ---------------------------------------------------------


def test_lru_eviction_and_disable():
    cache = simcache.SimulationCache(maxsize=2)
    cache.put("a", 1)
    cache.put("b", 2)
    assert cache.get("a") == 1
    cache.put("c", 3)
    assert cache.get("b") is None
    assert cache.get("a") == 1 and cache.get("c") == 3
    off = simcache.SimulationCache(maxsize=0)
    off.put("a", 1)
    assert off.get("a") is None and not off.enabled
    cache.clear()
    assert cache.stats()["size"] == 0 and cache.stats()["hits"] == 0


def test_ttl_expiry():
    now = [0.0]
    cache = simcache.SimulationCache(maxsize=4, ttl_s=10, clock=lambda: now[0])
    cache.put("a", 1)
    now[0] = 10.0
    assert cache.get("a") == 1
    now[0] = 10.5
    assert cache.get("a") is None
    assert cache.stats()["size"] == 0
    forever = simcache.SimulationCache(maxsize=4, ttl_s=0, clock=lambda: now[0])
    forever.put("a", 1)
    now[0] = 1e9
    assert forever.get("a") == 1


def test_env_config(monkeypatch):
    monkeypatch.setenv(simcache.SIZE_ENV, "7")
    monkeypatch.setenv(simcache.TTL_ENV, "60")
    c = simcache.cache_from_env()
    assert (c.maxsize, c.ttl_s) == (7, 60)
    monkeypatch.setenv(simcache.SIZE_ENV, "nonsense")
    monkeypatch.delenv(simcache.TTL_ENV)
    c = simcache.cache_from_env()
    assert (c.maxsize, c.ttl_s, c.enabled) == (512, simcache.DEFAULT_TTL_S, True)
    monkeypatch.delenv(simcache.SIZE_ENV)
    assert simcache.cache_from_env().maxsize == simcache.DEFAULT_SIZE == 512
    monkeypatch.setenv(simcache.SIZE_ENV, "0")
    assert not simcache.cache_from_env().enabled


def test_concurrent_access_respects_maxsize():
    cache = simcache.SimulationCache(maxsize=50)
    errors = []

    def worker(n):
        try:
            for i in range(500):
                key = f"{n}-{i % 80}"
                cache.put(key, i)
                cache.get(key)
                cache.get(f"{(n + 1) % 8}-{i % 80}")
        except Exception as exc:  # pragma: no cover
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(n,)) for n in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors
    stats = cache.stats()
    assert stats["size"] <= 50
    assert stats["hits"] + stats["misses"] == 8 * 500 * 2
