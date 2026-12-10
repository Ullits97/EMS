"""API: opt-in scenario.price_scenarios flag (low / middle / high price volatility)."""

import copy
import sys
from pathlib import Path

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from api.main import app  # noqa: E402
from api.tests.test_api import VALID_BODY  # noqa: E402

client = TestClient(app)


def _body(**scenario):
    body = copy.deepcopy(VALID_BODY)
    body["request"].setdefault("scenario", {}).update(scenario)
    return body


def test_without_flag_no_scenarios_block():
    data = client.post("/api/v1/simulate", json=_body()).json()
    assert "price_scenarios" not in data
    assert "price_scenarios" not in data["input_echo"]["scenario"]


def test_flag_adds_low_middle_high_and_keeps_strategies():
    plain = client.post("/api/v1/simulate", json=_body()).json()
    resp = client.post("/api/v1/simulate", json=_body(price_scenarios=True))
    assert resp.status_code == 200
    data = resp.json()
    block = data["price_scenarios"]
    assert [s["key"] for s in block["scenarios"]] == ["low", "middle", "high"]
    assert data["strategies"] == plain["strategies"]
    middle = block["scenarios"][1]["strategies"]["price_optimized"]
    headline = plain["strategies"]["price_optimized"]
    assert middle["year1_savings_dkk"] == headline["year1"]["savings_total_dkk"]
    low, high = (block["scenarios"][i]["strategies"]["price_optimized"] for i in (0, 2))
    assert low["annual_savings_dkk_avg"] < middle["annual_savings_dkk_avg"]
    assert middle["annual_savings_dkk_avg"] < high["annual_savings_dkk_avg"]
    assert data["input_echo"]["scenario"]["price_scenarios"] is True


def test_invalid_flag_is_422():
    resp = client.post("/api/v1/simulate", json=_body(price_scenarios="maybe"))
    assert resp.status_code == 422
