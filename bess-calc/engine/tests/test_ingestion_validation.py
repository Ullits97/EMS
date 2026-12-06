"""Ingestion validation (ingestion/validation.py + fetch parsers) on small
fabricated DataFrames — no network."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

INGESTION = Path(__file__).resolve().parents[2] / "ingestion"
sys.path.insert(0, str(INGESTION))

import common  # noqa: E402
import fetch_pv  # noqa: E402
import fetch_spot  # noqa: E402
import validate_reference  # noqa: E402
from validation import (  # noqa: E402
    ValidationError,
    check_dst_days,
    combine_resolutions,
    dkk_per_mwh_to_dkk_per_kwh,
    expand_hourly,
    expected_hours,
    expected_quarter_hours,
    localize_naive_local,
    local_year_window_utc,
    map_profile_to_year,
    to_reference_grid,
    validate_pv_frame,
    validate_pv_values,
    validate_raw_series,
    validate_reference_grid,
    validate_spot_frame,
    validate_spot_values,
)

YEAR = 2025


def hourly_utc_prices(year: int = YEAR, dkk_mwh: bool = True) -> pd.Series:
    """Fabricated hourly day-ahead prices over the local year, UTC index."""
    start, end = local_year_window_utc(year)
    idx = pd.date_range(start, end, freq="1h", inclusive="left")
    vals = 600 + 300 * np.sin(np.arange(len(idx)) * 2 * np.pi / 24)
    return pd.Series(vals if dkk_mwh else vals / 1000, index=idx)


def quarter_utc_prices(year: int = YEAR) -> pd.Series:
    start, end = local_year_window_utc(year)
    idx = pd.date_range(start, end, freq="15min", inclusive="left")
    return pd.Series(700 + 100 * np.cos(np.arange(len(idx)) / 10), index=idx)


# --------------------------------------------------------------------------
# Counts and grids
# --------------------------------------------------------------------------


def test_expected_counts():
    assert expected_quarter_hours(2025) == 35_040
    assert expected_quarter_hours(2024) == 35_136
    assert expected_hours(2025) == 8_760
    assert expected_hours(2024) == 8_784


@pytest.mark.parametrize("year", [2024, 2025])
def test_hourly_prices_upsample_to_reference_grid(year):
    raw = hourly_utc_prices(year)
    grid = to_reference_grid(
        dkk_per_mwh_to_dkk_per_kwh(combine_resolutions(raw, None, year, "t")), year, "t"
    )
    assert len(grid) == expected_quarter_hours(year)
    assert grid.index.equals(common.reference_index(year))
    # Hourly price is held for all four quarters of its hour.
    assert grid.iloc[:4].nunique() == 1
    assert grid.iloc[0] == pytest.approx(raw.iloc[0] / 1000)
    report = validate_spot_values(grid, "t")
    assert report["rows"] == expected_quarter_hours(year)


def test_dst_days_have_92_and_100_slots():
    idx = common.reference_index(YEAR)
    per_day = pd.Series(1, index=idx.date).groupby(level=0).size()
    assert per_day[pd.Timestamp("2025-03-30").date()] == 92
    assert per_day[pd.Timestamp("2025-10-26").date()] == 100
    check_dst_days(idx, YEAR, "ok")  # does not raise


def test_gap_is_rejected():
    raw = hourly_utc_prices().drop(pd.Timestamp("2025-06-01 12:00", tz="UTC"))
    with pytest.raises(ValidationError, match="expected 8760.*first missing 2025-06-01 12:00"):
        validate_raw_series(raw, YEAR, "1h", "gap")
    with pytest.raises(ValidationError, match="35036 rows"):
        combine_resolutions(raw, None, YEAR, "gap")


def test_duplicates_and_off_grid_rejected():
    raw = hourly_utc_prices()
    dup = pd.concat([raw, raw.iloc[[100]]])
    with pytest.raises(ValidationError, match="duplicate"):
        validate_raw_series(dup, YEAR, "1h", "dup")
    shifted = raw.copy()
    shifted.index = shifted.index + pd.Timedelta(minutes=30)
    with pytest.raises(ValidationError, match="not on the 1h grid"):
        validate_raw_series(shifted, YEAR, "1h", "shift")


def test_nan_and_naive_rejected():
    raw = hourly_utc_prices()
    raw.iloc[10] = np.nan
    with pytest.raises(ValidationError, match="missing values"):
        validate_raw_series(raw, YEAR, "1h", "nan")
    naive = hourly_utc_prices()
    naive.index = naive.index.tz_localize(None)
    with pytest.raises(ValidationError, match="tz-aware"):
        validate_raw_series(naive, YEAR, "1h", "naive")


def test_reference_grid_detects_wrong_local_handling():
    # A naive grid localized as if every day had 24 h (classic DST bug):
    # wrong count / not equal to the reference index.
    s = pd.Series(1.0, index=pd.date_range("2025-01-01", periods=35_040, freq="15min", tz="UTC"))
    with pytest.raises(ValidationError, match="differs from the uniform 15-min"):
        validate_reference_grid(s.tz_convert("Europe/Copenhagen"), YEAR, "utc-year")


def test_naive_local_timestamps_localized_across_dst():
    """EDS-style HourDK: 23 h on spring day, repeated 02:00 on autumn day."""
    utc = pd.date_range(*local_year_window_utc(YEAR), freq="1h", inclusive="left")
    naive_local = utc.tz_convert("Europe/Copenhagen").tz_localize(None)
    assert naive_local.duplicated().sum() == 1  # the repeated 02:00 in October
    idx = localize_naive_local(naive_local)
    assert idx.equals(utc.tz_convert("Europe/Copenhagen"))
    s = pd.Series(np.full(len(idx), 500.0), index=idx)
    validate_raw_series(s, YEAR, "1h", "hourdk")  # passes


def test_mixed_hourly_and_quarter_sources_merge():
    """EDS: hourly Elspotprices until Oct 2025, then 15-min DayAheadPrices."""
    switch = pd.Timestamp("2025-09-30 22:00", tz="UTC")
    hourly = hourly_utc_prices()
    quarter = quarter_utc_prices()
    hourly_part = hourly[hourly.index < switch + pd.Timedelta(days=2)]  # overlaps
    quarter_part = quarter[quarter.index >= switch]
    combined = combine_resolutions(hourly_part, quarter_part, YEAR, "mixed")
    assert len(combined) == 35_040
    assert combined[switch] == quarter[switch]  # 15-min wins in the overlap
    before = switch - pd.Timedelta(hours=1)
    assert combined[before] == hourly[before]


def test_missing_quarter_tail_rejected():
    hourly = hourly_utc_prices()
    hourly = hourly[hourly.index < pd.Timestamp("2025-09-30 22:00", tz="UTC")]
    with pytest.raises(ValidationError, match="rows at 15min"):
        combine_resolutions(hourly, None, YEAR, "tail")


# --------------------------------------------------------------------------
# Units and ranges
# --------------------------------------------------------------------------


def _grid(values) -> pd.Series:
    return pd.Series(values, index=common.reference_index(YEAR))


def test_unconverted_dkk_per_mwh_detected():
    s = _grid(np.full(35_040, 650.0) + np.arange(35_040) % 7)
    with pytest.raises(ValidationError, match="looks like DKK/MWh"):
        validate_spot_values(s, "units")


def test_price_spike_out_of_range_rejected():
    vals = np.full(35_040, 0.7) + (np.arange(35_040) % 5) / 100
    vals[123] = 75.0
    with pytest.raises(ValidationError, match="outside plausible"):
        validate_spot_values(_grid(vals), "spike")


def test_negative_prices_within_bounds_ok():
    vals = np.full(35_040, 0.7) + (np.arange(35_040) % 5) / 100
    vals[:200] = -0.4
    assert validate_spot_values(_grid(vals), "neg")["min"] == pytest.approx(-0.4)


def test_constant_prices_rejected():
    with pytest.raises(ValidationError, match="constant"):
        validate_spot_values(_grid(np.full(35_040, 0.7)), "flat")


# --------------------------------------------------------------------------
# PV
# --------------------------------------------------------------------------


def pvgis_like(src_year: int = 2020, noon_utc: float = 11.33) -> pd.Series:
    """Fabricated hourly kWh/kWp, UTC, stamped HH:10 like PVGIS, ~1000 kWh/yr."""
    idx = pd.date_range(f"{src_year}-01-01 00:10", f"{src_year}-12-31 23:10", freq="1h", tz="UTC")
    doy = idx.dayofyear.to_numpy()
    season = np.cos(2 * np.pi * (doy - 172) / 365)  # +1 midsummer
    half_width = 6 + 2.5 * season
    hour = idx.hour.to_numpy() + 0.5
    x = (hour - noon_utc) / half_width
    shape = np.where(np.abs(x) < 1, np.cos(x * np.pi / 2), 0.0) * (0.45 + 0.35 * season)
    shape = shape * 1000.0 / shape.sum()
    return pd.Series(shape, index=idx)


def test_pv_mapped_by_utc_hour_keeps_solar_noon():
    src = pvgis_like()
    assert len(src) == 8_784  # leap source year
    profile = fetch_pv.profile_from_hourly([src], YEAR, "kwh_per_kwp_s")
    assert len(profile) == 35_040
    report = validate_pv_values(profile, "s", south_facing=True)
    assert 12.5 <= report["centroid_local_hour"] <= 13.8
    # Hourly kWh split into quarters; yield preserved (minus Feb 29).
    assert profile.sum() == pytest.approx(
        src[~((src.index.month == 2) & (src.index.day == 29))].sum()
    )


def test_pv_leap_target_reuses_feb28():
    src = pvgis_like(2021)  # non-leap source
    mapped = map_profile_to_year(src, 2024, "leap")
    assert len(mapped) == 8_784
    feb29 = mapped[(mapped.index.month == 2) & (mapped.index.day == 29)]
    feb28 = mapped[(mapped.index.month == 2) & (mapped.index.day == 28)]
    assert np.allclose(feb29.to_numpy(), feb28.to_numpy())


def test_pv_positional_mapping_bug_detected():
    """The old row-position mapping put UTC hour-of-year values on local
    slots, shifting PV 1 h early; the centroid check catches it."""
    src = pvgis_like()
    idx = common.reference_index(YEAR)
    vals = np.repeat(src.to_numpy()[: len(idx) // 4], 4) / 4.0  # old fetch_pv logic
    with pytest.raises(ValidationError, match="UTC/local mix-up"):
        validate_pv_values(pd.Series(vals, index=idx), "s", south_facing=True)


def test_pv_not_split_to_quarters_detected():
    src = pvgis_like()
    mapped = map_profile_to_year(src, YEAR, "x")
    wrong = to_reference_grid(expand_hourly(mapped, "repeat"), YEAR, "x")  # forgot /4
    with pytest.raises(ValidationError, match="kWh/kWp per 15 min"):
        validate_pv_values(wrong, "x")


def test_pv_frame_validation_and_short_source():
    src = pvgis_like()
    s = fetch_pv.profile_from_hourly([src], YEAR, "kwh_per_kwp_s")
    df = pd.DataFrame({"timestamp": s.index, "kwh_per_kwp_s": s.to_numpy()})
    assert "kwh_per_kwp_s" in validate_pv_frame(df, YEAR)
    with pytest.raises(ValidationError, match="source has"):
        map_profile_to_year(src.iloc[:-5], YEAR, "short")


def test_pvgis_payload_parsing():
    payload = {
        "outputs": {
            "hourly": [{"time": "20200101:0010", "P": 0.0}, {"time": "20200621:1110", "P": 812.5}]
        }
    }
    s = fetch_pv.hourly_from_payload(payload)
    assert str(s.index.tz) == "UTC"
    assert s.iloc[1] == pytest.approx(0.8125)


# --------------------------------------------------------------------------
# Spot payload parsing (fabricated EDS records)
# --------------------------------------------------------------------------


def _records(series: pd.Series, time_col: str, price_col: str) -> list[dict]:
    return [
        {time_col: t.strftime("%Y-%m-%dT%H:%M:%S"), price_col: float(v)} for t, v in series.items()
    ]


def test_spot_series_from_eds_payloads():
    switch = pd.Timestamp("2025-09-30 22:00", tz="UTC")
    hourly = hourly_utc_prices()
    quarter = quarter_utc_prices()
    payloads = {
        "Elspotprices": _records(hourly[hourly.index < switch], "HourUTC", "SpotPriceDKK"),
        "DayAheadPrices": _records(quarter[quarter.index >= switch], "TimeUTC", "DayAheadPriceDKK"),
    }
    s = fetch_spot.series_from_payloads(payloads, YEAR, "DK1")
    assert len(s) == 35_040
    assert s.index.equals(common.reference_index(YEAR))
    assert s.iloc[0] == pytest.approx(hourly.iloc[0] / 1000)  # DKK/MWh -> DKK/kWh
    df = pd.DataFrame({"timestamp": s.index, "price_dkk_per_kwh": s.to_numpy()})
    assert validate_spot_frame(df, YEAR, "DK1")["rows"] == 35_040


def test_spot_null_prices_rejected():
    hourly = hourly_utc_prices()
    recs = _records(hourly, "HourUTC", "SpotPriceDKK")
    recs[500]["SpotPriceDKK"] = None
    with pytest.raises(ValidationError, match="missing values"):
        fetch_spot.series_from_payloads({"Elspotprices": recs}, YEAR, "DK1")


def test_spot_no_records_rejected():
    with pytest.raises(ValidationError, match="no data"):
        fetch_spot.series_from_payloads({}, YEAR, "DK1")


def test_spot_url_pads_local_year_window():
    url = fetch_spot.build_url("DayAheadPrices", YEAR, "DK2", "TimeUTC", "DayAheadPriceDKK")
    assert "start=2024-12-30T23%3A00" in url and "end=2026-01-01T23%3A00" in url
    assert "DK2" in url


# --------------------------------------------------------------------------
# meta.json + committed data
# --------------------------------------------------------------------------


def test_merge_meta_synthetic_flag():
    old = {"synthetic": True, "spot_source": "SYNTHETIC"}
    after_spot = common.merge_meta(old, {"spot_synthetic": False})
    assert after_spot["synthetic"] is True  # PV still synthetic (inherited)
    after_pv = common.merge_meta(after_spot, {"pv_synthetic": False})
    assert after_pv["synthetic"] is False
    resynth = common.merge_meta(after_pv, {"synthetic": True, "spot_synthetic": True})
    assert resynth["synthetic"] is True


def test_validate_reference_on_committed_data(capsys):
    failures = validate_reference.validate_dir(common.REFERENCE_DIR)
    meta = json.loads((common.REFERENCE_DIR / "meta.json").read_text(encoding="utf-8"))
    # Spot + consumption grids must always validate; the synthetic PV
    # placeholder is allowed to fail its physical-peak check.
    assert not [f for f in failures if f.startswith(("spot_", "consumption_"))]
    if not meta.get("synthetic", True):
        assert failures == []
