"""API: opt-in scenario.price_scenarios flag (historical price-year scenarios)."""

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


def test_flag_adds_price_years_and_keeps_strategies():
    plain = client.post("/api/v1/simulate", json=_body()).json()
    resp = client.post("/api/v1/simulate", json=_body(price_scenarios=True))
    assert resp.status_code == 200
    data = resp.json()
    block = data["price_scenarios"]
    assert [s["year"] for s in block["scenarios"]] == [2021, 2022, 2023, 2024, 2025]
    assert block["range_years"] == [2021, 2023, 2024, 2025]
    assert data["strategies"] == plain["strategies"]
    ref = block["scenarios"][-1]
    assert ref["reference"] is True and ref["key"] == "2025"
    headline = plain["strategies"]["price_optimized"]
    assert ref["strategies"]["price_optimized"]["year1_savings_dkk"] == (
        headline["year1"]["savings_total_dkk"]
    )
    crisis = block["scenarios"][1]
    assert crisis["year"] == 2022 and crisis["in_range"] is False
    avgs = {s["year"]: s["strategies"]["price_optimized"]["annual_savings_dkk_avg"]
            for s in block["scenarios"]}
    assert len(set(avgs.values())) == 5
    assert data["input_echo"]["scenario"]["price_scenarios"] is True


def test_invalid_flag_is_422():
    resp = client.post("/api/v1/simulate", json=_body(price_scenarios="maybe"))
    assert resp.status_code == 422
