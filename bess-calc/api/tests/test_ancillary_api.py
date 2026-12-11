"""API: opt-in `ancillary` block (systemydelser via an aggregator)."""

import copy
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from api.main import app  # noqa: E402

from test_api import VALID_BODY  # noqa: E402

client = TestClient(app)


def _body(**spec):
    body = copy.deepcopy(VALID_BODY)
    body["request"]["scenario"]["optimal_dispatch"] = False  # keep the test fast
    if spec:
        body["request"]["ancillary"] = spec
    return body


def test_simulate_with_ancillary_returns_the_block_and_keeps_the_headline():
    plain = client.post("/api/v1/simulate", json=_body())
    resp = client.post("/api/v1/simulate", json=_body(market="fcr_dk1"))
    assert plain.status_code == 200 and resp.status_code == 200
    data, base = resp.json(), plain.json()
    assert "ancillary" not in base
    assert data["strategies"] == base["strategies"]
    anc = data["ancillary"]
    assert anc["market"] == "fcr_dk1" and anc["reserved_kw"] == 2.5
    effect = anc["strategies"]["price_optimized"]
    assert effect["lost_value_dkk_avg"] > 0
    assert effect["net_gain_dkk_avg"] == pytest.approx(
        anc["ancillary_net_dkk_avg"] - effect["lost_value_dkk_avg"]
    )
    assert data["input_echo"]["ancillary"]["market"] == "fcr_dk1"


@pytest.mark.parametrize(
    "spec",
    [
        {"market": "afrr_dk1"},
        {"market": "fcr_d_down_dk2"},  # DK2 market in a DK1 request
        {"market": "fcr_dk1", "reserved_kw": 10},
        {"market": "nordpool"},
    ],
)
def test_simulate_ancillary_validation_422(spec):
    resp = client.post("/api/v1/simulate", json=_body(**spec))
    assert resp.status_code == 422
    assert resp.json()["detail"]
