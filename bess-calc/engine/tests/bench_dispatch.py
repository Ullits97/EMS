"""Dispatch benchmark: year-1 savings of strategy A vs B (unscaled).

Runs the 3 golden cases plus 20 seeded configs spanning both tax scenarios,
with/without PV, all consumption profiles and both price areas, and times a
full lifetime simulation of each golden case.

Usage (from bess-calc/):
    PYTHONPATH=engine/src python engine/tests/bench_dispatch.py
    PYTHONPATH=engine/src python engine/tests/bench_dispatch.py --save out.json
    PYTHONPATH=engine/src python engine/tests/bench_dispatch.py --baseline out.json

`--baseline` prints the B column of a saved run next to the current one.
Not collected by pytest (no test_ prefix).
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from golden_cases import GOLDEN_CASES

from besscalc.models import (
    BatterySpec,
    ConsumptionSpec,
    PVSpec,
    ScenarioConfig,
    SimulationRequest,
    SiteSpec,
)
from besscalc.simulate import simulate_lifetime

PROFILES = ["base", "base_ev", "base_hp", "base_ev_hp"]
TAXES = ["low_2026_27", "normalized_post_2027"]
SEED = 2026
N_SEEDED = 20


def seeded_configs() -> dict[str, SimulationRequest]:
    rng = random.Random(SEED)
    out: dict[str, SimulationRequest] = {}
    for i in range(N_SEEDED):
        tax = TAXES[i % 2]
        with_pv = (i // 2) % 2 == 1
        profile = PROFILES[(i // 4) % 4]
        area = ["DK1", "DK2"][(i + i // 8) % 2]
        cap = rng.choice([5.0, 7.5, 10.0, 13.5, 15.0, 20.0])
        battery = BatterySpec(
            name=f"bench{i}",
            capacity_kwh=cap,
            power_kw=round(min(cap / 2.0, rng.uniform(3.0, 10.0)), 1),
            roundtrip_efficiency=round(rng.uniform(0.85, 0.95), 3),
            depth_of_discharge=round(rng.uniform(0.8, 1.0), 2),
            lifetime_years=1,
            price_dkk_installed=50000.0,
        )
        pv = (
            PVSpec(kwp=round(rng.uniform(3.0, 10.0), 1), orientation=rng.choice(["S", "SE_SW", "E_W"]))
            if with_pv
            else None
        )
        annual = round(rng.uniform(3000, 12000), -2)
        name = f"s{i:02d}_{area}_{tax[:3]}_{'pv' if pv else 'nopv'}_{profile}_{cap:g}kWh"
        out[name] = SimulationRequest(
            battery=battery,
            pv=pv,
            consumption=ConsumptionSpec(annual_kwh=annual, profile=profile),
            site=SiteSpec(price_area=area, dso=rng.choice(["n1", "radius", "cerius"])),
            scenario=ScenarioConfig(tax_scenario=tax),
        )
    return out


def all_configs() -> dict[str, SimulationRequest]:
    configs = {f"golden_{k}": f() for k, f in GOLDEN_CASES.items()}
    configs.update(seeded_configs())
    return configs


def year1_savings(request: SimulationRequest) -> tuple[float, float]:
    one_year = request.model_copy(
        update={"battery": request.battery.model_copy(update={"lifetime_years": 1})}
    )
    raw = simulate_lifetime(one_year)
    return (
        raw.years["self_consumption"][0].savings_total_dkk,
        raw.years["price_optimized"][0].savings_total_dkk,
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--save", type=Path)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--skip-timing", action="store_true")
    args = parser.parse_args()
    base = json.loads(args.baseline.read_text()) if args.baseline else None

    results: dict[str, dict[str, float]] = {}
    header = f"{'config':<44} {'A':>8} {'B':>8} {'B-A':>8}"
    if base:
        header += f" {'B_base':>8} {'dB':>8}"
    print(header)
    tot_a = tot_b = tot_base = 0.0
    worst = 0.0
    for name, req in all_configs().items():
        a, b = year1_savings(req)
        results[name] = {"A": round(a, 2), "B": round(b, 2)}
        tot_a += a
        tot_b += b
        worst = min(worst, b - a)
        line = f"{name:<44} {a:8.0f} {b:8.0f} {b - a:8.0f}"
        if base and name in base:
            bb = base[name]["B"]
            tot_base += bb
            line += f" {bb:8.0f} {b - bb:8.0f}"
        print(line)
    footer = f"{'TOTAL':<44} {tot_a:8.0f} {tot_b:8.0f} {tot_b - tot_a:8.0f}"
    if base:
        footer += f" {tot_base:8.0f} {tot_b - tot_base:8.0f}"
    print(footer)
    print(f"worst B-A: {worst:.0f} DKK")

    for name, factory in {} if args.skip_timing else GOLDEN_CASES.items():
        t0 = time.perf_counter()
        simulate_lifetime(factory())
        print(f"lifetime runtime {name}: {time.perf_counter() - t0:.2f} s")

    if args.save:
        args.save.write_text(json.dumps(results, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
