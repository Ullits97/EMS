"""Requests and raw-result fingerprint for the bit-parity regression test.

`parity_reference.json` is produced by the straightforward step-by-step
lifetime loop in `reference_loop.py` (Battery component, no skipping,
vectorisation or memoisation), with strategy B′ and calendar + cycle aging.
`test_parity.py` asserts that the optimised engine reproduces every raw
per-year quantity and the aging paths to within 1e-9 relative — in practice
bit for bit. Regenerate only after an intentional engine change:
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
        # dso-years hook: the old rule (year-1 DSO tariff in every year).
        "x_n1_dso_first_year_flat": SimulationRequest(
            battery=_battery(lifetime_years=6),
            pv=PVSpec(kwp=6.0, orientation="S"),
            consumption=ConsumptionSpec(annual_kwh=5000.0, profile="base"),
            site=SiteSpec(price_area="DK1", dso="n1"),
            scenario=ScenarioConfig(dso_tariff_rule="first_year_flat"),
        ),
        # electricity contract (contract.py): fixed price, supplier sell fee / fixed sell price
        "x_contract_fixed_price_pv": SimulationRequest(
            battery=_battery(),
            pv=PVSpec(kwp=6.0, orientation="S"),
            consumption=ConsumptionSpec(annual_kwh=5500.0, profile="base_ev"),
            site=SiteSpec(
                price_area="DK1", dso="n1", contract="fixed", fixed_price_dkk_kwh=0.9,
                subscription_dkk_month=29.0,
            ),
            scenario=ScenarioConfig(),
        ),
        "x_contract_sell_fee_dk2": SimulationRequest(
            battery=_battery(lifetime_years=12),
            pv=PVSpec(kwp=8.0, orientation="E_W"),
            consumption=ConsumptionSpec(annual_kwh=7000.0, profile="base_hp"),
            site=SiteSpec(
                price_area="DK2", dso="cerius", supplier_markup_dkk_kwh=0.12, sell_fee_dkk_kwh=0.03
            ),
            scenario=ScenarioConfig(),
        ),
        "x_contract_sell_fixed_radius": SimulationRequest(
            battery=_battery(),
            pv=PVSpec(kwp=5.0, orientation="SE_SW"),
            consumption=ConsumptionSpec(annual_kwh=4500.0, profile="base"),
            site=SiteSpec(price_area="DK2", dso="radius", sell_price_fixed_dkk_kwh=0.35),
            scenario=ScenarioConfig(tax_scenario="normalized_post_2027"),
        ),
    }


def parity_cases() -> dict[str, SimulationRequest]:
    cases = {name: factory() for name, factory in GOLDEN_CASES.items()}
    cases.update(_extra_cases())
    return cases


def _year_fields(run) -> dict:
    # co2 hook: the CO2 sums are not part of the original step loop (tested in test_co2.py)
    return {k: v for k, v in dataclasses.asdict(run).items() if not k.startswith("co2_")}


def raw_fingerprint(raw: LifetimeRaw) -> dict:
    return {
        "reference_year": raw.reference_year,
        "start_year": raw.start_year,
        "no_pv_years": list(raw.no_pv_years),
        "years": {
            name: [_year_fields(r) for r in runs] for name, runs in raw.years.items()
        },
        "aging": {
            name: {"soh": list(path.soh), "efc": list(path.efc)}
            for name, path in raw.aging.items()
        },
    }


def main() -> None:
    from reference_loop import reference_simulate_lifetime

    ref = {
        name: raw_fingerprint(reference_simulate_lifetime(req))
        for name, req in parity_cases().items()
    }
    REFERENCE_PATH.write_text(json.dumps(ref, indent=1) + "\n", encoding="utf-8")
    print(f"wrote {REFERENCE_PATH}")


if __name__ == "__main__":
    main()
