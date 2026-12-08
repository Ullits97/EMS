"""Physical-plausibility guards for the committed reference datasets.

These hold for the synthetic placeholders *and* for real PVGIS / Energi Data
Service data, so they catch regressions such as a seasonally inverted PV
curve, implausible peak power, or a UTC/local-time shift.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from besscalc import data

INGESTION_DIR = Path(__file__).resolve().parents[2] / "ingestion"

ORIENTATIONS = ("S", "SE_SW", "E_W")
SUMMER = (5, 6, 7)
WINTER = (11, 12, 1)


def _monthly(series: pd.Series) -> pd.Series:
    return series.groupby(series.index.month).sum()


def _centroid_hour(series: pd.Series, month: int) -> float:
    """Production-weighted mean local clock time (step midpoints) for a month."""
    s = series[series.index.month == month]
    hod = s.index.hour.to_numpy() + s.index.minute.to_numpy() / 60.0 + 0.125
    return float((s.to_numpy() * hod).sum() / s.sum())


@pytest.mark.parametrize("orientation", ORIENTATIONS)
def test_pv_summer_dominates_winter(orientation):
    monthly = _monthly(data.load_pv_profile(orientation))
    summer = monthly.loc[list(SUMMER)].mean()
    winter = monthly.loc[list(WINTER)].mean()
    assert summer > 5 * winter, monthly.round(1).to_dict()
    # Every month of the bright half-year beats every month of the dark half.
    assert monthly.loc[[4, 5, 6, 7, 8]].min() > monthly.loc[[10, 11, 12, 1, 2]].max()
    # The yearly maximum sits around midsummer, the minimum around midwinter.
    assert monthly.idxmax() in (5, 6, 7)
    assert monthly.idxmin() in (11, 12, 1)


def test_pv_south_monthly_shape_matches_denmark():
    """South 35 deg, kWh/kWp per month, generous band around typical DK values."""
    # PVGIS-SARAH3 2005-2023 monthly means at 56N 10E (fetch_pv.py site).
    typical = {1: 22, 2: 39, 3: 88, 4: 127, 5: 141, 6: 139, 7: 134,
               8: 117, 9: 94, 10: 58, 11: 27, 12: 17}
    monthly = _monthly(data.load_pv_profile("S"))
    for month, kwh in typical.items():
        assert 0.5 * kwh <= monthly[month] <= 1.6 * kwh, (month, round(monthly[month], 1))


@pytest.mark.parametrize(
    "orientation, low, high",
    [("S", 850, 1150), ("SE_SW", 800, 1100), ("E_W", 650, 1000)],
)
def test_pv_annual_yield_range(orientation, low, high):
    total = data.load_pv_profile(orientation).sum()
    assert low <= total <= high, total


def test_pv_orientation_ranking():
    totals = {o: data.load_pv_profile(o).sum() for o in ORIENTATIONS}
    assert totals["S"] >= totals["SE_SW"] >= totals["E_W"]


@pytest.mark.parametrize("orientation", ORIENTATIONS)
def test_pv_peak_power_plausible(orientation):
    series = data.load_pv_profile(orientation)
    peak_kw_per_kwp = series.max() / data.STEP_HOURS
    assert 0.5 <= peak_kw_per_kwp <= 0.95, peak_kw_per_kwp
    assert (series >= 0).all()


def test_pv_solar_noon_follows_local_clock():
    """DK solar noon is ~12:20 CET in winter and ~13:20 CEST in summer."""
    s = data.load_pv_profile("S")
    for month in (5, 6, 7):  # CEST
        assert abs(_centroid_hour(s, month) - 13.33) < 0.35, month
    for month in (11, 12, 1):  # CET
        assert abs(_centroid_hour(s, month) - 12.33) < 0.35, month


def test_pv_daylength_and_night():
    s = data.load_pv_profile("S")

    def producing_hours(month: int) -> float:
        m = s[s.index.month == month]
        return float((m > 0).groupby(m.index.date).sum().mean() * data.STEP_HOURS)

    assert producing_hours(6) >= 14.0
    assert producing_hours(12) <= 9.0
    hours = s.index.hour
    # No production in the middle of the night, any season.
    assert s[(hours >= 0) & (hours < 3)].sum() == 0
    # Midwinter darkness: nothing before 08:00 or after 17:00 local time.
    dec = s[s.index.month == 12]
    assert dec[(dec.index.hour < 8) | (dec.index.hour >= 17)].sum() == 0


@pytest.mark.parametrize("area", ("DK1", "DK2"))
def test_spot_price_seasonal_and_diurnal_shape(area):
    spot = data.load_spot(area)
    monthly = spot.groupby(spot.index.month).mean()
    assert monthly.loc[[11, 12, 1, 2]].mean() > monthly.loc[[5, 6, 7, 8]].mean()
    hourly = spot.groupby(spot.index.hour).mean()
    # Local-time evening peak, cheaper midday and night.
    assert 16 <= hourly.idxmax() <= 20, hourly.idxmax()
    assert hourly.loc[17:20].mean() > hourly.loc[11:14].mean()
    assert hourly.loc[17:20].mean() > hourly.loc[1:4].mean()


def test_consumption_seasonal_and_diurnal_shape():
    for profile in ("base", "base_ev", "base_hp", "base_ev_hp"):
        c = data.load_consumption_profile(profile)
        monthly = c.groupby(c.index.month).sum()
        assert monthly.loc[[12, 1]].mean() > monthly.loc[[6, 7]].mean(), profile
    base = data.load_consumption_profile("base")
    hourly = base.groupby(base.index.hour).mean()
    assert 16 <= hourly.idxmax() <= 20
    # Real DataHub aggregates have a high night floor (EV / night-shifted loads).
    assert hourly.loc[17:20].mean() > 1.15 * hourly.loc[1:4].mean()


# --- synthetic generator internals (pure, offline) -------------------------


@pytest.fixture(scope="module")
def synth():
    sys.path.insert(0, str(INGESTION_DIR))
    try:
        import build_synthetic_reference as mod
    finally:
        sys.path.remove(str(INGESTION_DIR))
    return mod


def test_solar_position_elevation_extremes(synth):
    """Max solar elevation at 56N: ~57.4 deg at midsummer, ~10.6 at midwinter."""
    for day, expected in (("2025-06-21", 57.4), ("2025-12-21", 10.6)):
        times = pd.date_range(f"{day} 00:00", periods=24 * 60, freq="1min", tz="Europe/Copenhagen")
        _, _, up = synth.solar_position(times, 56.0, 10.0)
        elevation = np.rad2deg(np.arcsin(up))
        assert elevation.max() == pytest.approx(expected, abs=0.6)
        noon = times[int(np.argmax(elevation))]
        assert noon.hour * 60 + noon.minute == pytest.approx(
            (13 if day.startswith("2025-06") else 12) * 60 + 20, abs=10
        )


def test_synthetic_pv_is_deterministic_and_calibrated(synth):
    idx = synth.reference_index(2025)
    a = synth.synthetic_pv(idx)
    b = synth.synthetic_pv(idx)
    pd.testing.assert_frame_equal(a, b)
    monthly = a.groupby(pd.DatetimeIndex(a["timestamp"]).month)["kwh_per_kwp_s"].sum()
    np.testing.assert_allclose(monthly.to_numpy(), synth.PV_MONTHLY_TARGET_S, rtol=0.01)
