"""Parity between the Python engine and its browser port (standalone/engine.js).

The JS engine runs under Node on reference data exported by standalone/build.py,
and every field of every result must match the Python engine (1e-9 relative,
or 1e-6 absolute for near-zero figures). Skipped when
`node` is not installed. BESSCALC_PARITY_RANDOM raises the number of seeded
random configs (default 6).

The same tolerance covers strategy C ("Optimal styring (beta)"): its DP takes
discrete argmin decisions, so the port reproduces every input bit for bit
rather than approximately — numpy's pairwise sum for the load scaling, the
explicit sort + interpolation quantile, first-minimum tie-breaking — and the
seeded PV forecast error is not re-implemented but exported by build.py as a
data column (`pv_forecast_factor`), so both engines use identical noise.
"""

from __future__ import annotations

import importlib.util
import json
import math
import os
import random
import shutil
import subprocess
from pathlib import Path

import pytest
from golden_cases import GOLDEN_CASES
from parity_cases import custom_series_cases, synthetic_export, synthetic_series
from pydantic import ValidationError
from test_energy_balance import random_request

from besscalc.economics import run_simulation
from besscalc.models import (
    BatterySpec,
    ConsumptionSpec,
    PVSpec,
    ScenarioConfig,
    SimulationRequest,
    SiteSpec,
)

STANDALONE = Path(__file__).resolve().parents[2] / "standalone"
RUNNER = STANDALONE / "tests" / "run_engine.js"
NODE = shutil.which("node")
REL_TOL = 1e-9
# Near-zero results (e.g. self-consumption savings without PV) are differences of
# lifetime sums around 1e5 DKK, so their float noise is absolute, not relative.
ABS_TOL = 1e-6
N_RANDOM = int(os.environ.get("BESSCALC_PARITY_RANDOM", "6"))
SEED = 9100

pytestmark = pytest.mark.skipif(NODE is None, reason="node not installed")


def _load_build_module():
    spec = importlib.util.spec_from_file_location("standalone_build", STANDALONE / "build.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def reference_dir(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("standalone_ref")
    _load_build_module().export_reference(out)
    return out


def _run_js(reference_dir: Path, payloads: list, tmp_path: Path) -> list[dict]:
    requests_path = tmp_path / "requests.json"
    out_path = tmp_path / "js_results.json"
    requests_path.write_text(json.dumps(payloads), encoding="utf-8")
    subprocess.run(
        [NODE, str(RUNNER), str(reference_dir), str(requests_path), str(out_path)],
        check=True,
        capture_output=True,
        text=True,
        timeout=600,
    )
    return json.loads(out_path.read_text(encoding="utf-8"))


def _with_pv_price(request: SimulationRequest, price: float) -> SimulationRequest:
    return request.model_copy(update={"pv": request.pv.model_copy(update={"price_dkk_installed": price})})


def _with_ancillary(request: SimulationRequest, **spec) -> SimulationRequest:
    return SimulationRequest.model_validate({**request.model_dump(mode="json"), "ancillary": spec})


def _parity_cases() -> dict[str, SimulationRequest]:
    cases = {f"golden_{name}": factory() for name, factory in GOLDEN_CASES.items()}
    golden_b = GOLDEN_CASES["b_pv_battery_dk1_n1"]()
    cases["golden_b_priced_pv_post_2027"] = _with_pv_price(golden_b, 54000.0).model_copy(
        update={"scenario": ScenarioConfig(tax_scenario="normalized_post_2027")}
    )
    # pv.ownership: an existing PV system is a sunk cost (no PV / package case).
    priced_b = _with_pv_price(golden_b, 54000.0)
    for ownership in ("existing", "considering"):
        cases[f"golden_b_pv_{ownership}"] = priced_b.model_copy(
            update={"pv": priced_b.pv.model_copy(update={"ownership": ownership})}
        )
    # Exact binary ties in every formatted assumption figure and the payback rounding
    # (Python rounds half to even, JS toFixed rounds half up).
    cases["format_ties_short_life"] = SimulationRequest(
        battery=BatterySpec(
            name="Ties",
            capacity_kwh=7.5,
            power_kw=3.75,
            roundtrip_efficiency=0.9,
            depth_of_discharge=0.875,
            calendar_degradation_pct_yr=2.25,
            lifetime_years=3,
            price_dkk_installed=30000.0,
        ),
        pv=PVSpec(kwp=2.25, orientation="E_W", tilt_deg=20, price_dkk_installed=1.0),
        consumption=ConsumptionSpec(annual_kwh=4500.5, profile="base_hp"),
        site=SiteSpec(price_area="DK2", dso="cerius", supplier_markup_dkk_kwh=0.0125),
        scenario=ScenarioConfig(realism_factor=0.125, discount_rate=0.0),
    )
    cases["pv_never_pays_back"] = SimulationRequest(
        battery=BatterySpec(
            name="Dyr",
            capacity_kwh=20.0,
            power_kw=10.0,
            roundtrip_efficiency=0.85,
            depth_of_discharge=0.8,
            lifetime_years=2,
            price_dkk_installed=500000.0,
        ),
        pv=PVSpec(kwp=1.0, orientation="SE_SW", price_dkk_installed=900000.0),
        consumption=ConsumptionSpec(annual_kwh=12000.0, profile="base_ev_hp"),
        site=SiteSpec(price_area="DK1", dso="radius"),
        scenario=ScenarioConfig(realism_factor=1.0, discount_rate=0.12),
    )
    # Strategy C (optimal_dispatch): forced without PV, switched off with PV, and
    # with a short lifetime (all years solved exactly, no interpolation).
    golden_a = GOLDEN_CASES["a_no_pv_dk2_radius"]()
    cases["optimal_forced_no_pv"] = golden_a.model_copy(
        update={"scenario": ScenarioConfig(optimal_dispatch=True)}
    )
    cases["optimal_off_with_pv"] = golden_b.model_copy(
        update={"scenario": ScenarioConfig(optimal_dispatch=False)}
    )
    cases["optimal_short_life"] = golden_b.model_copy(
        update={"battery": golden_b.battery.model_copy(update={"lifetime_years": 3})}
    )
    # dso-years hook: the old rule (year-1 DSO tariff every year), a horizon that
    # ends on the last published tariff year, and N1's 2027 season change with C.
    cases["dso_first_year_flat"] = golden_b.model_copy(
        update={"scenario": ScenarioConfig(dso_tariff_rule="first_year_flat")}
    )
    cases["dso_published_only"] = golden_a.model_copy(
        update={
            "battery": golden_a.battery.model_copy(update={"lifetime_years": 2}),
            "scenario": ScenarioConfig(dso_tariff_rule="published_then_flat"),
        }
    )
    cases["dso_n1_optimal_forced"] = golden_b.model_copy(
        update={
            "pv": None,
            "battery": golden_b.battery.model_copy(update={"lifetime_years": 4}),
            "scenario": ScenarioConfig(optimal_dispatch=True),
        }
    )
    # Electricity contract (contract.py): fixed price (B′ quantile + assumption
    # lines), supplier sell fee, fixed sell price, subscription (echo only).
    def _site(base: SimulationRequest, **terms) -> SimulationRequest:
        site = SiteSpec(price_area=base.site.price_area, dso=base.site.dso, **terms)
        return base.model_copy(update={"site": site})

    cases["contract_fixed_b"] = _site(
        priced_b, contract="fixed", fixed_price_dkk_kwh=0.9, subscription_dkk_month=29.5
    )
    cases["contract_fixed_no_pv_optimal"] = _site(
        golden_a, contract="fixed", fixed_price_dkk_kwh=1.1
    ).model_copy(update={"scenario": ScenarioConfig(optimal_dispatch=True)})
    cases["contract_sell_fee_b"] = _site(
        golden_b, supplier_markup_dkk_kwh=0.085, sell_fee_dkk_kwh=0.025
    )
    cases["contract_sell_fixed_fixed_b"] = _site(
        golden_b, contract="fixed", fixed_price_dkk_kwh=0.75, sell_price_fixed_dkk_kwh=0.3
    )
    cases["contract_subscription_only_a"] = _site(golden_a, subscription_dkk_month=0.0)
    # co2 hook: grid charging at 85 % efficiency without PV raises CO2 (co2.py).
    cases["co2_increase_no_pv_dk1"] = golden_a.model_copy(
        update={
            "site": SiteSpec(price_area="DK1", dso="n1"),
            "battery": golden_a.battery.model_copy(update={"roundtrip_efficiency": 0.85}),
        }
    )
    # eloverblik: metered load series (gross, net with/without export, 15 min, leap year)
    cases.update({f"custom_{k}": v for k, v in custom_series_cases().items()})
    leap = synthetic_series(8784, seed=3)
    cases["custom_leap_hourly_with_pv_considering"] = golden_b.model_copy(
        update={"consumption": ConsumptionSpec(series_kwh=leap)}
    )
    # Price scenarios (opt-in): every price year re-runs A and B′ on its aligned prices,
    # sampled (4 exact years) over 15 years and exact over a short lifetime.
    def _with_scenarios(request: SimulationRequest) -> SimulationRequest:
        return request.model_copy(
            update={"scenario": request.scenario.model_copy(update={"price_scenarios": True})}
        )

    cases["price_scenarios_golden_a"] = _with_scenarios(golden_a)
    cases["price_scenarios_golden_b_priced_pv"] = _with_scenarios(_with_pv_price(golden_b, 54000.0))
    cases["price_scenarios_short_life_post_2027"] = _with_scenarios(
        golden_b.model_copy(
            update={
                "battery": golden_b.battery.model_copy(update={"lifetime_years": 3}),
                "scenario": ScenarioConfig(tax_scenario="normalized_post_2027"),
            }
        )
    )
    # integration: price scenarios with the other opt-in inputs (contract terms,
    # metered series, old DSO rule).
    cases["price_scenarios_contract_fixed"] = _with_scenarios(
        _site(golden_b, contract="fixed", fixed_price_dkk_kwh=0.9, sell_fee_dkk_kwh=0.02)
    )
    cases["price_scenarios_custom_series"] = _with_scenarios(
        golden_b.model_copy(update={"consumption": ConsumptionSpec(series_kwh=synthetic_series())})
    )
    cases["price_scenarios_dso_first_year_flat"] = golden_b.model_copy(
        update={"scenario": ScenarioConfig(dso_tariff_rule="first_year_flat", price_scenarios=True)}
    )
    # Wear cost (wear.py): one-year horizon (capacity has no remaining value, wear 0),
    # an undiscounted and a steeply discounted value of capacity, short cycle life.
    cases["wear_one_year"] = golden_b.model_copy(
        update={"battery": golden_b.battery.model_copy(update={"lifetime_years": 1})}
    )
    cases["wear_no_discount_short_cycle_life"] = golden_b.model_copy(
        update={
            "battery": golden_b.battery.model_copy(update={"cycle_life": 2000}),
            "scenario": ScenarioConfig(discount_rate=0.0),
        }
    )
    cases["wear_high_discount_no_pv"] = golden_a.model_copy(
        update={"scenario": ScenarioConfig(discount_rate=0.15)}
    )
    # Ancillary services via an aggregator (opt-in `ancillary` block): FCR in DK1
    # with strategy C, FCR-D up at night on weekdays with explicit terms, and
    # FCR-D down on weekends with C forced and all years solved exactly.
    cases["ancillary_fcr_dk1_golden_b"] = _with_ancillary(golden_b, market="fcr_dk1")
    cases["ancillary_fcr_d_up_night"] = _with_ancillary(
        golden_a, market="fcr_d_up_dk2", reserved_kw=2.0, aggregator_share=0.2,
        fixed_fee_dkk_yr=300.0, start_hour=22, end_hour=6, days="weekdays",
    )
    short_a = golden_a.model_copy(
        update={
            "battery": golden_a.battery.model_copy(update={"lifetime_years": 3}),
            "scenario": ScenarioConfig(optimal_dispatch=True),
        }
    )
    cases["ancillary_fcr_d_down_optimal"] = _with_ancillary(
        short_a, market="fcr_d_down_dk2", start_hour=8, end_hour=20, days="weekends"
    )
    # integration: the reservation with the other opt-in inputs (fixed-price contract
    # + price scenarios; metered series + old DSO rule + short horizon with C).
    cases["ancillary_contract_fixed_price_scenarios"] = _with_ancillary(
        _with_scenarios(_site(golden_b, contract="fixed", fixed_price_dkk_kwh=0.95)),
        market="fcr_dk1",
    )
    cases["ancillary_custom_series_dso_flat"] = _with_ancillary(
        golden_b.model_copy(
            update={
                "battery": golden_b.battery.model_copy(update={"lifetime_years": 4}),
                "consumption": ConsumptionSpec(series_kwh=synthetic_series()),
                "scenario": ScenarioConfig(dso_tariff_rule="first_year_flat"),
            }
        ),
        market="fcr_dk1", start_hour=17, end_hour=21,
    )
    for i in range(N_RANDOM):
        rng = random.Random(SEED + i)
        request = random_request(rng)
        if request.pv is not None and rng.random() < 0.6:
            request = _with_pv_price(request, rng.uniform(20000, 120000))
        request = request.model_copy(
            update={
                "scenario": request.scenario.model_copy(
                    update={
                        "realism_factor": rng.uniform(0.5, 1.0),
                        "discount_rate": rng.uniform(0.0, 0.08),
                    }
                )
            }
        )
        if i % 2 == 1:  # no extra rng draws: the random requests stay as before
            request = _with_scenarios(request)
        cases[f"random_{i}"] = request
    return cases


class _Diff:
    def __init__(self) -> None:
        self.worst_rel = 0.0
        self.worst_where = ""
        self.numbers = 0
        self.failures: list[str] = []

    def compare(self, py, js, where: str) -> None:
        if isinstance(py, bool) or isinstance(js, bool) or py is None or js is None:
            if py != js or type(py) is not type(js):
                self.failures.append(f"{where}: py={py!r} js={js!r}")
        elif isinstance(py, (int, float)) and isinstance(js, (int, float)):
            self.numbers += 1
            if not (math.isfinite(py) and math.isfinite(js)):
                self.failures.append(f"{where}: non-finite py={py!r} js={js!r}")
                return
            rel = abs(py - js) / max(abs(py), 1.0)
            if abs(py) >= 1.0 and rel > self.worst_rel:
                self.worst_rel, self.worst_where = rel, where
            if rel > REL_TOL and abs(py - js) > ABS_TOL:
                self.failures.append(f"{where}: py={py!r} js={js!r} rel={rel:.2e}")
        elif isinstance(py, dict) and isinstance(js, dict):
            if list(py) != list(js):
                self.failures.append(f"{where}: keys py={list(py)} js={list(js)}")
            for key in py.keys() & js.keys():
                self.compare(py[key], js[key], f"{where}.{key}")
        elif isinstance(py, list) and isinstance(js, list):
            if len(py) != len(js):
                self.failures.append(f"{where}: len py={len(py)} js={len(js)}")
            for i, (a, b) in enumerate(zip(py, js)):
                self.compare(a, b, f"{where}[{i}]")
        elif py != js:
            self.failures.append(f"{where}: py={py!r} js={js!r}")


def test_js_engine_matches_python_on_every_field(reference_dir, tmp_path):
    cases = _parity_cases()
    payloads = [r.model_dump(mode="json") for r in cases.values()]
    js_results = _run_js(reference_dir, payloads, tmp_path)

    diff = _Diff()
    for (name, request), js in zip(cases.items(), js_results, strict=True):
        assert "result" in js, f"{name}: JS rejected a valid request: {js.get('errors')}"
        py = run_simulation(request).model_dump(mode="json")
        diff.compare(py, js["result"], name)

    print(
        f"\nparity: {len(cases)} cases, {diff.numbers} numeric fields, "
        f"worst relative diff (|value| >= 1) {diff.worst_rel:.2e} at {diff.worst_where}"
    )
    assert not diff.failures, "\n".join(diff.failures[:30])


VALID = GOLDEN_CASES["b_pv_battery_dk1_n1"]().model_dump(mode="json")


def _mutate(path: list[str], value) -> dict:
    payload = json.loads(json.dumps(VALID))
    node = payload
    for key in path[:-1]:
        node = node[key]
    if value is _DELETE:
        del node[path[-1]]
    else:
        node[path[-1]] = value
    return payload


_DELETE = object()

INVALID = {
    "capacity_zero": (["battery", "capacity_kwh"], 0),
    "efficiency_above_one": (["battery", "roundtrip_efficiency"], 1.2),
    "lifetime_too_long": (["battery", "lifetime_years"], 31),
    "lifetime_fractional": (["battery", "lifetime_years"], 10.5),
    "price_missing": (["battery", "price_dkk_installed"], _DELETE),
    "name_missing": (["battery", "name"], _DELETE),
    "pv_bad_orientation": (["pv", "orientation"], "N"),
    "pv_tilt_out_of_range": (["pv", "tilt_deg"], 91),
    "pv_price_negative": (["pv", "price_dkk_installed"], -5),
    "pv_bad_ownership": (["pv", "ownership"], "rented"),
    "consumption_unknown_profile": (["consumption", "profile"], "office"),
    "site_unknown_dso": (["site", "dso"], "trefor"),
    "site_bad_area": (["site", "price_area"], "SE3"),
    "markup_negative": (["site", "supplier_markup_dkk_kwh"], -0.01),
    "contract_unknown": (["site", "contract"], "variable"),
    "contract_fixed_without_price": (["site", "contract"], "fixed"),
    "fixed_price_with_spot": (["site", "fixed_price_dkk_kwh"], 0.9),
    "sell_fee_negative": (["site", "sell_fee_dkk_kwh"], -0.01),
    "sell_fixed_too_high": (["site", "sell_price_fixed_dkk_kwh"], 6),
    "subscription_too_high": (["site", "subscription_dkk_month"], 5000),
    "realism_zero": (["scenario", "realism_factor"], 0),
    "discount_one": (["scenario", "discount_rate"], 1.0),
    "tax_unknown": (["scenario", "tax_scenario"], "high"),
    "optimal_flag_not_bool": (["scenario", "optimal_dispatch"], "maybe"),
    "price_scenarios_not_bool": (["scenario", "price_scenarios"], "maybe"),
    "ancillary_afrr": (["ancillary"], {"market": "afrr_dk1"}),
    "ancillary_wrong_area": (["ancillary"], {"market": "fcr_d_up_dk2"}),
    "ancillary_unknown_market": (["ancillary"], {"market": "ffr_dk2"}),
    "ancillary_too_many_kw": (["ancillary"], {"market": "fcr_dk1", "reserved_kw": 4.5}),
    "ancillary_empty_window": (["ancillary"], {"market": "fcr_dk1", "start_hour": 7, "end_hour": 7}),
    "ancillary_share_one": (["ancillary"], {"market": "fcr_dk1", "aggregator_share": 1}),
    "ancillary_extra_key": (["ancillary"], {"market": "fcr_dk1", "bid_mw": 1}),
    "ancillary_bad_days": (["ancillary"], {"market": "fcr_dk1", "days": "holidays"}),
    "ancillary_hour_fraction": (["ancillary"], {"market": "fcr_dk1", "start_hour": 1.5}),
    # eloverblik: custom load series
    "series_wrong_length": (["consumption", "series_kwh"], [0.5] * 8000),
    "series_too_long": (["consumption", "series_kwh"], [0.5] * 35137),
    "series_negative": (["consumption", "series_kwh"], [0.5] * 8759 + [-0.1]),
    "series_above_cap": (["consumption", "series_kwh"], [0.5] * 8759 + [100.5]),
    "series_string_value": (["consumption", "series_kwh"], [0.5] * 8759 + ["0,5"]),
    "series_bool_value": (["consumption", "series_kwh"], [0.5] * 8759 + [True]),
    "series_all_zero": (["consumption", "series_kwh"], [0.0] * 8760),
    "series_not_list": (["consumption", "series_kwh"], "0,5;0,6"),
    "export_without_series": (["consumption", "export_series_kwh"], [0.1] * 8760),
    "net_flag_without_series": (["consumption", "series_net_of_pv"], True),
    "series_info_bad_digest": (["consumption", "series_info"], {"sha256": "x", "points": 1,
                                                               "resolution_minutes": 60,
                                                               "net_of_pv": False}),
}

# Mutations on a request that already carries a series (eloverblik).
SERIES_VALID = {**VALID, "consumption": {"series_kwh": synthetic_series()}}
SERIES_INVALID = {
    "export_length_mismatch": {"export_series_kwh": [0.1] * 35040},
    "export_with_net_false": {"export_series_kwh": synthetic_export(), "series_net_of_pv": False},
    "annual_zero_with_series": {"annual_kwh": 0},
    "net_flag_not_bool": {"series_net_of_pv": "ja"},
}

DEFAULTS_OMITTED = {
    "battery": {
        "name": "Minimal",
        "capacity_kwh": 10,
        "power_kw": 5,
        "roundtrip_efficiency": 0.9,
        "depth_of_discharge": 0.9,
        "price_dkk_installed": 50000,
    },
    "pv": {"kwp": 5, "orientation": "S"},
    "consumption": {"annual_kwh": 4000},
    "site": {"price_area": "DK1", "dso": "n1"},
}

CONTRACT_ECHO = {
    **DEFAULTS_OMITTED,
    "site": {
        "subscription_dkk_month": 39,
        "sell_fee_dkk_kwh": 0.02,
        "fixed_price_dkk_kwh": 0.8,
        "contract": "fixed",
        "price_area": "DK2",
        "dso": "radius",
    },
}
SELL_BOTH = {"sell_fee_dkk_kwh": 0.02, "sell_price_fixed_dkk_kwh": 0.3}


def test_js_validation_matches_pydantic(reference_dir, tmp_path):
    script = (
        "const fs=require('fs'),path=require('path');"
        f"const {{createEngine}}=require({json.dumps(str(STANDALONE / 'engine.js'))});"
        "const [dir,inp,out]=process.argv.slice(1);"
        "const m=JSON.parse(fs.readFileSync(path.join(dir,'reference.json'),'utf8'));"
        "const e=createEngine(m,new ArrayBuffer(m.n*8*m.columns.length));"
        "const reqs=JSON.parse(fs.readFileSync(inp,'utf8'));"
        "fs.writeFileSync(out,JSON.stringify(reqs.map(r=>e.normalize(r))));"
    )
    payloads = {name: _mutate(path, value) for name, (path, value) in INVALID.items()}
    for name, extra in SERIES_INVALID.items():
        payloads[name] = {
            **SERIES_VALID, "consumption": {**SERIES_VALID["consumption"], **extra}
        }
    payloads["net_without_pv"] = {
        **SERIES_VALID,
        "pv": None,
        "consumption": {**SERIES_VALID["consumption"], "series_net_of_pv": True},
    }
    payloads["defaults_omitted"] = DEFAULTS_OMITTED
    payloads["contract_echo"] = CONTRACT_ECHO
    payloads["sell_fee_and_fixed"] = _mutate(["site"], {**VALID["site"], **SELL_BOTH})
    # eloverblik: derived annual_kwh / series_info (incl. the SHA-256) as pydantic
    payloads["series_net_export"] = {
        **SERIES_VALID,
        "consumption": {
            "annual_kwh": 1234,
            "series_kwh": synthetic_series(),
            "export_series_kwh": synthetic_export(),
        },
    }
    payloads["series_leap_quarter"] = {
        **SERIES_VALID, "consumption": {"series_kwh": synthetic_series(35136)}
    }
    payloads["series_echo_only"] = {
        **SERIES_VALID,
        "consumption": SimulationRequest.model_validate(payloads["series_net_export"])
        .model_dump(mode="json", exclude={"consumption": {"series_kwh", "export_series_kwh"}})[
            "consumption"
        ],
    }
    payloads["defaults_omitted_ancillary"] = {**DEFAULTS_OMITTED, "ancillary": {"market": "fcr_dk1"}}
    inp, out = tmp_path / "in.json", tmp_path / "out.json"
    inp.write_text(json.dumps(list(payloads.values())), encoding="utf-8")
    subprocess.run(
        [NODE, "-e", script, str(reference_dir), str(inp), str(out)], check=True, timeout=60
    )
    js = dict(zip(payloads, json.loads(out.read_text(encoding="utf-8")), strict=True))

    valid = {
        "defaults_omitted", "contract_echo",  # electricity-contract hook
        "series_net_export", "series_leap_quarter", "series_echo_only",  # eloverblik hook
        "defaults_omitted_ancillary",  # ancillary hook
    }
    for name, payload in payloads.items():
        if name not in valid:
            with pytest.raises(ValidationError):
                SimulationRequest.model_validate(payload)
            assert js[name]["errors"], f"JS accepted invalid request {name}"
    assert js["defaults_omitted"]["errors"] == []
    assert js["defaults_omitted"]["req"] == SimulationRequest.model_validate(
        DEFAULTS_OMITTED
    ).model_dump(mode="json")
    # Contract fields are echoed (in model field order) only when set.
    assert js["contract_echo"]["errors"] == []
    assert js["contract_echo"]["req"] == SimulationRequest.model_validate(
        CONTRACT_ECHO
    ).model_dump(mode="json")
    with pytest.raises(ValidationError):
        SimulationRequest.model_validate(payloads["sell_fee_and_fixed"])
    assert js["sell_fee_and_fixed"]["errors"]
    for name in valid:
        assert js[name]["errors"] == [], name
        assert js[name]["req"] == SimulationRequest.model_validate(payloads[name]).model_dump(
            mode="json"
        ), name
    assert js["defaults_omitted_ancillary"]["errors"] == []
    assert js["defaults_omitted_ancillary"]["req"] == SimulationRequest.model_validate(
        payloads["defaults_omitted_ancillary"]
    ).model_dump(mode="json")


def test_py_fixed_matches_python_format():
    values = [0.125, 0.25, 2.25, 2.5, 3.5, 4500.5, 1.25, 0.375, -2.5, 7.85, 1.005, 12.0, 0.0]
    script = (
        f"const {{pyFixed}}=require({json.dumps(str(STANDALONE / 'engine.js'))});"
        f"const v={json.dumps(values)};"
        "console.log(JSON.stringify(v.flatMap(x=>[0,1,2].map(d=>pyFixed(x,d)))));"
    )
    proc = subprocess.run([NODE, "-e", script], check=True, capture_output=True, text=True)
    expected = [format(x, f".{d}f") for x in values for d in (0, 1, 2)]
    assert json.loads(proc.stdout) == expected


def test_fmt_number_matches_format_da():
    from besscalc.format_da import fmt_number

    values = [0.0, 0.125, 2.25, 999.5, 1000.0, 4500.5, 12500.0, 123456.789, 1234567.891, -1.5,
              -1234.5, 0.04 * 100, 0.015 * 100]
    script = (
        f"const {{fmtNumber}}=require({json.dumps(str(STANDALONE / 'engine.js'))});"
        f"const v={json.dumps(values)};"
        "console.log(JSON.stringify(v.flatMap(x=>[0,1,2].map(d=>fmtNumber(x,d)))));"
    )
    proc = subprocess.run([NODE, "-e", script], check=True, capture_output=True, text=True)
    expected = [fmt_number(x, d) for x in values for d in (0, 1, 2)]
    assert json.loads(proc.stdout) == expected
