"""Historical day-ahead prices per year (DK1/DK2): the price series of the
historical price-year scenarios and their level/spread statistics
(docs/prisscenarier.md, engine/src/besscalc/historic_prices.py).

Usage:
    python ingestion/price_volatility.py [--years 2021-2025]

Fetches `Elspotprices` (hourly, until 2025-09-30) and `DayAheadPrices`
(15-min, from 2025-10-01) from Energi Data Service, averages 15-min prices to
hourly so every year is measured on the same hourly basis, and writes the
per-year statistics to data/reference/price_volatility.json. The hourly prices
of every year before the reference year (2025, already bundled on its 15-min
grid as spot_dk1/dk2.parquet) are stored as data/reference/spot_history.parquet
(UTC hour, DK1, DK2 in DKK/kWh excl. VAT, exactly as published / 1000); the
engine aligns them onto the reference calendar. Runtime code never calls the
network — only this script does.

Statistics per (area, year), prices in DKK/kWh excl. VAT:
  mean               mean hourly price (level)
  std                standard deviation of all hourly prices
  daily_max_min      mean over days of (max - min) hourly price
  daily_top4_bottom4 mean over days of (mean of the 4 dearest hours - mean of
                     the 4 cheapest hours)
  intraday_std       mean over days of the standard deviation within the day
  negative_share     share of hours with a negative price
For the most recent year the 15-min quarter (Oct-Dec) is also measured on its
native 15-min resolution (`q4_15min`).
"""

from __future__ import annotations

import argparse
import json

import numpy as np
import pandas as pd

from common import DEFAULT_REFERENCE_YEAR, REFERENCE_DIR, TIMEZONE, eds_records

DATASETS = (
    ("Elspotprices", "HourUTC", "SpotPriceDKK"),
    ("DayAheadPrices", "TimeUTC", "DayAheadPriceDKK"),
)
AREAS = ("DK1", "DK2")
HISTORY_FILE = "spot_history.parquet"


def fetch_year(year: int, area: str) -> tuple[pd.Series, pd.Series | None, dict]:
    """(hourly series, native 15-min series or None, coverage) in local time."""
    hourly_parts = []
    quarter = None
    coverage = {}
    for dataset, tcol, dkk in DATASETS:
        records = eds_records(dataset, year, {"PriceArea": [area]}, columns=f"{tcol},{dkk}")
        if not records:
            continue
        df = pd.DataFrame(records).dropna(subset=[dkk])
        ts = pd.to_datetime(df[tcol], utc=True).dt.tz_convert(TIMEZONE)
        s = pd.Series(df[dkk].astype(float).to_numpy() / 1000.0, index=ts).sort_index()
        s = s[~s.index.duplicated(keep="last")]
        coverage[dataset] = f"{s.index.min():%Y-%m-%d %H:%M} .. {s.index.max():%Y-%m-%d %H:%M}"
        if dataset == "DayAheadPrices":
            quarter = s
            s = s.resample("1h").mean().dropna()  # hourly basis for comparability
        hourly_parts.append(s)
    hourly = pd.concat(hourly_parts).sort_index()
    hourly = hourly[~hourly.index.duplicated(keep="first")]  # Elspotprices wins on overlap
    return hourly, quarter, coverage


def spread_stats(s: pd.Series, per_day_top: int) -> dict:
    days = s.groupby(s.index.date)
    top_bottom = days.apply(
        lambda d: np.sort(d.to_numpy())[-per_day_top:].mean()
        - np.sort(d.to_numpy())[:per_day_top].mean()
    )
    return {
        "mean": float(s.mean()),
        "std": float(s.std(ddof=0)),
        "daily_max_min": float((days.max() - days.min()).mean()),
        "daily_top4_bottom4": float(top_bottom.mean()),
        "intraday_std": float(days.std(ddof=0).mean()),
        "negative_share": float((s < 0).mean()),
        "values": int(len(s)),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--years", default="2021-2025")
    args = parser.parse_args()
    first, last = (int(v) for v in args.years.split("-"))

    out: dict = {"unit": "DKK/kWh excl. VAT", "basis": "hourly (15-min averaged to hourly)"}
    history: dict[str, list[pd.Series]] = {area: [] for area in AREAS}
    for area in AREAS:
        out[area] = {}
        for year in range(first, last + 1):
            hourly, quarter, coverage = fetch_year(year, area)
            if quarter is None and year < DEFAULT_REFERENCE_YEAR:
                history[area].append(hourly)
            stats = spread_stats(hourly, 4)
            stats["coverage_local_time"] = coverage
            if quarter is not None:
                # Same quarter on native 15-min resolution: top/bottom 4 hours = 16 quarters.
                stats["q4_15min"] = spread_stats(quarter, 16)
                q4_hourly = hourly[hourly.index >= quarter.index.min()]
                stats["q4_hourly"] = spread_stats(q4_hourly, 4)
            out[area][str(year)] = stats
            print(
                f"{area} {year}: mean {stats['mean']:.3f} std {stats['std']:.3f} "
                f"max-min {stats['daily_max_min']:.3f} top4-bottom4 "
                f"{stats['daily_top4_bottom4']:.3f} intraday std {stats['intraday_std']:.3f} "
                f"neg {100 * stats['negative_share']:.1f}%"
            )
    out["retrieved_at"] = pd.Timestamp.now(tz="UTC").strftime("%Y-%m-%d")
    out["url"] = "https://api.energidataservice.dk/dataset/{Elspotprices,DayAheadPrices}"
    path = REFERENCE_DIR / "price_volatility.json"
    path.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {path}")
    write_history(history)


def write_history(history: dict[str, list[pd.Series]]) -> None:
    """Hourly prices of the historical years, one row per UTC hour."""
    cols = {area: pd.concat(parts).sort_index() for area, parts in history.items() if parts}
    if not cols:
        return
    index = cols[AREAS[0]].index
    for area, s in cols.items():
        if not s.index.equals(index):
            raise SystemExit(f"{area} history has other hours than {AREAS[0]}")
        if s.index.to_series().diff().dropna().ne(pd.Timedelta(hours=1)).any():
            raise SystemExit(f"{area} history has gaps or duplicate hours")
    df = pd.DataFrame({"timestamp": index.tz_convert("UTC"), **{a: s.to_numpy() for a, s in cols.items()}})
    path = REFERENCE_DIR / HISTORY_FILE
    # Byte-stream-split floats compress ~25 % better than the default encoding.
    df.to_parquet(path, index=False, compression="zstd", compression_level=19,
                  use_dictionary=False, use_byte_stream_split=list(cols))
    print(f"wrote {path} ({len(df)} hours, {path.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
