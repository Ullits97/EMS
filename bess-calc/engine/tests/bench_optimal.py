"""Benchmark strategy C (optimal) against A and B — not a pytest module.

    cd bess-calc
    PYTHONPATH=engine/src python engine/tests/bench_optimal.py [--alt-b PATH] [--json OUT]

Cases: the 3 golden cases + 10 seeded random configs. Per case: year-1
savings of A, B (unscaled), C-realistic, C-perfect, the share of the
perfect-foresight gain over A that C-realistic captures, year-1 full
equivalent cycles, and lifetime NPV (headline) for A, B, C.

``--alt-b PATH`` points at another checkout's ``engine/src`` (e.g. the
claude/improve-dispatch branch extracted with git archive); its strategy B
year-1 savings are added as column ``B'`` (computed in a subprocess so the
two engines never share a module namespace).
"""

from __future__ import annotations

import argparse
import json
import random
import subprocess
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
from besscalc.optimal_economics import run_simulation_optimal

SEED = 777
N_RANDOM = 10


def random_request(rng: random.Random) -> SimulationRequest:
    cap = rng.choice([5.0, 7.5, 10.0, 12.5, 15.0, 20.0])
    pv = None
    if rng.random() < 0.7:
        pv = PVSpec(
            kwp=rng.choice([4.0, 6.0, 8.0, 10.0]), orientation=rng.choice(["S", "SE_SW", "E_W"])
        )
    return SimulationRequest(
        battery=BatterySpec(
            name="bench",
            capacity_kwh=cap,
            power_kw=round(cap * rng.uniform(0.3, 0.6), 1),
            roundtrip_efficiency=rng.uniform(0.88, 0.95),
            depth_of_discharge=rng.uniform(0.85, 0.95),
            calendar_degradation_pct_yr=1.5,
            lifetime_years=15,
            price_dkk_installed=3500.0 * cap + 10000.0,
        ),
        pv=pv,
        consumption=ConsumptionSpec(
            annual_kwh=rng.choice([3000.0, 4500.0, 6000.0, 9000.0, 12000.0]),
            profile=rng.choice(["base", "base_ev", "base_hp", "base_ev_hp"]),
        ),
        site=SiteSpec(
            price_area=rng.choice(["DK1", "DK2"]), dso=rng.choice(["n1", "radius", "cerius"])
        ),
        scenario=ScenarioConfig(tax_scenario=rng.choice(["low_2026_27", "normalized_post_2027"])),
    )


def cases() -> dict[str, SimulationRequest]:
    out = {name: f() for name, f in GOLDEN_CASES.items()}
    rng = random.Random(SEED)
    for i in range(N_RANDOM):
        out[f"rand{i:02d}"] = random_request(rng)
    return out


_ALT_B_SNIPPET = """
import json, sys
from besscalc.models import SimulationRequest
from besscalc.simulate import simulate_lifetime
reqs = json.load(sys.stdin)
out = {}
for name, r in reqs.items():
    raw = simulate_lifetime(SimulationRequest(**r))
    out[name] = raw.years["price_optimized"][0].baseline_cost_dkk - raw.years["price_optimized"][0].cost_dkk
print(json.dumps(out))
"""


def alt_b(path: str, reqs: dict[str, SimulationRequest]) -> dict[str, float]:
    data_dir = Path(__file__).resolve().parents[2] / "data" / "reference"
    proc = subprocess.run(
        [sys.executable, "-c", _ALT_B_SNIPPET],
        input=json.dumps({k: v.model_dump() for k, v in reqs.items()}),
        capture_output=True,
        text=True,
        env={"PYTHONPATH": path, "BESSCALC_DATA_DIR": str(data_dir), "PATH": "/usr/bin:/bin"},
        check=True,
    )
    return json.loads(proc.stdout)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--alt-b", default=None)
    ap.add_argument("--json", default=None)
    args = ap.parse_args()

    reqs = cases()
    alt = alt_b(args.alt_b, reqs) if args.alt_b else {}
    rows = []
    for name, req in reqs.items():
        t = time.perf_counter()
        res = run_simulation_optimal(req)
        rep = res.optimal_dispatch
        dt = time.perf_counter() - t
        s = res.strategies
        rows.append(
            dict(
                case=name,
                A=rep.year1_savings_self_consumption_dkk,
                B=rep.year1_savings_price_optimized_dkk,
                B_alt=alt.get(name),
                C_real=rep.year1_savings_realistic_dkk,
                C_perf=rep.year1_savings_perfect_dkk,
                capture=rep.foresight_capture,
                cyc_A=rep.cycles_year1["self_consumption"],
                cyc_B=rep.cycles_year1["price_optimized"],
                cyc_C=rep.cycles_year1["optimal"],
                npv_A=s["self_consumption"].npv_dkk,
                npv_B=s["price_optimized"].npv_dkk,
                npv_C=s["optimal"].npv_dkk,
                seconds=dt,
            )
        )
        r = rows[-1]
        alt_s = f"{r['B_alt']:7.0f}" if r["B_alt"] is not None else "      -"
        cap = f"{r['capture'] * 100:5.1f}%" if r["capture"] is not None else "    -"
        print(
            f"{name:22s} A {r['A']:7.0f} B {r['B']:7.0f} B' {alt_s} Creal {r['C_real']:7.0f} "
            f"Cperf {r['C_perf']:7.0f} cap {cap} cyc {r['cyc_A']:4.0f}/{r['cyc_B']:4.0f}/"
            f"{r['cyc_C']:4.0f} NPV {r['npv_A']:8.0f}/{r['npv_B']:8.0f}/{r['npv_C']:8.0f} "
            f"{dt:5.2f}s",
            flush=True,
        )
    if args.json:
        Path(args.json).write_text(json.dumps(rows, indent=1))


if __name__ == "__main__":
    main()
