"""Historical day-ahead price years mapped onto the reference calendar: the
price series of the price-year scenarios (price_scenarios.py,
docs/prisscenarier.md).

Source: data/reference/spot_history.parquet (hourly Elspotprices 2021-2024
from Energi Data Service, written by ingestion/price_volatility.py). The
reference year (2025) is the bundled 15-min reference series itself.

Calendar alignment (`aligned_year`): reference day i (0-based within the
reference year) takes the prices of day i + s of the historical year, where
the whole-day shift s in -3..+3 makes the weekdays match (Monday onto Monday;
2021: -2, 2022: -3, 2023: +3, 2024: +2 onto 2025). Days that fall outside the
historical year wrap by one week (same weekday). Within a day the price of the
same local wall-clock hour is used; the repeated hour of an October DST day
takes the matching occurrence (the first one again when the source day has
only one), and the hour missing on a March DST source day takes the preceding
hour's price. Hourly prices are held flat over the four 15-min slots of the
reference grid. Leap day 29 February 2024 is simply one more source day; day
indices (not dates) are aligned, so after it the dates drift by one day.

Level normalisation (`scenario_spot`): every historical year is multiplied by
mean(reference) / mean(aligned year), simple (time-weighted) means over all
15-min slots of the reference year. The year keeps its own pattern and its
relative intraday spreads, but has the reference year's mean price, so the
scenarios differ in price pattern and volatility, not in price level.
"""

from __future__ import annotations

from functools import lru_cache

import numpy as np
import pandas as pd

from .data import DataError, TIMEZONE, _parquet_path, _read_parquet_cached, load_spot

HISTORY_FILE = "spot_history.parquet"


def history_token() -> tuple:
    """Identity of the history file (path, mtime, size) for cache keys."""
    from .data import data_dir

    path = data_dir() / HISTORY_FILE
    try:
        st = path.stat()
        return (str(path), st.st_mtime_ns, st.st_size)
    except OSError:
        return (str(path), None, None)


def weekday_shift(year: int, reference_year: int) -> int:
    """Whole days s in -3..+3 such that day s of `year` has the weekday of
    day 0 of `reference_year`."""
    wd_ref = pd.Timestamp(f"{reference_year}-01-01").weekday()
    wd_src = pd.Timestamp(f"{year}-01-01").weekday()
    return (wd_ref - wd_src + 3) % 7 - 3


def _wall_clock(index: pd.DatetimeIndex) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(day of year 0-based, local hour, occurrence 0/1 of a repeated hour)."""
    local = index.tz_convert(TIMEZONE)
    year0 = pd.Timestamp(f"{local[0].year}-01-01")
    days = (local.tz_localize(None).normalize() - year0).days.to_numpy()
    hours = local.hour.to_numpy()
    utc_hour = index.tz_convert("UTC").floor("h").asi8
    key = days * 24 + hours
    first = pd.Series(utc_hour).groupby(key).transform("min").to_numpy()
    occurrence = (utc_hour != first).astype(int)
    return days, hours, occurrence


@lru_cache(maxsize=4)
def _history(token: tuple) -> pd.DataFrame:
    path = _parquet_path(HISTORY_FILE, "price_volatility.py")
    st = path.stat()
    df = _read_parquet_cached(str(path), st.st_mtime_ns, st.st_size)
    ts = pd.DatetimeIndex(df["timestamp"])
    ts = ts.tz_localize("UTC") if ts.tz is None else ts.tz_convert("UTC")
    return df.set_index(ts.tz_convert(TIMEZONE)).drop(columns="timestamp").sort_index()


def history_years(token: tuple | None = None) -> list[int]:
    try:
        df = _history(token or history_token())
    except DataError:
        return []
    return sorted({int(y) for y in df.index.year})


def _year_table(hourly: pd.Series, year: int) -> np.ndarray:
    """Prices by [day of year, local hour, occurrence], gaps filled (module doc)."""
    n_days = 366 if pd.Timestamp(f"{year}-12-31").dayofyear == 366 else 365
    table = np.full((n_days, 24, 2), np.nan)
    days, hours, occ = _wall_clock(hourly.index)
    table[days, hours, occ] = hourly.to_numpy(dtype=float)
    second = np.isnan(table[:, :, 1])
    table[:, :, 1][second] = table[:, :, 0][second]  # single occurrence: reuse it
    for d, h in zip(*np.nonzero(np.isnan(table[:, :, 0]))):  # March DST hour
        table[d, h, :] = table[d, h - 1, 1] if h > 0 else table[d - 1, 23, 1]
    if np.isnan(table).any():
        raise DataError(f"spot history {year} has missing hours")
    return table


@lru_cache(maxsize=16)
def aligned_year(area: str, year: int, token: tuple) -> np.ndarray:
    """Historical `year` of `area` on the 15-min reference index (not normalised)."""
    spot = load_spot(area)
    df = _history(token)
    if area not in df.columns:
        raise DataError(f"{HISTORY_FILE} has no column {area!r}")
    hourly = df.loc[df.index.year == year, area]
    if hourly.empty:
        raise DataError(f"{HISTORY_FILE} has no prices for {year}")
    table = _year_table(hourly, year)
    ref_days, ref_hours, ref_occ = _wall_clock(spot.index)
    s = weekday_shift(year, int(spot.index[0].year))
    src = ref_days + s
    src = np.where(src < 0, src + 7, src)
    src = np.where(src >= len(table), src - 7, src)
    out = table[src, ref_hours, ref_occ]
    out.setflags(write=False)
    return out


@lru_cache(maxsize=16)
def scenario_spot(area: str, year: int, token: tuple) -> tuple[pd.Series, float]:
    """(spot series of the price-year scenario, normalisation factor).

    The reference year is the reference series itself (factor 1)."""
    spot = load_spot(area)
    if year == int(spot.index[0].year):
        return spot, 1.0
    aligned = aligned_year(area, year, token)
    factor = float(spot.to_numpy(dtype=float).mean() / aligned.mean())
    return pd.Series(aligned * factor, index=spot.index, name=spot.name), factor


def daily_spread(values: np.ndarray, day_starts: np.ndarray, top: int = 4) -> float:
    """Mean over local days of (mean of the `top` dearest - mean of the `top`
    cheapest hours), on hourly means of the 15-min grid."""
    hourly = values.reshape(-1, 4).mean(axis=1)
    bounds = [int(s) // 4 for s in day_starts] + [len(hourly)]
    spreads = [
        np.sort(hourly[lo:hi])[-top:].mean() - np.sort(hourly[lo:hi])[:top].mean()
        for lo, hi in zip(bounds[:-1], bounds[1:])
    ]
    return float(np.mean(spreads))


def year_stats(area: str, year: int, token: tuple) -> dict:
    """Level and spread of a scenario series (DKK/kWh excl. VAT, hourly basis)."""
    from .simulate import _reference_inputs, _reference_token

    spot, factor = scenario_spot(area, year, token)
    values = spot.to_numpy(dtype=float)
    starts = _reference_inputs(area, _reference_token(area))[1]
    raw = values / factor
    return {
        "normalisation_factor": factor,
        "mean_raw": float(raw.mean()),
        "mean": float(values.mean()),
        "daily_spread_raw": daily_spread(raw, starts),
        "daily_spread": daily_spread(values, starts),
        "negative_share": float((values < 0).mean()),
    }


def main() -> None:  # pragma: no cover - prints the table of docs/prisscenarier.md
    token = history_token()
    ref = int(load_spot("DK1").index[0].year)
    for area in ("DK1", "DK2"):
        for year in [*history_years(token), ref]:
            s = year_stats(area, year, token)
            shift = weekday_shift(year, ref)
            print(
                f"{area} {year}: shift {shift:+d} mean {s['mean_raw']:.3f} -> {s['mean']:.3f} "
                f"factor {s['normalisation_factor']:.3f} spread {s['daily_spread_raw']:.3f} -> "
                f"{s['daily_spread']:.3f} negative {100 * s['negative_share']:.1f} %"
            )


if __name__ == "__main__":  # pragma: no cover
    main()
