"""tools/loadtest.py: generated requests are valid API input and the
summary maths is right (the network part is exercised manually)."""

import random
import sys
from pathlib import Path

from besscalc.models import SimulationRequest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))

import loadtest  # noqa: E402

from api.tenant_config import load_tenant_config  # noqa: E402


def test_generated_requests_validate():
    rng = random.Random(3)
    cfg = load_tenant_config("demo")
    for _ in range(200):
        inputs = loadtest.make_inputs(rng, unique=rng.random() < 0.5)
        battery = rng.choice(cfg.products).model_dump(mode="json")
        req = loadtest.build_request(inputs, battery, rng.choice([None, 6.0]))
        SimulationRequest.model_validate(req)


def test_rounded_inputs_repeat():
    rng = random.Random(1)
    rounded = {loadtest.make_inputs(rng, unique=False)["consumption"]["annual_kwh"] for _ in range(200)}
    assert all(v % 500 == 0 for v in rounded) and len(rounded) < 40


def test_percentiles_and_summary():
    assert loadtest.pct([1, 2, 3, 4, 5], 0.5) == 3
    assert loadtest.pct([1, 2, 3, 4, 5], 0.95) == 5
    stats = loadtest.Stats()
    stats.record("simulate", 0.5, 200, "MISS")
    stats.record("simulate", 0.1, 200, "HIT")
    stats.record("simulate", 1.0, 503, None)
    summary = loadtest.summarize(stats, elapsed=2.0, peak_rss={})
    assert summary["cache_hit_rate"] == 0.5
    assert summary["endpoints"]["simulate"]["ok"] == 2
    assert summary["endpoints"]["simulate"]["errors"] == {"503": 1}
    assert summary["throughput_rps"] == 1.0
