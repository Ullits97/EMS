"""Parity between the Python engine and its browser port (standalone/engine.js).

The JS engine runs under Node on reference data exported by standalone/build.py,
and every field of every result (including the sensitivity block and the
English texts) must match the Python engine (1e-9 relative, or 1e-6 absolute
for near-zero figures). Skipped when `node` is not installed.
BESSCALC_PARITY_RANDOM raises the number of seeded random configs (default 6).
"""

from __future__ import annotations

import importlib.util
import json
import math
import os
import random
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

import pytest
from golden_cases import _BATTERY_10 as GOLDEN_BATTERY
from golden_cases import GOLDEN_CASES
from pydantic import ValidationError
from test_energy_balance import random_request

from besscalc.economics import run_simulation
from besscalc.sensitivity import run_simulation_with_sensitivity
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
    return request.model_copy(
        update={"pv": request.pv.model_copy(update={"price_dkk_installed": price})}
    )


# Escalation rates for the random cases: a fixed set keeps (1 + r) ** year in
# the range where libm's pow (Python) and the JS engine's correctly rounded
# power agree bit for bit.
ESCALATION_RATES = (0.0, 0.0, 0.01, 0.02, 0.03, -0.02, 0.05)


@dataclass
class Case:
    request: SimulationRequest
    language: str = "da"
    sensitivity: bool = False

    def payload(self) -> dict:
        return {
            "request": self.request.model_dump(mode="json"),
            "language": self.language,
            "include_sensitivity": self.sensitivity,
        }

    def python_result(self) -> dict:
        run = run_simulation_with_sensitivity if self.sensitivity else run_simulation
        return run(self.request, self.language).model_dump(mode="json")


def _parity_cases() -> dict[str, Case]:
    cases = {f"golden_{name}": Case(factory()) for name, factory in GOLDEN_CASES.items()}
    cases["golden_b_sensitivity_en"] = Case(
        GOLDEN_CASES["b_pv_battery_dk1_n1"](), language="en", sensitivity=True
    )
    cases["golden_a_sensitivity_da"] = Case(GOLDEN_CASES["a_no_pv_dk2_radius"](), sensitivity=True)
    golden_b = GOLDEN_CASES["b_pv_battery_dk1_n1"]()
    cases["golden_b_priced_pv_post_2027"] = Case(
        _with_pv_price(golden_b, 54000.0).model_copy(
            update={"scenario": ScenarioConfig(tax_scenario="normalized_post_2027")}
        ),
        sensitivity=True,
    )
    # Exact binary ties in every formatted assumption figure and the payback rounding
    # (Python rounds half to even, JS toFixed rounds half up).
    cases["format_ties_short_life"] = Case(
        SimulationRequest(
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
    )
    cases["pv_never_pays_back"] = Case(
        SimulationRequest(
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
        ),
        sensitivity=True,
    )
    # Night EV charging, a custom mileage, an approximated DSO, price escalation
    # (every lifetime year gets its own prices and strategy-B plan) and English.
    cases["ev_night_escalation_en"] = Case(
        SimulationRequest(
            battery=BatterySpec(**{**GOLDEN_BATTERY, "power_kw": 3.0, "cycle_life": 3000}),
            pv=PVSpec(kwp=8.0, orientation="E_W", price_dkk_installed=70000.0),
            consumption=ConsumptionSpec(
                annual_kwh=9000.0, profile="base_ev_hp", ev_charging="night", ev_km_per_year=22000.0
            ),
            site=SiteSpec(price_area="DK2", dso="cerius", dso_display_name="Trefor El-net Øst"),
            scenario=ScenarioConfig(spot_escalation_rate=0.02, tariff_escalation_rate=0.03),
        ),
        language="en",
        sensitivity=True,
    )
    # EV + heat pump scaled down to keep the household share; negative escalation.
    cases["scaled_down_load_deflation"] = Case(
        SimulationRequest(
            battery=BatterySpec(**{**GOLDEN_BATTERY, "capacity_kwh": 15.0, "power_kw": 7.5}),
            consumption=ConsumptionSpec(annual_kwh=3000.0, profile="base_ev_hp"),
            site=SiteSpec(price_area="DK1", dso="radius", dso_display_name="radius"),
            scenario=ScenarioConfig(
                tax_scenario="normalized_post_2027", spot_escalation_rate=-0.02
            ),
        ),
        sensitivity=True,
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
                        "spot_escalation_rate": rng.choice(ESCALATION_RATES),
                        "tariff_escalation_rate": rng.choice(ESCALATION_RATES),
                    }
                ),
                "consumption": request.consumption.model_copy(
                    update={
                        "ev_charging": rng.choice(["evening", "night"]),
                        "ev_km_per_year": rng.uniform(5000.0, 30000.0),
                    }
                ),
            }
        )
        cases[f"random_{i}"] = Case(
            request, language=rng.choice(["da", "en"]), sensitivity=rng.random() < 0.5
        )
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
    payloads = [case.payload() for case in cases.values()]
    js_results = _run_js(reference_dir, payloads, tmp_path)

    diff = _Diff()
    for (name, case), js in zip(cases.items(), js_results, strict=True):
        assert "result" in js, f"{name}: JS rejected a valid request: {js.get('errors')}"
        diff.compare(case.python_result(), js["result"], name)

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
    "consumption_unknown_profile": (["consumption", "profile"], "office"),
    "site_unknown_dso": (["site", "dso"], "trefor"),
    "site_bad_area": (["site", "price_area"], "SE3"),
    "markup_negative": (["site", "supplier_markup_dkk_kwh"], -0.01),
    "realism_zero": (["scenario", "realism_factor"], 0),
    "discount_one": (["scenario", "discount_rate"], 1.0),
    "tax_unknown": (["scenario", "tax_scenario"], "high"),
    "ev_charging_unknown": (["consumption", "ev_charging"], "morning"),
    "ev_km_too_high": (["consumption", "ev_km_per_year"], 150000),
    "ev_km_zero": (["consumption", "ev_km_per_year"], 0),
    "dso_display_bad_chars": (["site", "dso_display_name"], "Net<script>"),
    "dso_display_empty": (["site", "dso_display_name"], ""),
    "dso_display_too_long": (["site", "dso_display_name"], "N" * 61),
    "spot_escalation_too_high": (["scenario", "spot_escalation_rate"], 0.25),
    "tariff_escalation_too_low": (["scenario", "tariff_escalation_rate"], -0.11),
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
    payloads["defaults_omitted"] = DEFAULTS_OMITTED
    inp, out = tmp_path / "in.json", tmp_path / "out.json"
    inp.write_text(json.dumps(list(payloads.values())), encoding="utf-8")
    subprocess.run(
        [NODE, "-e", script, str(reference_dir), str(inp), str(out)], check=True, timeout=60
    )
    js = dict(zip(payloads, json.loads(out.read_text(encoding="utf-8")), strict=True))

    for name, payload in payloads.items():
        if name in INVALID:
            with pytest.raises(ValidationError):
                SimulationRequest.model_validate(payload)
            assert js[name]["errors"], f"JS accepted invalid request {name}"
    assert js["defaults_omitted"]["errors"] == []
    assert js["defaults_omitted"]["req"] == SimulationRequest.model_validate(
        DEFAULTS_OMITTED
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
