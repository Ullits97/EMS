"""The simulate endpoint carries the year-1 CO2 block (co2.py, docs/co2.md)."""

import copy
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from api.main import app  # noqa: E402
from test_api import VALID_BODY  # noqa: E402

client = TestClient(app)


def test_simulate_returns_co2_for_every_strategy():
    resp = client.post("/api/v1/simulate", json=VALID_BODY)
    assert resp.status_code == 200
    body = resp.json()
    co2 = body["co2"]
    assert co2["method"] == "average_hourly_declaration"
    assert co2["data_year"] == body["reference_year"]
    assert co2["price_area"] == "DK1"
    assert set(co2["strategies"]) == set(body["strategies"])
    for eff in co2["strategies"].values():
        assert eff["change_kg"] == pytest.approx(eff["with_battery_kg"] - co2["without_battery_kg"])


def test_co2_area_follows_the_request():
    body = copy.deepcopy(VALID_BODY)
    body["request"]["site"] = {"price_area": "DK2", "dso": "radius"}
    body["request"]["pv"] = None
    co2 = client.post("/api/v1/simulate", json=body).json()["co2"]
    assert co2["price_area"] == "DK2"
    assert co2["without_battery_kg"] == co2["without_pv_kg"]
