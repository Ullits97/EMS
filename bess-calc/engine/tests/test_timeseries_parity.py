"""Parity of the year-1 operation series between the Python engine
(besscalc.timeseries) and the browser port (standalone/engine.js
`year1Timeseries`): metadata identical, summary statistics within rounding,
and spot-checked steps of every series equal (quantized integers, at most one
unit apart where a value sits on a rounding tie). Skipped without `node`."""

from __future__ import annotations

import json
import random
import subprocess

import numpy as np
import pytest
from golden_cases import GOLDEN_CASES
from test_timeseries import _cross_cases
from test_standalone_parity import NODE, STANDALONE, reference_dir  # noqa: F401  (fixture)

from besscalc.models import ScenarioConfig
from besscalc.timeseries import year1_timeseries

pytestmark = pytest.mark.skipif(NODE is None, reason="node not installed")

SPOT_STEPS = 400
SEED = 7300

SCRIPT = (
    "const fs=require('fs'),path=require('path');"
    f"const {{createEngine}}=require({json.dumps(str(STANDALONE / 'engine.js'))});"
    "const [dir,inp,out]=process.argv.slice(1);"
    "const m=JSON.parse(fs.readFileSync(path.join(dir,'reference.json'),'utf8'));"
    "const p=JSON.parse(fs.readFileSync(path.join(dir,'reference-data.json'),'utf8'));"
    "const b=Buffer.from(p.data,'base64');"
    "const e=createEngine(m,b.buffer.slice(b.byteOffset,b.byteOffset+b.byteLength));"
    "const reqs=JSON.parse(fs.readFileSync(inp,'utf8'));"
    "fs.writeFileSync(out,JSON.stringify(reqs.map(r=>{const v=e.normalize(r);"
    "return v.errors.length?{errors:v.errors}:e.year1Timeseries(v.req,null);})));"
)


def _cases():
    golden_a = GOLDEN_CASES["a_no_pv_dk2_radius"]()
    golden_b = GOLDEN_CASES["b_pv_battery_dk1_n1"]()
    return {
        "golden_b": golden_b,  # A, B′ and C
        "golden_a_forced_c": golden_a.model_copy(
            update={"scenario": ScenarioConfig(optimal_dispatch=True)}
        ),
        "golden_c_tiny": GOLDEN_CASES["c_pv_only_sanity"](),
        # cross-feature: wear-aware B′/C with a contract, custom series, flat DSO
        # tariffs and the ancillary reservation (test_timeseries._cross_cases)
        **{f"cross_{k}": v for k, v in _cross_cases().items()},
    }


def test_timeseries_parity(reference_dir, tmp_path):  # noqa: F811
    cases = _cases()
    inp, out = tmp_path / "in.json", tmp_path / "out.json"
    inp.write_text(json.dumps([r.model_dump(mode="json") for r in cases.values()]))
    subprocess.run([NODE, "-e", SCRIPT, str(reference_dir), str(inp), str(out)],
                   check=True, timeout=600)
    js_all = json.loads(out.read_text())
    rng = random.Random(SEED)
    for (name, request), js in zip(cases.items(), js_all, strict=True):
        assert "errors" not in js, (name, js.get("errors"))
        py = year1_timeseries(request)
        for key in ("format", "encoding", "units", "start", "timezone", "step_minutes", "n",
                    "day_starts", "reference_year", "year"):
            assert py[key] == js[key], (name, key)
        for key, value in py["battery"].items():
            assert js["battery"][key] == pytest.approx(value, abs=1e-6), (name, key)
        for key, value in py["totals"].items():
            assert js["totals"][key] == pytest.approx(value, abs=2e-3), (name, key)
        assert list(py["strategies"]) == list(js["strategies"]), name
        assert ("ancillary" in py) == ("ancillary" in js), name
        for key, value in py.get("ancillary", {}).items():
            assert js["ancillary"][key] == pytest.approx(value, abs=2e-3), (name, key)

        n = py["n"]
        steps = sorted(rng.sample(range(n), SPOT_STEPS))
        for key, series in py["series"].items():
            a, b = np.cumsum(series), np.cumsum(js["series"][key])
            assert len(b) == n
            assert np.abs(a[steps] - b[steps]).max() <= 1, (name, key)
        for strat, p_s in py["strategies"].items():
            j_s = js["strategies"][strat]
            assert j_s["label_da"] == p_s["label_da"]
            for key, value in p_s["summary"].items():
                tol = 0.011 if key == "equivalent_full_cycles" else 2e-3
                assert j_s["summary"][key] == pytest.approx(value, abs=tol), (name, strat, key)
            for key, series in p_s["series"].items():
                a, b = np.cumsum(series), np.cumsum(j_s["series"][key])
                assert len(b) == n
                diff = np.abs(a - b)
                assert diff[steps].max() <= 1, (name, strat, key)
                # Whole series: identical except isolated rounding ties.
                assert (diff > 0).sum() <= 5, (name, strat, key, int((diff > 0).sum()))
