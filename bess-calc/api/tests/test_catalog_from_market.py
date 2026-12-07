"""Tests for tools/catalog_from_market.py and data/reference/battery_market.yaml."""

from __future__ import annotations

import copy
import csv
import io
import json
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT))

import catalog_from_market as cfm  # noqa: E402
from api.main import TenantCatalog  # noqa: E402
from besscalc.models import BatterySpec  # noqa: E402

DEMO = ROOT / "api" / "tenants" / "demo.yaml"


@pytest.fixture(scope="module")
def market() -> dict:
    return cfm.load_market()


def test_reference_file_valid(market):
    assert cfm.validate_market(market) == []
    ids = {m["id"] for m in market["models"]}
    for expected in ("huawei-luna2000-s0", "byd-hvs", "sungrow-sbr", "tesla-powerwall-3", "pylontech-force-h3",
                     "growatt-ark-xh", "solaredge-home-48v", "sonnen-10-performance", "enphase-iq-5p"):
        assert expected in ids


def test_every_value_has_source_and_flag(market):
    for m in market["models"]:
        for o in m["options"]:
            for k in cfm.OPTION_VALUE_KEYS:
                v = o[k]
                assert isinstance(v["verified"], bool)
                assert v["source"] in market["sources"]
        for k in ("years", "cycles", "end_capacity_pct"):
            assert "verified" in m["warranty"][k]
    for s in market["sources"].values():
        assert s["url"].startswith("https://")


def test_all_options_build_valid_batteryspecs(market):
    items = cfm.generate(market, [m["id"] for m in market["models"]])
    assert len(items) == sum(len(m["options"]) for m in market["models"])
    for g in items:
        BatterySpec(**g.product)
        assert set(g.product) == set(cfm.CSV_COLUMNS)


def test_select_by_kwh_and_errors(market):
    pairs = cfm.select(market, ["byd-hvs:10.24", "huawei-luna2000-s0:10"])
    assert [o["usable_kwh"]["value"] for _, o in pairs] == [10.24, 10.0]
    assert len(cfm.select(market, ["byd-hvs"])) == 4
    with pytest.raises(KeyError, match="unknown model"):
        cfm.select(market, ["nope"])
    with pytest.raises(KeyError, match="no 3 kWh"):
        cfm.select(market, ["byd-hvs:3"])
    with pytest.raises(KeyError, match="duplicate"):
        cfm.generate(market, ["byd-hvs:5.12", "byd-hvs"])


def test_markup_and_price_points(market):
    _, opt = cfm.select(market, ["huawei-luna2000-s0:10"])[0]
    low, high, basis, verified = cfm.price_range(market, opt)
    assert (low, high, basis, verified) == (50000, 75000, "dk_market_band", False)
    m = cfm.select(market, ["huawei-luna2000-s0:10"])[0][0]
    mid = cfm.build_product(market, m, opt).product["price_dkk_installed"]
    assert mid == 62500
    p = cfm.build_product(market, m, opt, markup_pct=10, markup_dkk=2000, price_point="low", rounding=1)
    assert p.product["price_dkk_installed"] == 57000  # 50000*1.1 + 2000
    hi = cfm.build_product(market, m, opt, price_point="high").product["price_dkk_installed"]
    assert hi == 75000
    with pytest.raises(ValueError):
        cfm.build_product(market, m, opt, price_point="max")


def test_model_specific_price_and_engine_mapping(market):
    g = cfm.generate(market, ["tesla-powerwall-3:13.5"])[0]
    assert g.price_basis.startswith("model-specific")
    assert g.product["price_dkk_installed"] == 93000  # mid of 82k-104k
    assert g.product["power_kw"] == 5.0  # min(charge 5, discharge 11.04)
    assert g.product["roundtrip_efficiency"] == 0.89
    s = cfm.generate(market, ["sonnen-10-performance:10"])[0].product
    assert s["capacity_kwh"] == 11.0 and s["depth_of_discharge"] == pytest.approx(0.909, abs=1e-3)
    assert s["cycle_life"] == 10000


def test_unverified_reporting(market):
    g = cfm.generate(market, ["huawei-luna2000-s0:10"])[0]
    assert "price" in g.unverified and "roundtrip_efficiency" in g.unverified
    assert "usable_kwh" not in g.unverified


def test_yaml_output_is_tenant_compatible(market):
    items = cfm.generate(market, ["huawei-luna2000-s0:5", "byd-hvs:10.24"], markup_pct=5)
    text = cfm.render_yaml(items, market, "test")
    parsed = yaml.safe_load(text)
    demo = yaml.safe_load(DEMO.read_text(encoding="utf-8"))
    demo["products"] = parsed["products"]
    cat = TenantCatalog(tenant_id="t", branding=demo["branding"], products=demo["products"])
    assert [p.name for p in cat.products] == ["Huawei LUNA2000-S0 5 kWh", "BYD Battery-Box Premium HVS 10.24 kWh"]
    assert "unverified" in text


def test_csv_and_json_output(market):
    items = cfm.generate(market, ["enphase-iq-5p"])
    rows = list(csv.DictReader(io.StringIO(cfm.render_csv(items))))
    assert len(rows) == 3 and tuple(rows[0]) == cfm.CSV_COLUMNS
    data = json.loads(cfm.render_json(items))
    assert data[0]["model_id"] == "enphase-iq-5p"


def test_validate_catches_bad_data(market):
    bad = copy.deepcopy(market)
    bad["models"][0]["options"][0]["usable_kwh"] = {"value": 99, "source": "missing", "verified": "yes"}
    bad["models"][1]["id"] = bad["models"][0]["id"]
    bad["models"][2]["warranty"]["years"] = {"value": None, "source": None, "verified": True}
    errs = " | ".join(cfm.validate_market(bad))
    assert "unknown source key" in errs
    assert "verified: must be true/false" in errs
    assert "usable_kwh > nominal_kwh" in errs
    assert "duplicate" in errs
    assert "null value cannot be verified" in errs


def test_cli(tmp_path, capsys):
    out = tmp_path / "p.yaml"
    assert cfm.main(["--models", "byd-hvs:7.68", "--markup-pct", "10", "-o", str(out)]) == cfm.EXIT_OK
    assert yaml.safe_load(out.read_text())["products"][0]["price_dkk_installed"] == 59500  # 54000*1.1
    assert cfm.main(["--list"]) == cfm.EXIT_OK
    assert "tesla-powerwall-3" in capsys.readouterr().out
    assert cfm.main([]) == cfm.EXIT_USAGE
    assert cfm.main(["--models", "nope"]) == cfm.EXIT_USAGE
    assert cfm.main(["--models", "byd-hvs:5.12", "--strict"]) == cfm.EXIT_INVALID
    broken = tmp_path / "m.yaml"
    broken.write_text("models: []\n")
    assert cfm.main(["--market", str(broken), "--list"]) == cfm.EXIT_INVALID


def test_demo_tenant_untouched():
    demo = yaml.safe_load(DEMO.read_text(encoding="utf-8"))
    assert [p["name"] for p in demo["products"]] == ["Kompakt 5 kWh", "Standard 10 kWh", "Stor 15 kWh"]
