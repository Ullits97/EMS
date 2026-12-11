"""Fetch hourly capacity (reservation) prices for the Danish ancillary-service
markets from Energi Data Service and save them on the 15-min reference grid.

Usage:
    python ingestion/fetch_ancillary.py [--year 2025] [--trend-years 2024 2026]

Produces
  * data/reference/ancillary_prices.parquet: [timestamp, <market columns>] in
    DKK per MW per hour, held flat over the four 15-min steps of each hour, on
    the same Europe/Copenhagen index as the spot data (reference year);
  * data/reference/ancillary_meta.json: source, retrieval date, gaps filled,
    and the yearly averages used for the year-1 price scale (2026 to date
    vs. the reference year) and docs/systemydelser.md.

Datasets (all Energinet, see docs/systemydelser.md):
  FcrDK1               FCR DK1 (CESA), FCRdk_DKK, hourly                -> fcr_dk1
  FcrNdDK2             FCR-N / FCR-D up / FCR-D down, DK2, auction
                       "Total" (volume-weighted D-1 early + late), EUR  -> fcr_n_dk2,
                       converted at the ERM II central rate             fcr_d_up_dk2,
                                                                        fcr_d_down_dk2
  AfrrReservesNordic   aFRR capacity, Up/DownPriceDKK, DK1/DK2          -> afrr_*_dk1/dk2
  mFRRCapacityMarket   mFRR capacity (daily auction), UpPriceDKK        -> mfrr_up_dk1/dk2

Runtime code never calls the network; only this script does.
"""

from __future__ import annotations

import argparse
import json

import numpy as np
import pandas as pd

from common import (
    DEFAULT_REFERENCE_YEAR,
    REFERENCE_DIR,
    eds_records,
    reference_index,
    to_reference_grid,
    write_reference,
)

EUR_DKK = 7.46038  # ERM II central rate (FcrNdDK2 publishes EUR only)

# column -> (dataset, time column, value column, filter, EUR?)
MARKETS: dict[str, tuple[str, str, str, dict, bool]] = {
    "fcr_dk1": ("FcrDK1", "HourUTC", "FCRdk_DKK", {}, False),
    "fcr_n_dk2": (
        "FcrNdDK2",
        "HourUTC",
        "PriceTotalEUR",
        {"PriceArea": ["DK2"], "AuctionType": ["Total"], "ProductName": ["FCR-N"]},
        True,
    ),
    "fcr_d_up_dk2": (
        "FcrNdDK2",
        "HourUTC",
        "PriceTotalEUR",
        {"PriceArea": ["DK2"], "AuctionType": ["Total"], "ProductName": ["FCR-D upp"]},
        True,
    ),
    "fcr_d_down_dk2": (
        "FcrNdDK2",
        "HourUTC",
        "PriceTotalEUR",
        {"PriceArea": ["DK2"], "AuctionType": ["Total"], "ProductName": ["FCR-D ned"]},
        True,
    ),
    "afrr_up_dk1": ("AfrrReservesNordic", "TimeUTC", "UpPriceDKK", {"PriceArea": ["DK1"]}, False),
    "afrr_down_dk1": (
        "AfrrReservesNordic",
        "TimeUTC",
        "DownPriceDKK",
        {"PriceArea": ["DK1"]},
        False,
    ),
    "afrr_up_dk2": ("AfrrReservesNordic", "TimeUTC", "UpPriceDKK", {"PriceArea": ["DK2"]}, False),
    "afrr_down_dk2": (
        "AfrrReservesNordic",
        "TimeUTC",
        "DownPriceDKK",
        {"PriceArea": ["DK2"]},
        False,
    ),
    "mfrr_up_dk1": ("mFRRCapacityMarket", "TimeUTC", "UpPriceDKK", {"PriceArea": ["DK1"]}, False),
    "mfrr_up_dk2": ("mFRRCapacityMarket", "TimeUTC", "UpPriceDKK", {"PriceArea": ["DK2"]}, False),
}


def hourly_series(column: str, year: int) -> pd.Series:
    """DKK/MW/h per UTC hour of the local calendar year (may have gaps)."""
    dataset, tcol, vcol, flt, eur = MARKETS[column]
    records = eds_records(dataset, year, flt or None, columns=f"{tcol},{vcol}")
    if not records:
        return pd.Series(dtype=float)
    df = pd.DataFrame(records).dropna(subset=[vcol])
    ts = pd.to_datetime(df[tcol], utc=True)
    values = df[vcol].astype(float).to_numpy() * (EUR_DKK if eur else 1.0)
    series = pd.Series(values, index=ts).sort_index()
    return series[~series.index.duplicated(keep="last")]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--year", type=int, default=DEFAULT_REFERENCE_YEAR)
    parser.add_argument("--trend-years", type=int, nargs="*", default=[2024, 2026])
    args = parser.parse_args()

    idx = reference_index(args.year)
    retrieved = pd.Timestamp.now(tz="UTC")
    columns: dict[str, np.ndarray] = {}
    filled: dict[str, int] = {}
    averages: dict[str, dict[str, float]] = {}
    monthly: dict[str, dict[str, float]] = {}
    for column in MARKETS:
        series = hourly_series(column, args.year)
        grid = to_reference_grid(series, idx, 60)
        gaps = int(grid.isna().sum())
        # Rare missing hours: hold the previous hour (then the next one).
        grid = grid.ffill().bfill().fillna(0.0)
        filled[column] = gaps // 4
        columns[column] = grid.to_numpy()
        per_year = {str(args.year): float(series.mean()) if len(series) else 0.0}
        months = {}
        for year in args.trend_years:
            s = hourly_series(column, year)
            s = s[s.index <= retrieved]
            if len(s):
                per_year[str(year)] = float(s.mean())
                if year > args.year:
                    per_year[f"{year}_hours"] = int(len(s))
            for key, value in s.groupby(s.index.strftime("%Y-%m")).mean().items():
                months[key] = round(float(value), 2)
        for key, value in series.groupby(series.index.strftime("%Y-%m")).mean().items():
            months[key] = round(float(value), 2)
        averages[column] = {
            k: (round(v, 3) if isinstance(v, float) else v) for k, v in per_year.items()
        }
        monthly[column] = dict(sorted(months.items()))
        print(f"{column}: {averages[column]} (filled {filled[column]} h)")

    df = pd.DataFrame({"timestamp": idx, **columns})
    write_reference(df, "ancillary_prices.parquet")
    meta = {
        "reference_year": args.year,
        "unit": "DKK per MW per hour (capacity/availability payment, marginal price)",
        "source": "Energi Data Service (Energinet): FcrDK1, FcrNdDK2, AfrrReservesNordic, "
        "mFRRCapacityMarket",
        "url": "https://api.energidataservice.dk/dataset/{FcrDK1,FcrNdDK2,AfrrReservesNordic,"
        "mFRRCapacityMarket}",
        "eur_dkk": EUR_DKK,
        "fcr_nd_auction": "Total (volume-weighted D-1 early + D-1 late)",
        "retrieved_at": retrieved.strftime("%Y-%m-%d"),
        "hours_filled": filled,
        "yearly_average_dkk_mw_h": averages,
        "monthly_average_dkk_mw_h": monthly,
    }
    path = REFERENCE_DIR / "ancillary_meta.json"
    path.write_text(json.dumps(meta, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {path}")


if __name__ == "__main__":
    main()
