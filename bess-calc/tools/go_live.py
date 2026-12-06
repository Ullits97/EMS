"""One-command switch to real data: fetch -> validate -> re-baseline goldens
-> test -> check_config --strict. Stops at the first failing step.

Usage (from bess-calc/, on a machine that can reach
api.energidataservice.dk and re.jrc.ec.europa.eu):
    python tools/go_live.py --year 2025
    python tools/go_live.py --skip-fetch      # data already fetched; validate onwards

Fetch scripts write nothing unless their download validates, so a failed
run leaves data/reference/ as it was. Afterwards review
`git diff engine/tests/golden_expected.json data/reference/meta.json`
and commit. The final check_config --strict step fails until every tariff/
tax value in engine/src/besscalc/config/ is marked `verified: true`.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def steps(args: argparse.Namespace) -> list[tuple[str, list[str]]]:
    py = sys.executable
    out: list[tuple[str, list[str]]] = []
    if not args.skip_fetch:
        out += [
            ("fetch spot prices", [py, "ingestion/fetch_spot.py", "--year", str(args.year)]),
            ("fetch PV profiles", [py, "ingestion/fetch_pv.py", "--year", str(args.year)]),
        ]
    out.append(("validate reference data", [py, "ingestion/validate_reference.py"]))
    if not args.skip_goldens:
        out.append(("re-baseline goldens", [py, "engine/tests/update_goldens.py"]))
    if not args.skip_tests:
        out.append(("run tests", [py, "-m", "pytest", "engine/tests", "api/tests", "-q"]))
    out.append(("check config provenance", [py, "tools/check_config.py", "--strict"]))
    return out


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--year", type=int, default=2025, help="reference calendar year")
    parser.add_argument("--skip-fetch", action="store_true")
    parser.add_argument("--skip-goldens", action="store_true")
    parser.add_argument("--skip-tests", action="store_true")
    args = parser.parse_args()

    env = dict(os.environ)
    src = str(ROOT / "engine" / "src")
    env["PYTHONPATH"] = src + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")

    plan = steps(args)
    for i, (label, cmd) in enumerate(plan, 1):
        print(f"\n=== [{i}/{len(plan)}] {label}: {' '.join(cmd[1:])}", flush=True)
        rc = subprocess.call(cmd, cwd=ROOT, env=env)
        if rc != 0:
            print(f"\nSTOPPED at step {i} ({label}), exit code {rc}.")
            return rc
    print("\nGO-LIVE CHECKS PASSED. Review and commit the diff.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
