"""Validation + resampling helpers for downloaded reference data.

Pure functions (no network, no file I/O) shared by fetch_spot.py,
fetch_pv.py and validate_reference.py, unit-tested in
engine/tests/test_ingestion_validation.py with fabricated DataFrames.

Conventions:
- Raw downloads are indexed in UTC (unambiguous across DST).
- The reference grid is the uniform 15-min Europe/Copenhagen index over one
  local calendar year (common.reference_index): 35,040 steps, 35,136 in leap
  years. DST does not change the count — the spring-forward day has 92
  slots, the fall-back day 100.
- Hourly sources have 8,760 (8,784) hours per local year and are upsampled:
  prices repeat per quarter, energies are split in four.
"""

from __future__ import annotations

import calendar

import numpy as np
import pandas as pd

from common import TIMEZONE, reference_index

# Plausible bounds for Danish day-ahead prices, DKK/kWh (harmonised EU
# clearing limits are roughly -500..+4,000-5,000 EUR/MWh).
SPOT_MIN_DKK_KWH = -5.0
SPOT_MAX_DKK_KWH = 40.0
SPOT_MEAN_RANGE_DKK_KWH = (0.02, 5.0)  # annual mean
# PV, kWh per kWp
PV_MAX_KWH_PER_KWP_15MIN = 0.3  # 1.2 kW/kWp peak, generous for cold+clear edge-of-cloud
PV_ANNUAL_RANGE = (600.0, 1400.0)
PV_NIGHT_SHARE_MAX = 0.005  # share of annual yield produced 00:00-03:00 local
# Production-weighted local clock time of a south-facing array. Solar noon in
# DK (8-15E) is ~12:00-12:30 CET / 13:00-13:30 CEST, energy-weighted towards
# summer, so a 1 h UTC/local slip falls outside this window.
PV_SOUTH_CENTROID_RANGE = (12.5, 13.8)


class ValidationError(ValueError):
    """A download failed a validation check; nothing is written."""


# --------------------------------------------------------------------------
# Counts / windows
# --------------------------------------------------------------------------


def expected_hours(year: int) -> int:
    return 8784 if calendar.isleap(year) else 8760


def expected_quarter_hours(year: int) -> int:
    return expected_hours(year) * 4


def local_year_window_utc(year: int) -> tuple[pd.Timestamp, pd.Timestamp]:
    """[start, end) in UTC of the local (Europe/Copenhagen) calendar year."""
    start = pd.Timestamp(f"{year}-01-01 00:00", tz=TIMEZONE).tz_convert("UTC")
    end = pd.Timestamp(f"{year + 1}-01-01 00:00", tz=TIMEZONE).tz_convert("UTC")
    return start, end


# --------------------------------------------------------------------------
# Timestamps
# --------------------------------------------------------------------------


def parse_utc(values) -> pd.DatetimeIndex:
    """Parse source timestamps that are UTC (naive or with offset)."""
    return pd.DatetimeIndex(pd.to_datetime(values, utc=True))


def localize_naive_local(values) -> pd.DatetimeIndex:
    """Parse naive Danish local timestamps (e.g. EDS `HourDK`) in source order.

    The repeated fall-back hour is disambiguated by order (`infer`); a
    timestamp inside the spring-forward gap is an error, not silently shifted.
    """
    idx = pd.DatetimeIndex(pd.to_datetime(values))
    if idx.tz is not None:
        return idx.tz_convert(TIMEZONE)
    try:
        return idx.tz_localize(TIMEZONE, ambiguous="infer", nonexistent="raise")
    except Exception as exc:  # pytz/zoneinfo raise different types
        raise ValidationError(f"Cannot localize local timestamps across DST: {exc}") from exc


def _step(freq: str) -> pd.Timedelta:
    return pd.Timedelta(freq)


def validate_raw_series(series: pd.Series, year: int, freq: str, name: str) -> pd.Series:
    """Crop a UTC-indexed raw series to the local-year window and check it.

    `freq` is "1h" or "15min". Checks: tz-aware, no duplicate timestamps,
    timestamps on the step grid, exact row count, no gaps, no NaN.
    Returns the cropped, sorted series.
    """
    idx = series.index
    if not isinstance(idx, pd.DatetimeIndex) or idx.tz is None:
        raise ValidationError(f"{name}: index must be tz-aware timestamps (UTC)")
    series = series.tz_convert("UTC").sort_index()
    dupes = series.index[series.index.duplicated()]
    if len(dupes):
        raise ValidationError(f"{name}: {len(dupes)} duplicate timestamps, first {dupes[0]}")
    step = _step(freq)
    off_grid = series.index[(series.index - series.index.normalize()) % step != pd.Timedelta(0)]
    if len(off_grid):
        raise ValidationError(f"{name}: timestamps not on the {freq} grid, first {off_grid[0]}")
    start, end = local_year_window_utc(year)
    series = series[(series.index >= start) & (series.index < end)]
    expected = int((end - start) / step)
    if len(series) != expected:
        full = pd.date_range(start, end, freq=step, inclusive="left")
        missing = full.difference(series.index)
        where = f"; first missing {missing[0]}" if len(missing) else ""
        raise ValidationError(
            f"{name}: {len(series)} rows at {freq} for {year}, expected {expected}{where}"
        )
    if series.isna().any():
        raise ValidationError(
            f"{name}: {int(series.isna().sum())} missing values, first at "
            f"{series.index[series.isna().to_numpy()][0]}"
        )
    return series


# --------------------------------------------------------------------------
# Resampling
# --------------------------------------------------------------------------


def expand_hourly(series: pd.Series, mode: str) -> pd.Series:
    """Hourly -> 15-min. mode "repeat" (prices: value holds for the hour)
    or "split" (energies: kWh/h divided over four quarters)."""
    if mode not in ("repeat", "split"):
        raise ValueError(mode)
    idx = series.index.repeat(4) + pd.to_timedelta(np.tile([0, 15, 30, 45], len(series)), "min")
    vals = np.repeat(series.to_numpy(dtype=float), 4)
    if mode == "split":
        vals = vals / 4.0
    return pd.Series(vals, index=idx, name=series.name)


def combine_resolutions(
    hourly: pd.Series | None, quarter: pd.Series | None, year: int, name: str
) -> pd.Series:
    """Merge an hourly and a 15-min UTC price source (EDS switched from hourly
    Elspotprices to 15-min DayAheadPrices in 2025) onto one 15-min UTC
    series over the local year; 15-min values win where both exist."""
    start, end = local_year_window_utc(year)
    parts = []
    if quarter is not None and len(quarter):
        q = quarter.tz_convert("UTC").sort_index()
        if q.index.duplicated().any():
            raise ValidationError(f"{name}: duplicate 15-min timestamps")
        parts.append(q[(q.index >= start) & (q.index < end)])
    if hourly is not None and len(hourly):
        h = hourly.tz_convert("UTC").sort_index()
        if h.index.duplicated().any():
            raise ValidationError(f"{name}: duplicate hourly timestamps")
        parts.append(expand_hourly(h, "repeat"))
    if not parts:
        raise ValidationError(f"{name}: no data returned for {year}")
    combined = parts[0]
    for p in parts[1:]:
        combined = combined.combine_first(p)
    return validate_raw_series(combined, year, "15min", name)


def to_reference_grid(series_utc_15min: pd.Series, year: int, name: str) -> pd.Series:
    """15-min UTC series -> Europe/Copenhagen reference grid, verified equal
    to common.reference_index(year)."""
    local = series_utc_15min.tz_convert(TIMEZONE)
    validate_reference_grid(local, year, name)
    return local


def map_profile_to_year(hourly_utc: pd.Series, year: int, name: str) -> pd.Series:
    """Map a one-year hourly UTC profile from another year (PVGIS series)
    onto the local-year window of `year` by UTC (month, day, hour).

    Source Feb 29 is dropped for non-leap targets; a leap target without a
    source Feb 29 reuses Feb 28. Keeping UTC hours aligned preserves solar
    time (mapping by row position would shift PV by the 1-2 h UTC offset).
    """
    src = hourly_utc.tz_convert("UTC")
    src.index = src.index.floor("h")  # PVGIS stamps hours at HH:10
    if src.index.duplicated().any():
        raise ValidationError(f"{name}: duplicate hours in source profile")
    src_year = int(src.index[len(src) // 2].year)
    if len(src) != expected_hours(src_year):
        raise ValidationError(
            f"{name}: source has {len(src)} hours, expected {expected_hours(src_year)} "
            f"for {src_year}"
        )
    key = pd.MultiIndex.from_arrays([src.index.month, src.index.day, src.index.hour])
    lookup = pd.Series(src.to_numpy(dtype=float), index=key)

    start, end = local_year_window_utc(year)
    target = pd.date_range(start, end, freq="1h", inclusive="left")
    months, days = target.month.to_numpy(), target.day.to_numpy().copy()
    has_feb29 = ((src.index.month == 2) & (src.index.day == 29)).any()
    if not has_feb29:
        days[(months == 2) & (days == 29)] = 28
    tkey = pd.MultiIndex.from_arrays([months, days, target.hour])
    values = lookup.reindex(tkey).to_numpy()
    if np.isnan(values).any():
        raise ValidationError(f"{name}: source profile does not cover every hour of {year}")
    return pd.Series(values, index=target, name=name)


# --------------------------------------------------------------------------
# Grid + value checks
# --------------------------------------------------------------------------


def validate_reference_grid(series: pd.Series, year: int, name: str) -> None:
    """Exact 15-min local-year grid: count, no gaps/dupes, DST day lengths."""
    idx = series.index
    n_exp = expected_quarter_hours(year)
    if len(series) != n_exp:
        raise ValidationError(f"{name}: {len(series)} rows, expected {n_exp} for {year}")
    if not isinstance(idx, pd.DatetimeIndex) or idx.tz is None:
        raise ValidationError(f"{name}: index must be tz-aware")
    if not idx.equals(reference_index(year)):
        diffs = pd.Series(idx[1:] - idx[:-1]).value_counts()
        raise ValidationError(
            f"{name}: index differs from the uniform 15-min {TIMEZONE} grid for {year} "
            f"(step counts: {dict(diffs)})"
        )
    check_dst_days(idx, year, name)
    vals = series.to_numpy(dtype=float)
    if not np.isfinite(vals).all():
        raise ValidationError(f"{name}: {int((~np.isfinite(vals)).sum())} NaN/inf values")


def _last_sunday(year: int, month: int) -> int:
    last = calendar.monthrange(year, month)[1]
    return last - (calendar.weekday(year, month, last) + 1) % 7


def check_dst_days(index: pd.DatetimeIndex, year: int, name: str) -> None:
    """EU DST: last Sunday of March has 23 h (92 slots), of October 25 h (100)."""
    local = index.tz_convert(TIMEZONE)
    per_day = pd.Series(1, index=local.date).groupby(level=0).size()
    for month, slots in ((3, 92), (10, 100)):
        day = pd.Timestamp(year, month, _last_sunday(year, month)).date()
        got = int(per_day.get(day, 0))
        if got != slots:
            raise ValidationError(f"{name}: {day} has {got} slots, expected {slots} (DST)")
    normal = per_day.drop(
        [pd.Timestamp(year, m, _last_sunday(year, m)).date() for m in (3, 10)], errors="ignore"
    )
    if (normal != 96).any():
        bad = normal[normal != 96]
        raise ValidationError(f"{name}: {len(bad)} days without 96 slots, first {bad.index[0]}")


def dkk_per_mwh_to_dkk_per_kwh(values):
    """Energi Data Service publishes DKK/MWh; the engine uses DKK/kWh."""
    return values / 1000.0


def validate_spot_values(series: pd.Series, name: str) -> dict:
    """Plausible DKK/kWh range and annual mean; flags DKK/MWh unit mix-ups."""
    vals = series.to_numpy(dtype=float)
    mean = float(vals.mean())
    if abs(mean) > 20:
        raise ValidationError(
            f"{name}: mean {mean:.1f} looks like DKK/MWh — convert to DKK/kWh (/1000)"
        )
    lo, hi = float(vals.min()), float(vals.max())
    if lo < SPOT_MIN_DKK_KWH or hi > SPOT_MAX_DKK_KWH:
        raise ValidationError(
            f"{name}: prices {lo:.3f}..{hi:.3f} DKK/kWh outside plausible "
            f"[{SPOT_MIN_DKK_KWH}, {SPOT_MAX_DKK_KWH}]"
        )
    if not SPOT_MEAN_RANGE_DKK_KWH[0] <= mean <= SPOT_MEAN_RANGE_DKK_KWH[1]:
        raise ValidationError(f"{name}: annual mean {mean:.3f} DKK/kWh implausible")
    if float(vals.std()) < 1e-6:
        raise ValidationError(f"{name}: prices are constant")
    return {"rows": len(vals), "min": lo, "mean": mean, "max": hi}


def validate_pv_values(series: pd.Series, name: str, south_facing: bool = False) -> dict:
    """kWh/kWp per 15-min: non-negative, below peak bound, plausible annual
    yield, dark at night, and (south) centred on local solar noon."""
    vals = series.to_numpy(dtype=float)
    if vals.min() < -1e-9:
        raise ValidationError(f"{name}: negative production {vals.min():.4f}")
    if vals.max() > PV_MAX_KWH_PER_KWP_15MIN:
        raise ValidationError(
            f"{name}: max {vals.max():.3f} kWh/kWp per 15 min — not split from hourly "
            "(/4) or not per kWp?"
        )
    annual = float(vals.sum())
    if not PV_ANNUAL_RANGE[0] <= annual <= PV_ANNUAL_RANGE[1]:
        raise ValidationError(f"{name}: annual yield {annual:.0f} kWh/kWp implausible")
    local = series.index.tz_convert(TIMEZONE)
    hours = local.hour.to_numpy()
    night = float(vals[hours < 3].sum()) / annual
    if night > PV_NIGHT_SHARE_MAX:
        raise ValidationError(f"{name}: {night:.1%} of yield between 00-03 local — time shift?")
    report = {"annual_kwh_per_kwp": annual, "max": float(vals.max())}
    if south_facing:
        clock = hours + local.minute.to_numpy() / 60.0 + 0.125  # mid-slot
        centroid = float((clock * vals).sum() / annual)
        lo, hi = PV_SOUTH_CENTROID_RANGE
        if not lo <= centroid <= hi:
            raise ValidationError(
                f"{name}: production centred at {centroid:.2f} h local, expected "
                f"{lo}-{hi} — UTC/local mix-up?"
            )
        report["centroid_local_hour"] = centroid
    return report


def validate_spot_frame(df: pd.DataFrame, year: int, name: str) -> dict:
    """Validate a spot reference DataFrame [timestamp, price_dkk_per_kwh]."""
    s = _frame_series(df, "price_dkk_per_kwh", name)
    validate_reference_grid(s, year, name)
    return validate_spot_values(s, name)


def validate_pv_frame(df: pd.DataFrame, year: int, name: str = "pv_profiles") -> dict:
    """Validate pv_profiles [timestamp, kwh_per_kwp_<orientation>...]."""
    cols = [c for c in df.columns if c.startswith("kwh_per_kwp_")]
    if not cols:
        raise ValidationError(f"{name}: no kwh_per_kwp_* columns")
    report = {}
    for col in cols:
        s = _frame_series(df, col, f"{name}.{col}")
        validate_reference_grid(s, year, f"{name}.{col}")
        report[col] = validate_pv_values(s, f"{name}.{col}", south_facing=col.endswith("_s"))
    return report


def _frame_series(df: pd.DataFrame, col: str, name: str) -> pd.Series:
    if "timestamp" not in df.columns or col not in df.columns:
        raise ValidationError(f"{name}: needs columns 'timestamp' and {col!r}")
    ts = pd.DatetimeIndex(df["timestamp"])
    if ts.tz is None:
        raise ValidationError(f"{name}: timestamps are naive — store tz-aware")
    return pd.Series(df[col].to_numpy(dtype=float), index=ts.tz_convert(TIMEZONE), name=col)
