"""Opt-in simulation gate (api/simgate.py): bounded concurrency, load
shedding and single-flight, without changing any result."""

import threading
import time

import pytest
from fastapi.testclient import TestClient

from api.main import EXAMPLE_REQUEST, create_app
from api.settings import Settings
from api.simgate import GateBusy, GateSettings, SimulationGate


def _gate(**kw) -> SimulationGate:
    return SimulationGate(GateSettings(**{"concurrency": 1, "max_waiting": 8, "wait_timeout_s": 5.0, **kw}))


def test_disabled_by_default(monkeypatch):
    for name in ("BESSCALC_SIM_CONCURRENCY", "BESSCALC_SIM_MAX_WAITING", "BESSCALC_SIM_WAIT_TIMEOUT_S"):
        monkeypatch.delenv(name, raising=False)
    gate = SimulationGate(GateSettings.from_env())
    assert not gate.enabled
    assert gate.run("k", lambda: 42, lambda: None) == 42
    assert create_app(Settings()).state.sim_gate.enabled is False


def test_from_env(monkeypatch):
    monkeypatch.setenv("BESSCALC_SIM_CONCURRENCY", "2")
    monkeypatch.setenv("BESSCALC_SIM_MAX_WAITING", "3")
    monkeypatch.setenv("BESSCALC_SIM_WAIT_TIMEOUT_S", "7")
    assert GateSettings.from_env() == GateSettings(concurrency=2, max_waiting=3, wait_timeout_s=7.0)
    monkeypatch.setenv("BESSCALC_SIM_CONCURRENCY", "x")
    with pytest.raises(ValueError):
        GateSettings.from_env()


def test_bounds_concurrency():
    gate = _gate(concurrency=2)
    active, peak, lock = [0], [0], threading.Lock()

    def work():
        with lock:
            active[0] += 1
            peak[0] = max(peak[0], active[0])
        time.sleep(0.05)
        with lock:
            active[0] -= 1
        return 1

    threads = [threading.Thread(target=gate.run, args=(f"k{i}", work, lambda: None)) for i in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert peak[0] == 2


def test_sheds_when_queue_full():
    gate = _gate(concurrency=1, max_waiting=1)
    release = threading.Event()
    started = threading.Event()

    def slow():
        started.set()
        release.wait(5)
        return "slow"

    leader = threading.Thread(target=gate.run, args=("a", slow, lambda: None))
    leader.start()
    started.wait(5)
    waiter = threading.Thread(target=gate.run, args=("b", lambda: "b", lambda: None))
    waiter.start()
    deadline = time.monotonic() + 5
    while gate.stats()["waiting"] < 1 and time.monotonic() < deadline:
        time.sleep(0.01)
    with pytest.raises(GateBusy):
        gate.run("c", lambda: "c", lambda: None)
    release.set()
    leader.join()
    waiter.join()
    assert gate.stats()["shed"] == 1


def test_wait_timeout_raises_busy():
    gate = _gate(concurrency=1, wait_timeout_s=0.05)
    release = threading.Event()
    started = threading.Event()

    def slow():
        started.set()
        release.wait(5)

    t = threading.Thread(target=gate.run, args=("a", slow, lambda: None))
    t.start()
    started.wait(5)
    with pytest.raises(GateBusy):
        gate.run("b", lambda: None, lambda: None)
    release.set()
    t.join()


def test_single_flight_computes_once():
    gate = _gate(concurrency=4)
    calls, store = [0], {}
    started = threading.Event()

    def compute():
        calls[0] += 1
        started.set()
        time.sleep(0.1)
        store["k"] = "result"
        return "result"

    results = []
    leader = threading.Thread(target=lambda: results.append(gate.run("k", compute, lambda: store.get("k"))))
    leader.start()
    started.wait(5)
    followers = [
        threading.Thread(target=lambda: results.append(gate.run("k", compute, lambda: store.get("k"))))
        for _ in range(3)
    ]
    for t in followers:
        t.start()
    for t in [leader, *followers]:
        t.join()
    assert calls[0] == 1
    assert results == ["result"] * 4
    assert gate.stats()["deduped"] == 3


def test_follower_recomputes_if_leader_failed():
    gate = _gate(concurrency=2)
    started, release = threading.Event(), threading.Event()

    def failing():
        started.set()
        release.wait(5)
        raise RuntimeError("boom")

    errors = []

    def lead():
        try:
            gate.run("k", failing, lambda: None)
        except RuntimeError as exc:
            errors.append(exc)

    t = threading.Thread(target=lead)
    t.start()
    started.wait(5)
    out = []
    f = threading.Thread(target=lambda: out.append(gate.run("k", lambda: "ok", lambda: None)))
    f.start()
    time.sleep(0.05)
    release.set()
    t.join()
    f.join()
    assert errors and out == ["ok"]


def test_nested_run_reuses_slot():
    gate = _gate(concurrency=1)
    assert gate.run("outer", lambda: gate.run("inner", lambda: "x", lambda: None), lambda: None) == "x"


def _client_with_gate(**kw) -> TestClient:
    app = create_app(Settings())
    app.state.sim_gate = _gate(**kw)
    return TestClient(app)


def test_api_results_identical_with_gate():
    body = {"tenant_id": "demo", "request": EXAMPLE_REQUEST}
    plain = TestClient(create_app(Settings())).post("/api/v1/simulate", json=body)
    gated_client = _client_with_gate(concurrency=1)
    gated = gated_client.post("/api/v1/simulate", json=body)
    assert plain.status_code == gated.status_code == 200
    assert plain.content == gated.content
    assert gated.headers["X-Cache"] == "MISS"
    again = gated_client.post("/api/v1/simulate", json=body)
    assert again.headers["X-Cache"] == "HIT" and again.content == plain.content


def test_api_returns_503_when_busy(monkeypatch):
    client = _client_with_gate()

    def busy(*args, **kwargs):
        raise GateBusy(retry_after_s=5.0)

    monkeypatch.setattr(client.app.state.sim_gate, "run", busy)
    resp = client.post("/api/v1/simulate", json={"tenant_id": "demo", "request": EXAMPLE_REQUEST})
    assert resp.status_code == 503
    assert resp.headers["Retry-After"] == "5"
    assert resp.json()["error"]["code"] == "busy"
