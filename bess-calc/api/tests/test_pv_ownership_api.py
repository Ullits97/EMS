"""API: optional pv.ownership field (existing vs. considering solar)."""

import copy
import sys
from pathlib import Path

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from api.main import app  # noqa: E402
from api.tests.test_api import VALID_BODY  # noqa: E402

client = TestClient(app)


def _body(**pv_fields):
    body = copy.deepcopy(VALID_BODY)
    body["request"]["pv"].update({"price_dkk_installed": 54000, **pv_fields})
    return body


def test_old_request_without_ownership_keeps_package_and_echo():
    resp = client.post("/api/v1/simulate", json=_body())
    assert resp.status_code == 200
    data = resp.json()
    assert data["package_economics"]["price_dkk_installed"] == 52000 + 54000
    assert data["pv_economics"] is not None
    assert "ownership" not in data["input_echo"]["pv"]


def test_existing_ownership_drops_pv_price_from_investment():
    resp = client.post("/api/v1/simulate", json=_body(ownership="existing"))
    assert resp.status_code == 200
    data = resp.json()
    assert data["package_economics"] is None
    assert data["pv_economics"] is None
    assert data["input_echo"]["pv"]["ownership"] == "existing"
    old = client.post("/api/v1/simulate", json=_body()).json()
    assert data["strategies"] == old["strategies"]


def test_invalid_ownership_is_422():
    resp = client.post("/api/v1/simulate", json=_body(ownership="maybe"))
    assert resp.status_code == 422
