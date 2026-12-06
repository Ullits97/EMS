"""Consumption composition (annual totals, kWh split) and the physical shape
of the synthetic component profiles (SPEC §6.3)."""

import numpy as np
import pandas as pd
import pytest

from besscalc import data
from besscalc.components.consumption import (
    consumption_series,
    evening_peak_kw,
    load_split,
)
from besscalc.data import STEP_HOURS
from besscalc.economics import consumption_assumption, sizing_hints
from besscalc.models import BatterySpec, ConsumptionSpec, SimulationRequest, SiteSpec
from besscalc.simulate import LifetimeRaw

PROFILES = ("base", "base_ev", "base_hp", "base_ev_hp")


@pytest.fixture(scope="module")
def index() -> pd.DatetimeIndex:
    return data.load_spot("DK1").index


def _hours(index):
    return np.asarray(index.hour)


@pytest.mark.parametrize("profile", PROFILES)
@pytest.mark.parametrize("ev_charging", ["evening", "night"])
@pytest.mark.parametrize("annual_kwh", [1500.0, 5500.0, 12500.0, 30000.0])
def test_annual_total_preserved(index, profile, ev_charging, annual_kwh):
    spec = ConsumptionSpec(annual_kwh=annual_kwh, profile=profile, ev_charging=ev_charging)
    load = consumption_series(spec, len(index))
    assert load.sum() == pytest.approx(annual_kwh, rel=1e-9)
    assert (load >= 0).all()
    split = load_split(spec)
    assert split.base_kwh + split.ev_kwh + split.hp_kwh == pytest.approx(annual_kwh)


def test_split_ev_energy_from_km():
    spec = ConsumptionSpec(annual_kwh=8000, profile="base_ev", ev_km_per_year=20000)
    split = load_split(spec)
    assert split.ev_kwh == pytest.approx(20000 * 0.18)
    assert split.hp_kwh == 0.0
    assert split.base_kwh == pytest.approx(8000 - 3600)
    assert not split.scaled_down


def test_split_scales_down_when_annual_too_small():
    spec = ConsumptionSpec(annual_kwh=4000, profile="base_ev_hp")
    split = load_split(spec)
    assert split.scaled_down
    assert split.base_kwh == pytest.approx(0.30 * 4000)
    assert "nedskaleret" in consumption_assumption(
        SimulationRequest(
            battery=BatterySpec(
                name="x", capacity_kwh=10, power_kw=5, roundtrip_efficiency=0.9,
                depth_of_discharge=0.9, price_dkk_installed=1,
            ),
            consumption=spec,
            site=SiteSpec(price_area="DK1", dso="n1"),
        )
    )


def test_ev_charging_ignored_without_ev(index):
    a = consumption_series(ConsumptionSpec(annual_kwh=9000, profile="base_hp"), len(index))
    b = consumption_series(
        ConsumptionSpec(annual_kwh=9000, profile="base_hp", ev_charging="night"), len(index)
    )
    np.testing.assert_array_equal(a, b)


def _ev_component_kwh(index, ev_charging):
    """EV-only load: difference between base_ev and base with the same base kWh."""
    spec = ConsumptionSpec(annual_kwh=8000, profile="base_ev", ev_charging=ev_charging)
    split = load_split(spec)
    with_ev = consumption_series(spec, len(index))
    base_only = consumption_series(
        ConsumptionSpec(annual_kwh=split.base_kwh, profile="base"), len(index)
    )
    ev = with_ev - base_only
    assert ev.sum() == pytest.approx(split.ev_kwh, rel=1e-6)
    return ev


def test_ev_evening_energy_mostly_17_to_22(index):
    ev = _ev_component_kwh(index, "evening")
    h = _hours(index)
    window = (h >= 17) & (h < 22)
    assert ev[window].sum() / ev.sum() > 0.80
    # Weekday arrivals are tighter than weekend ones.
    weekend = np.asarray(index.dayofweek >= 5)
    wd_share = ev[window & ~weekend].sum() / ev[~weekend].sum()
    we_share = ev[window & weekend].sum() / ev[weekend].sum()
    assert wd_share > 0.85
    assert we_share < wd_share


def test_ev_night_energy_in_night_window(index):
    ev = _ev_component_kwh(index, "night")
    h = _hours(index)
    assert ev[h < 7].sum() / ev.sum() > 0.95
    assert ev[(h >= 17) & (h < 22)].sum() == pytest.approx(0.0, abs=1e-6)


def test_ev_charging_power_is_charger_limited(index):
    ev = _ev_component_kwh(index, "evening")
    assert ev.max() / STEP_HOURS <= 11.0 + 1e-6


def test_heat_pump_winter_exceeds_summer(index):
    hp = data.load_consumption_profile("hp").to_numpy()
    month = np.asarray(index.month)
    winter = hp[np.isin(month, [12, 1, 2])].sum()
    summer = hp[np.isin(month, [6, 7, 8])].sum()
    assert winter > 3.0 * summer
    # Hot water keeps summer load clearly above zero.
    assert summer > 0.03


def test_heat_pump_tracks_cold_days(index):
    df = pd.read_parquet(data.data_dir() / "consumption_profiles.parquet")
    day = pd.DatetimeIndex(df["timestamp"]).tz_convert(data.TIMEZONE).normalize()
    daily = pd.DataFrame(
        {"hp": df["share_hp"].to_numpy(), "t": df["outdoor_temp_c"].to_numpy()}, index=day
    ).groupby(level=0).agg({"hp": "sum", "t": "mean"})
    assert daily["hp"].corr(daily["t"]) < -0.9


def test_synthetic_temperature_is_danish(index):
    df = pd.read_parquet(data.data_dir() / "consumption_profiles.parquet")
    t = df["outdoor_temp_c"].to_numpy()
    month = np.asarray(index.month)
    assert -2 < t[np.isin(month, [1, 2])].mean() < 5
    assert 13 < t[np.isin(month, [7, 8])].mean() < 20
    assert 6 < t.mean() < 11


def test_evening_peak_and_sizing_hint(index):
    n = len(index)
    peaks = {}
    for ev_charging in ("evening", "night"):
        spec = ConsumptionSpec(annual_kwh=12500, profile="base_ev_hp", ev_charging=ev_charging)
        peaks[ev_charging] = evening_peak_kw(consumption_series(spec, n), index, STEP_HOURS)
    base_peak = evening_peak_kw(
        consumption_series(ConsumptionSpec(annual_kwh=4500, profile="base"), n), index, STEP_HOURS
    )
    assert peaks["evening"] > 8.0  # 11 kW charger on arrival
    assert peaks["night"] < 5.0
    assert base_peak < 3.0

    def hints(power_kw, peak, ev_charging):
        req = SimulationRequest(
            battery=BatterySpec(
                name="x", capacity_kwh=10, power_kw=power_kw, roundtrip_efficiency=0.9,
                depth_of_discharge=0.9, price_dkk_installed=1,
            ),
            consumption=ConsumptionSpec(
                annual_kwh=12500, profile="base_ev_hp", ev_charging=ev_charging
            ),
            site=SiteSpec(price_area="DK1", dso="n1"),
        )
        raw = LifetimeRaw(
            years={}, reference_year=2025, start_year=2026, no_pv_years=[],
            evening_peak_kw=peak,
        )
        return sizing_hints(req, raw)

    assert hints(5.0, peaks["evening"], "evening")
    assert "natladning" in hints(5.0, peaks["evening"], "evening")[0]
    assert hints(5.0, peaks["night"], "night") == []
    assert hints(15.0, peaks["evening"], "evening") == []
