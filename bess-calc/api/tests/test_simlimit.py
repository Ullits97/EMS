"""Optional simulation concurrency limit (api/simlimit.py), off by default."""

import sys
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from api import main, simcache, simlimit  # noqa: E402
from api.tests.test_api import VALID_BODY  # noqa: E402

client = TestClient(main.app)


@pytest.fixture(autouse=True)
def _reset(monkeypatch):
    monkeypatch.delenv(simlimit.ENV, raising=False)
    simlimit.reset()
    simcache.set_cache(None)
    yield
    simlimit.reset()
    simcache.set_cache(None)


def test_unlimited_by_default():
    assert simlimit.get_slots() is None


@pytest.mark.parametrize("raw", ["0", "", "abc", "-3"])
def test_zero_or_invalid_means_unlimited(monkeypatch, raw):
    monkeypatch.setenv(simlimit.ENV, raw)
    simlimit.reset()
    assert simlimit.get_slots() is None


def test_limit_caps_concurrent_computations(monkeypatch):
    monkeypatch.setenv(simlimit.ENV, "1")
    simlimit.reset()
    active = []
    peak = []
    guard = threading.Lock()

    def slow(arg):
        with guard:
            active.append(arg)
            peak.append(len(active))
        time.sleep(0.02)
        with guard:
            active.remove(arg)
        return arg

    run = simlimit.limited(slow)
    threads = [threading.Thread(target=run, args=(i,)) for i in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert max(peak) == 1


def test_limited_response_is_byte_identical(monkeypatch):
    monkeypatch.setenv(simcache.SIZE_ENV, "0")
    unlimited = client.post("/api/v1/simulate", json=VALID_BODY)
    monkeypatch.setenv(simlimit.ENV, "1")
    simlimit.reset()
    simcache.set_cache(None)
    limited = client.post("/api/v1/simulate", json=VALID_BODY)
    assert unlimited.status_code == limited.status_code == 200
    assert limited.content == unlimited.content


def test_result_cache_hits_do_not_wait_for_a_slot(monkeypatch):
    monkeypatch.setenv(simlimit.ENV, "1")
    simlimit.reset()
    assert client.post("/api/v1/simulate", json=VALID_BODY).status_code == 200  # fill cache
    slots = simlimit.get_slots()
    assert slots.acquire(timeout=1)  # occupy the only slot
    try:
        result = []
        worker = threading.Thread(
            target=lambda: result.append(client.post("/api/v1/simulate", json=VALID_BODY))
        )
        worker.start()
        worker.join(timeout=10)
        assert not worker.is_alive()
        assert result[0].status_code == 200
    finally:
        slots.release()
