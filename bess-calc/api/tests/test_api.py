"""API contract tests: both endpoints, 422 validation paths (SPEC §11)."""

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from api.main import app

client = TestClient(app)

VALID_BODY = {
    "tenant_id": "demo",
    "request": {
        "battery": {
            "name": "Standard 10 kWh",
            "capacity_kwh": 10,
            "power_kw": 5,
            "roundtrip_efficiency": 0.92,
            "depth_of_discharge": 0.9,
            "price_dkk_installed": 52000,
        },
        "pv": {"kwp": 6, "orientation": "S"},
        "consumption": {"annual_kwh": 5500, "profile": "base_ev"},
        "site": {"price_area": "DK1", "dso": "n1"},
        "scenario": {"tax_scenario": "low_2026_27"},
    },
}


def test_health():
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"
    data = resp.json()["data"]
    assert data["synthetic"] is True  # committed reference data is a placeholder
    assert data["config_unverified"] > 0 and data["config_verified"] == 0


def test_data_status():
    resp = client.get("/api/v1/data-status")
    assert resp.status_code == 200
    body = resp.json()
    assert body["synthetic"] is True
    assert body["spot_data_years"] == [body["reference_year"]]
    assert body["spot"]["DK1"]["rows"] in (35040, 35136)
    assert body["config"]["total"] == body["config"]["verified"] + body["config"]["unverified"]
    assert body["config"]["by_file"]["tariffs.yaml"]["total"] > 0
    assert "spot_source" in body["reference_meta"]


def test_data_status_without_reference_data(monkeypatch, tmp_path):
    monkeypatch.setenv("BESSCALC_DATA_DIR", str(tmp_path))
    body = client.get("/api/v1/data-status").json()
    assert body["synthetic"] is True  # unknown provenance is reported pessimistically
    assert body["spot"]["DK1"]["available"] is False
    assert body["spot_data_years"] == []


def test_catalog_contract():
    resp = client.get("/api/v1/tenants/demo/catalog")
    assert resp.status_code == 200
    body = resp.json()
    assert body["tenant_id"] == "demo"
    assert body["branding"]["name"]
    assert body["branding"]["primary_color"].startswith("#")
    assert len(body["products"]) >= 2
    for product in body["products"]:
        assert product["capacity_kwh"] > 0
        assert product["price_dkk_installed"] > 0
    assert len(body["pv_products"]) >= 2
    for pv_product in body["pv_products"]:
        assert pv_product["kwp"] > 0
        assert pv_product["price_dkk_installed"] > 0


def test_catalog_unknown_tenant_404():
    assert client.get("/api/v1/tenants/nope/catalog").status_code == 404


def test_catalog_pv_products_defaults_to_empty(tmp_path, monkeypatch):
    from api import tenant_config

    tenant_dir = tmp_path / "tenants"
    tenant_dir.mkdir()
    (tenant_dir / "no_pv_catalog.yaml").write_text(
        """
branding:
  name: "No PV Catalog ApS"
products:
  - name: "Test 5 kWh"
    capacity_kwh: 5
    power_kw: 3
    roundtrip_efficiency: 0.9
    depth_of_discharge: 0.9
    price_dkk_installed: 30000
""",
        encoding="utf-8",
    )
    monkeypatch.setattr(tenant_config, "TENANTS_DIR", tenant_dir)

    resp = client.get("/api/v1/tenants/no_pv_catalog/catalog")
    assert resp.status_code == 200
    assert resp.json()["pv_products"] == []


def test_simulate_contract():
    resp = client.post("/api/v1/simulate", json=VALID_BODY)
    assert resp.status_code == 200
    body = resp.json()
    # SPEC §10: disclaimer in every result; intervals; reproducibility fields.
    assert "vejledende" in body["disclaimer"]
    assert body["engine_version"]
    assert body["input_echo"]["battery"]["capacity_kwh"] == 10
    assert body["assumptions"]
    for strategy in ("self_consumption", "price_optimized"):
        s = body["strategies"][strategy]
        assert s["annual_savings_dkk_low"] <= s["annual_savings_dkk_high"] + 1e-9
        y1 = s["year1"]
        total = (
            y1["savings_self_consumption_dkk"]
            + y1["savings_arbitrage_dkk"]
            + y1["savings_tariff_avoidance_dkk"]
        )
        assert total == pytest.approx(y1["savings_total_dkk"], abs=1.0)
        assert s["npv_dkk"] <= s["npv_dkk_high"] + 1e-9
        deg = s["degradation"]
        assert len(deg["soh_by_year_pct"]) == body["input_echo"]["battery"]["lifetime_years"]
        assert 0 < deg["soh_end_of_life_pct"] <= 100
        assert deg["equivalent_full_cycles_year1"] >= 0
        assert isinstance(deg["reaches_end_of_life"], bool)


def test_simulate_ev_charging_option_end_to_end():
    import copy

    # Omitted -> default "evening" (request stays backward compatible).
    default = client.post("/api/v1/simulate", json=VALID_BODY).json()
    assert default["input_echo"]["consumption"]["ev_charging"] == "evening"
    assert any("ved hjemkomst" in a for a in default["assumptions"])
    assert default["evening_peak_kw"] > 5.0  # 11 kW charger on arrival
    assert default["sizing_hints"] and "kW" in default["sizing_hints"][0]

    body = copy.deepcopy(VALID_BODY)
    body["request"]["consumption"]["ev_charging"] = "night"
    night = client.post("/api/v1/simulate", json=body).json()
    assert night["input_echo"]["consumption"]["ev_charging"] == "night"
    assert any("smart natladning" in a for a in night["assumptions"])
    assert night["evening_peak_kw"] < default["evening_peak_kw"]
    assert night["sizing_hints"] == []


def test_simulate_unknown_tenant_404():
    body = {**VALID_BODY, "tenant_id": "ghost"}
    assert client.post("/api/v1/simulate", json=body).status_code == 404


@pytest.mark.parametrize(
    "mutate",
    [
        lambda b: b["request"]["battery"].update(capacity_kwh=-5),
        lambda b: b["request"]["battery"].update(roundtrip_efficiency=1.5),
        lambda b: b["request"]["site"].update(dso="unknown_dso"),
        lambda b: b["request"]["site"].update(price_area="SE3"),
        lambda b: b["request"]["consumption"].update(profile="party"),
        lambda b: b["request"]["consumption"].update(ev_charging="whenever"),
        lambda b: b["request"]["consumption"].update(ev_km_per_year=-1),
        lambda b: b["request"].pop("battery"),
        lambda b: b["request"]["scenario"].update(tax_scenario="fantasy"),
        lambda b: b["request"]["site"].update(dso_display_name=""),
        lambda b: b["request"]["site"].update(dso_display_name="x" * 61),
        lambda b: b["request"]["site"].update(dso_display_name="<script>alert(1)</script>"),
    ],
)
def test_simulate_validation_422(mutate):
    import copy

    body = copy.deepcopy(VALID_BODY)
    mutate(body)
    resp = client.post("/api/v1/simulate", json=body)
    assert resp.status_code == 422
    detail = resp.json()["detail"]
    assert detail and "loc" in detail[0]  # field-level messages


def test_simulate_no_pv():
    import copy

    body = copy.deepcopy(VALID_BODY)
    body["request"]["pv"] = None
    resp = client.post("/api/v1/simulate", json=body)
    assert resp.status_code == 200
    a = resp.json()["strategies"]["self_consumption"]
    assert a["year1"]["savings_total_dkk"] == pytest.approx(0.0, abs=1.0)


def _dso_assumption(body: dict) -> str:
    resp = client.post("/api/v1/simulate", json=body)
    assert resp.status_code == 200
    return next(a for a in resp.json()["assumptions"] if a.startswith("Netselskab:"))


def test_simulate_dso_default_assumption_unchanged():
    line = _dso_assumption(VALID_BODY)
    assert line.startswith("Netselskab: N1, tarifversion")
    assert "tilnærmet" not in line


def test_simulate_dso_display_name_names_real_dso_and_approximation():
    import copy

    body = copy.deepcopy(VALID_BODY)
    body["request"]["site"]["dso_display_name"] = "Trefor El-net"
    line = _dso_assumption(body)
    assert "Trefor El-net er ikke med i beregneren endnu" in line
    assert "tilnærmet med satserne for N1" in line
    baseline = client.post("/api/v1/simulate", json=VALID_BODY).json()
    # Unverified rates are flagged once, in the consolidated data-quality line.
    assert any("ikke verificeret" in a for a in baseline["assumptions"])
    approx = client.post("/api/v1/simulate", json=body).json()
    assert approx["strategies"] == baseline["strategies"]
    assert approx["input_echo"]["site"]["dso_display_name"] == "Trefor El-net"


def test_simulate_dso_display_name_matching_catalog_is_not_an_approximation():
    import copy

    body = copy.deepcopy(VALID_BODY)
    body["request"]["site"]["dso_display_name"] = "n1"
    line = _dso_assumption(body)
    assert line.startswith("Netselskab: N1, tarifversion")


def _short_body(years=3):
    import copy

    body = copy.deepcopy(VALID_BODY)
    body["request"]["battery"]["lifetime_years"] = years
    return body


def test_simulate_without_flag_has_no_sensitivity():
    body = client.post("/api/v1/simulate", json=_short_body()).json()
    assert body["sensitivity"] is None


def test_simulate_with_sensitivity_flag():
    body = _short_body()
    body["include_sensitivity"] = True
    resp = client.post("/api/v1/simulate", json=body)
    assert resp.status_code == 200
    result = resp.json()
    sens = result["sensitivity"]
    keys = [c["key"] for c in sens["cases"]]
    assert keys[0] == "base"
    assert {"spot_low", "spot_high", "tariffs_low", "tariffs_high", "tax_other"} <= set(keys)
    assert sens["base_npv_dkk"] == pytest.approx(
        result["strategies"]["price_optimized"]["npv_dkk"], abs=1e-6
    )
    assert len(sens["tornado"]) == 4
    env = sens["price_uncertainty"]
    assert env["annual_savings_dkk_low"] <= env["annual_savings_dkk_high"]
    assert env["npv_dkk_low"] <= env["npv_dkk_high"]
    assert sens["assumptions"]
    assert sens["max_approximation_error_pct"] > 0
    assert "vejledende" in result["disclaimer"]


def test_sensitivity_endpoint_contract():
    resp = client.post("/api/v1/sensitivity", json=_short_body())
    assert resp.status_code == 200
    body = resp.json()
    assert set(body) >= {"cases", "tornado", "price_uncertainty", "assumptions"}
    for case in body["cases"]:
        assert set(case["strategies"]) == {"self_consumption", "price_optimized"}


def test_sensitivity_endpoint_errors():
    ghost = {**_short_body(), "tenant_id": "ghost"}
    assert client.post("/api/v1/sensitivity", json=ghost).status_code == 404
    body = _short_body()
    body["request"]["scenario"]["spot_escalation_rate"] = 5
    assert client.post("/api/v1/sensitivity", json=body).status_code == 422


def test_catalog_languages():
    body = client.get("/api/v1/tenants/demo/catalog").json()
    assert body["default_language"] == "da"
    assert body["languages"] == ["da", "en"]


def test_simulate_language_en_only_changes_texts():
    import copy

    default = client.post("/api/v1/simulate", json=VALID_BODY).json()
    body = copy.deepcopy(VALID_BODY)
    body["language"] = "en"
    resp = client.post("/api/v1/simulate", json=body)
    assert resp.status_code == 200
    english = resp.json()

    assert default["disclaimer"].startswith("Beregningen er vejledende")
    assert default["assumptions"][0].startswith("Referenceår")
    assert english["disclaimer"].startswith("The calculation is indicative")
    assert english["assumptions"][0].startswith("Reference year")
    assert len(english["assumptions"]) == len(default["assumptions"])
    assert len(english["sizing_hints"]) == len(default["sizing_hints"])
    for key in ("assumptions", "disclaimer", "sizing_hints"):
        default.pop(key)
        english.pop(key)
    assert english == default  # numbers, labels and input_echo unaffected


def test_sensitivity_language_en():
    da = client.post("/api/v1/sensitivity", json=_short_body()).json()
    resp = client.post("/api/v1/sensitivity", json={**_short_body(), "language": "en"})
    assert resp.status_code == 200
    assert resp.headers["X-Cache"] == "MISS"  # language is part of the cache key
    en = resp.json()
    assert en["assumptions"][0].startswith("Sensitivity analysis")
    assert da["assumptions"][0].startswith("Følsomhedsanalyse")
    # label_da stays Danish; `label` follows the requested language.
    assert [c["label_da"] for c in en["cases"]] == [c["label_da"] for c in da["cases"]]
    assert en["cases"][0]["label"] == "Main calculation"
    assert da["cases"][0]["label"] == "Hovedberegning"
    assert en["tornado"][0]["label"] != en["tornado"][0]["label_da"]
    assert [c["strategies"] for c in en["cases"]] == [c["strategies"] for c in da["cases"]]


def test_simulate_unknown_language_422():
    body = {**VALID_BODY, "language": "fr"}
    assert client.post("/api/v1/simulate", json=body).status_code == 422
