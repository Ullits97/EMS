"""Lightweight engine benchmark: wall time of `run_simulation` per golden case.

Usage (from bess-calc/):  PYTHONPATH=engine/src python engine/bench.py [--repeat N]

Reports the minimum and median of N timed runs per case (min is the most
robust figure on a shared/loaded machine), plus a cold first call that
includes reference-data loading, and a "recommend" sweep that simulates the
golden PV case for several battery packages as the widget's "anbefal" mode does.
"""

from __future__ import annotations

import argparse
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "tests"))

from golden_cases import GOLDEN_CASES

from besscalc.economics import run_simulation


def _time(fn) -> float:
    t0 = time.perf_counter()
    fn()
    return time.perf_counter() - t0


def _recommend_sweep() -> None:
    base = GOLDEN_CASES["b_pv_battery_dk1_n1"]()
    for cap, power in ((5.0, 3.0), (7.5, 4.0), (10.0, 5.0), (15.0, 7.5), (20.0, 10.0)):
        battery = base.battery.model_copy(update={"capacity_kwh": cap, "power_kw": power})
        run_simulation(base.model_copy(update={"battery": battery}))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repeat", type=int, default=5)
    args = parser.parse_args()

    first = next(iter(GOLDEN_CASES.values()))
    print(f"cold first call (incl. data loading): {_time(lambda: run_simulation(first())):.3f} s")
    print(f"{'case':<28} {'min [s]':>8} {'median [s]':>11}")
    jobs = {name: (lambda f=factory: run_simulation(f())) for name, factory in GOLDEN_CASES.items()}
    jobs["recommend_sweep_5_packages"] = _recommend_sweep
    for name, job in jobs.items():
        times = [_time(job) for _ in range(args.repeat)]
        print(f"{name:<28} {min(times):>8.3f} {statistics.median(times):>11.3f}")


if __name__ == "__main__":
    main()
