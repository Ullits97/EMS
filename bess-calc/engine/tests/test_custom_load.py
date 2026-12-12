"""Custom (metered) load series, e.g. from Eloverblik (custom_load.py)."""

from __future__ import annotations

import json
import re
from pathlib import Path

import numpy as np
import pytest
from parity_cases import synthetic_export, synthetic_series
from pydantic import ValidationError

from besscalc.custom_load import CustomLoadError, echo_request, series_digest
from besscalc.data import load_consumption_profile, load_reference_meta
from besscalc.economics import run_simulation
from besscalc.models import (
    BatterySpec,
    ConsumptionSpec,
    PVSpec,
    SimulationRequest,
    SiteSpec,
)
from besscalc.reuse import lifetime_key
from besscalc.simulate import LifetimeInputs, simulate_lifetime

ROOT = Path(__file__).resolve().parents[2]
BATTERY = BatterySpec(
    name="T",
    capacity_kwh=10.0,
    power_kw=5.0,
    roundtrip_efficiency=0.92,
    depth_of_discharge=0.9,
    lifetime_years=3,
    price_dkk_installed=45000.0,
)
SITE = SiteSpec(price_area="DK1", dso="n1")
PV_EXISTING = PVSpec(kwp=6.0, orientation="S", ownership="existing")


def _req(consumption: dict, pv: PVSpec | None = None, battery: BatterySpec = BATTERY):
    return SimulationRequest(battery=battery, pv=pv, consumption=consumption, site=SITE)


# --- validation -------------------------------------------------------------------


def test_annual_and_info_are_derived():
    series = synthetic_series()
    c = ConsumptionSpec(series_kwh=series, annual_kwh=999.0)
    total = 0.0
    for v in series:
        total += v
    assert c.annual_kwh == total  # the given annual_kwh is replaced
    assert c.series_info.points == 8760
    assert c.series_info.resolution_minutes == 60
    assert c.series_info.net_of_pv is False
    assert c.series_info.annual_export_kwh is None
    assert c.series_info.sha256 == series_digest(series, None)


def test_leap_year_drops_29_february():
    leap = [1.0] * 8784
    leap[59 * 24 : 60 * 24] = [50.0] * 24  # 29 February
    c = ConsumptionSpec(series_kwh=leap)
    assert c.annual_kwh == 8760.0
    assert ConsumptionSpec(series_kwh=[0.25] * 35136).annual_kwh == 35040 * 0.25


def test_export_implies_net_and_is_summed():
    c = ConsumptionSpec(series_kwh=synthetic_series(), export_series_kwh=synthetic_export())
    assert c.series_info.net_of_pv is True
    assert c.series_info.annual_export_kwh == pytest.approx(sum(synthetic_export()))
    assert c.series_info.sha256 != series_digest(synthetic_series(), None)


@pytest.mark.parametrize(
    "consumption",
    [
        {"series_kwh": [0.5] * 8000},
        {"series_kwh": [0.5] * 35137},
        {"series_kwh": [0.5] * 8759 + [-0.01]},
        {"series_kwh": [0.5] * 8759 + [100.01]},
        {"series_kwh": [0.5] * 35039 + [25.01]},
        {"series_kwh": [0.5] * 8759 + ["0.5"]},
        {"series_kwh": [0.5] * 8759 + [float("nan")]},
        {"series_kwh": [0.0] * 8760},
        {"series_kwh": [0.5] * 8760, "export_series_kwh": [0.1] * 8784},
        {"series_kwh": [0.5] * 8760, "export_series_kwh": [0.1] * 8760, "series_net_of_pv": False},
        {"annual_kwh": 4000, "export_series_kwh": [0.1] * 8760},
        {"annual_kwh": 4000, "series_net_of_pv": True},
    ],
)
def test_invalid_series_rejected(consumption):
    with pytest.raises(ValidationError):
        ConsumptionSpec(**consumption)


def test_net_data_requires_pv():
    with pytest.raises(ValidationError, match="kræver pv"):
        _req({"series_kwh": [0.5] * 8760, "series_net_of_pv": True})
    with pytest.raises(ValidationError, match="kræver pv"):
        _req({"series_kwh": [0.5] * 8760, "export_series_kwh": [0.1] * 8760})


def test_requests_without_series_serialize_unchanged():
    c = ConsumptionSpec(annual_kwh=4500.0)
    assert c.model_dump(mode="json") == {"annual_kwh": 4500.0, "profile": "base"}


# --- engine -----------------------------------------------------------------------


def test_series_equal_to_profile_gives_the_profile_result():
    """A 15-min series identical to the scaled profile reproduces the profile run."""
    shares = load_consumption_profile("base_ev").to_numpy(dtype=float)
    load = shares * (5500.0 / shares.sum())
    pv = PVSpec(kwp=6.0, orientation="S")
    profile = _req({"annual_kwh": 5500.0, "profile": "base_ev"}, pv)
    custom = _req({"series_kwh": load.tolist()}, pv)
    assert np.array_equal(LifetimeInputs(custom).load, LifetimeInputs(profile).load)
    a, b = simulate_lifetime(profile), simulate_lifetime(custom)
    for name in a.years:
        for ya, yb in zip(a.years[name], b.years[name]):
            assert ya == yb


def test_hourly_series_is_spread_over_quarters():
    hourly = synthetic_series()
    quarter = [v / 4.0 for v in hourly for _ in range(4)]
    h = LifetimeInputs(_req({"series_kwh": hourly}))
    q = LifetimeInputs(_req({"series_kwh": quarter}))
    assert np.array_equal(h.load, q.load)
    assert h.load.sum() == pytest.approx(sum(hourly))


def test_net_with_export_reproduces_the_metered_grid_exchange():
    imp = np.repeat(np.asarray(synthetic_series()) / 4.0, 4)
    exp = np.repeat(np.asarray(synthetic_export()) / 4.0, 4)
    life = LifetimeInputs(
        _req({"series_kwh": synthetic_series(), "export_series_kwh": synthetic_export()}, PV_EXISTING)
    )
    assert (life.load >= 0.0).all()
    assert np.allclose(life.load - life.pv, imp - exp, atol=1e-12)
    # The modelled PV is only ever raised (where the metered export exceeds it).
    model = LifetimeInputs(_req({"annual_kwh": 4000.0}, PV_EXISTING)).pv
    assert (life.pv >= model).all()


def test_net_without_export_credits_no_pv_surplus():
    series = synthetic_series()
    req = _req({"series_kwh": series, "series_net_of_pv": True}, PV_EXISTING)
    life = LifetimeInputs(req)
    assert not life.pv.any()
    result = run_simulation(req)
    assert any("undervurderet" in a for a in result.assumptions)
    # Same physics as the series without PV: no PV surplus, metered import only.
    no_pv = run_simulation(_req({"series_kwh": series}))
    assert (
        result.strategies["price_optimized"].year1.savings_total_dkk
        == no_pv.strategies["price_optimized"].year1.savings_total_dkk
    )


def test_result_echo_has_digest_not_values():
    req = _req({"series_kwh": synthetic_series(), "export_series_kwh": synthetic_export()}, PV_EXISTING)
    result = run_simulation(req)
    echo = result.model_dump(mode="json")["input_echo"]["consumption"]
    assert "series_kwh" not in echo and "export_series_kwh" not in echo
    assert echo["series_info"]["sha256"] == req.consumption.series_info.sha256
    assert echo["annual_kwh"] == req.consumption.annual_kwh
    assert len(json.dumps(result.model_dump(mode="json"))) < 50_000
    lines = [a for a in result.assumptions if a.startswith("Forbrug")]
    assert lines and lines[0].startswith("Forbrug: dit eget målte forbrug")
    assert not any(a.startswith("Forbrugsprofil:") for a in result.assumptions)
    assert any("genskabt" in a for a in result.assumptions)
    # The echo validates again (leads) but cannot be simulated without the values.
    again = SimulationRequest.model_validate(echo_request(req).model_dump(mode="json"))
    with pytest.raises(CustomLoadError):
        run_simulation(again)


def test_lifetime_key_uses_the_digest():
    a = _req({"series_kwh": synthetic_series(seed=1)})
    b = _req({"series_kwh": synthetic_series(seed=2)})
    a2 = _req({"series_kwh": synthetic_series(seed=1)})
    token = ("t",)
    assert lifetime_key(a, token) == lifetime_key(a2, token)
    assert lifetime_key(a, token) != lifetime_key(b, token)
    assert len(lifetime_key(a, token)) < 2000
    assert a.consumption.series_info.sha256 in lifetime_key(a, token)
    # Different series -> different results (no stale cache hit).
    ra, rb = run_simulation(a), run_simulation(b)
    assert ra.cost_without_pv_dkk_year1 != rb.cost_without_pv_dkk_year1


def test_widget_reference_year_matches_data():
    """The browser aligns uploads to this year; it must be the engine's."""
    src = (ROOT / "widget" / "src" / "eloverblik" / "calendar.ts").read_text(encoding="utf-8")
    year = int(re.search(r"REFERENCE_YEAR = (\d{4})", src).group(1))
    assert year == load_reference_meta()["reference_year"]
