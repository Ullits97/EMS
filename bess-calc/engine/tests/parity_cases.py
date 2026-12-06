"""Requests and raw-result fingerprint for the bit-parity regression test.

`parity_reference.json` was produced by the original (pre-optimisation)
pure-Python simulation loop (re-generated from the step-by-step loop of
claude/improve-dispatch when strategy B's SoC thresholds were merged); `test_parity.py` asserts that the current engine
reproduces every raw per-year quantity to within 1e-9 relative. Regenerate
only after an intentional engine change:
`PYTHONPATH=engine/src python engine/tests/parity_cases.py`.
"""

from __future__ import annotations

import dataclasses
import json
import sys
from pathlib import Path

from besscalc.models import (
    BatterySpec,
    ConsumptionSpec,
    PVSpec,
    ScenarioConfig,
    SimulationRequest,
    SiteSpec,
)
from besscalc.simulate import LifetimeRaw

sys.path.insert(0, str(Path(__file__).parent))
from golden_cases import GOLDEN_CASES

REFERENCE_PATH = Path(__file__).parent / "parity_reference.json"


def _battery(**kw) -> BatterySpec:
    base = dict(
        name="Parity",
        capacity_kwh=10.0,
        power_kw=5.0,
        roundtrip_efficiency=0.92,
        depth_of_discharge=0.90,
        calendar_degradation_pct_yr=1.5,
        lifetime_years=15,
        price_dkk_installed=45000.0,
    )
    base.update(kw)
    return BatterySpec(**base)


def _extra_cases() -> dict[str, SimulationRequest]:
    return {
        "x_ew_hp_no_degradation": SimulationRequest(
            battery=_battery(
                capacity_kwh=15.0,
                power_kw=7.5,
                roundtrip_efficiency=0.88,
                calendar_degradation_pct_yr=0.0,
                lifetime_years=10,
            ),
            pv=PVSpec(kwp=8.0, orientation="E_W"),
            consumption=ConsumptionSpec(annual_kwh=9000.0, profile="base_hp"),
            site=SiteSpec(price_area="DK2", dso="cerius"),
            scenario=ScenarioConfig(tax_scenario="normalized_post_2027"),
        ),
        "x_clamped_capacity_long_life": SimulationRequest(
            battery=_battery(
                capacity_kwh=5.0,
                power_kw=2.5,
                roundtrip_efficiency=0.95,
                depth_of_discharge=0.8,
                calendar_degradation_pct_yr=5.0,
                lifetime_years=25,
            ),
            pv=PVSpec(kwp=4.0, orientation="SE_SW", price_dkk_installed=60000.0),
            consumption=ConsumptionSpec(annual_kwh=12000.0, profile="base_ev_hp"),
            site=SiteSpec(price_area="DK1", dso="radius", supplier_markup_dkk_kwh=0.1),
            scenario=ScenarioConfig(),
        ),
        "x_large_no_pv": SimulationRequest(
            battery=_battery(capacity_kwh=20.0, power_kw=10.0, calendar_degradation_pct_yr=2.0),
            pv=None,
            consumption=ConsumptionSpec(annual_kwh=6000.0, profile="base_ev"),
            site=SiteSpec(price_area="DK1", dso="n1"),
            scenario=ScenarioConfig(),
        ),
    }


def parity_cases() -> dict[str, SimulationRequest]:
    cases = {name: factory() for name, factory in GOLDEN_CASES.items()}
    cases.update(_extra_cases())
    return cases


def raw_fingerprint(raw: LifetimeRaw) -> dict:
    return {
        "reference_year": raw.reference_year,
        "start_year": raw.start_year,
        "no_pv_years": list(raw.no_pv_years),
        "years": {
            name: [dataclasses.asdict(r) for r in runs] for name, runs in raw.years.items()
        },
    }


def main() -> None:
    from besscalc.simulate import simulate_lifetime

    ref = {name: raw_fingerprint(simulate_lifetime(req)) for name, req in parity_cases().items()}
    REFERENCE_PATH.write_text(json.dumps(ref, indent=1) + "\n", encoding="utf-8")
    print(f"wrote {REFERENCE_PATH}")


if __name__ == "__main__":
    main()
