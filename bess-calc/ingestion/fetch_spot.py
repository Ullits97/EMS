"""Fetch one full calendar year of day-ahead spot prices from Energi Data
Service and save as reference Parquet (SPEC §6.1).

Usage:
    python ingestion/fetch_spot.py [--year 2025]

Produces data/reference/spot_dk1.parquet and spot_dk2.parquet with columns
[timestamp, price_dkk_per_kwh] on a uniform 15-min Europe/Copenhagen index.
Runtime code never calls the network — only this script does.

Energi Data Service changed datasets when the Nordic day-ahead market moved
to 15-minute MTU on 2025-10-01:
  * `Elspotprices` (hourly, HourUTC/SpotPriceDKK) is discontinued after
    2025-09-30 (last hour 2025-09-30 23:00 local).
  * `DayAheadPrices` (15-min, TimeUTC/DayAheadPriceDKK) starts 2025-10-01.
Both are queried for the requested year; where both have data the 15-min
DayAheadPrices win. Hourly prices are held flat over their four 15-min steps.
"""

from __future__ import annotations

import argparse

import numpy as np
import pandas as pd

from common import (
    DEFAULT_REFERENCE_YEAR,
    eds_records,
    reference_index,
    to_reference_grid,
    update_meta,
    write_reference,
)

# (dataset, time column, DKK/MWh column, EUR/MWh column, step minutes)
DATASETS = (
    ("Elspotprices", "HourUTC", "SpotPriceDKK", "SpotPriceEUR", 60),
    ("DayAheadPrices", "TimeUTC", "DayAheadPriceDKK", "DayAheadPriceEUR", 15),
)


def fetch_area(year: int, area: str) -> tuple[pd.DataFrame, dict]:
    idx = reference_index(year)
    combined = pd.Series(np.nan, index=idx)
    coverage: dict[str, str] = {}
    for dataset, tcol, dkk, eur, step in DATASETS:
        records = eds_records(
            dataset, year, {"PriceArea": [area]}, columns=f"{tcol},{dkk},{eur}"
        )
        if not records:
            continue
        df = pd.DataFrame(records)
        n_missing_dkk = int(df[dkk].isna().sum())
        if n_missing_dkk:
            raise SystemExit(f"{dataset} {area}: {n_missing_dkk} records without a DKK price")
        ts = pd.to_datetime(df[tcol], utc=True)
        series = pd.Series(df[dkk].astype(float).to_numpy() / 1000.0, index=ts)  # DKK/MWh -> /kWh
        on_grid = to_reference_grid(series, idx, step)
        combined = on_grid.combine_first(combined) if step == 15 else combined.combine_first(on_grid)
        local = ts.dt.tz_convert("Europe/Copenhagen")
        coverage[dataset] = f"{local.min():%Y-%m-%d %H:%M} .. {local.max():%Y-%m-%d %H:%M} ({step} min)"
        print(f"  {dataset} {area}: {len(df)} records, {coverage[dataset]}")

    if combined.isna().any():
        gaps = combined[combined.isna()].index[:5]
        raise SystemExit(f"{combined.isna().sum()} gaps in {area} {year}, e.g. {list(gaps)}")
    return pd.DataFrame({"timestamp": idx, "price_dkk_per_kwh": combined.to_numpy()}), coverage


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--year", type=int, default=DEFAULT_REFERENCE_YEAR)
    args = parser.parse_args()

    coverage = {}
    for area in ("DK1", "DK2"):
        df, coverage = fetch_area(args.year, area)
        p = df["price_dkk_per_kwh"]
        print(f"{area} {args.year}: mean {p.mean():.3f} min {p.min():.3f} max {p.max():.3f} "
              f"DKK/kWh, negative {100 * (p < 0).mean():.1f}% of steps")
        write_reference(df, f"spot_{area.lower()}.parquet")

    datasets = " + ".join(coverage)
    update_meta(
        reference_year=args.year,
        spot_source=f"Energi Data Service, day-ahead spotpriser ({datasets})",
        spot_synthetic=False,
        spot_detail={
            "url": "https://api.energidataservice.dk/dataset/{Elspotprices,DayAheadPrices}",
            "coverage_local_time": coverage,
            "unit": "DKK/kWh excl. VAT, as published (DKK/MWh / 1000)",
            "resolution": "hourly held flat over 4 x 15 min until 2025-09-30; native 15 min after",
            "retrieved_at": pd.Timestamp.now(tz="UTC").strftime("%Y-%m-%d"),
        },
    )


if __name__ == "__main__":
    main()
