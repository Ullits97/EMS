"""Fetch one full calendar year of day-ahead spot prices from Energi Data
Service, validate, and save as reference Parquet (SPEC §6.1).

Usage:
    python ingestion/fetch_spot.py [--year 2025]

Produces data/reference/spot_dk1.parquet and spot_dk2.parquet with columns
[timestamp, price_dkk_per_kwh] on a uniform 15-min Europe/Copenhagen index,
and records provenance in data/reference/meta.json (synthetic: false only
once PV is real too). Runtime code never calls the network — only this script.

Sources: EDS publishes hourly prices in `Elspotprices` (HourUTC,
SpotPriceDKK) up to the switch to 15-min day-ahead products, and 15-min
prices in `DayAheadPrices` (TimeUTC, DayAheadPriceDKK) after it (Oct 2025).
Both are fetched and merged (15-min wins). Prices are DKK/MWh at source and
converted to DKK/kWh. Nothing is written unless BOTH areas pass validation
(row counts, gaps, DST, units, plausible range — see validation.py). Raw
responses are kept in data/raw/ (gitignored) for audit.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone

import pandas as pd

from common import DEFAULT_REFERENCE_YEAR, RAW_DIR, update_meta, write_reference
from validation import (
    ValidationError,
    combine_resolutions,
    dkk_per_mwh_to_dkk_per_kwh,
    local_year_window_utc,
    parse_utc,
    to_reference_grid,
    validate_spot_values,
)

API_BASE = "https://api.energidataservice.dk/dataset"
AREAS = ("DK1", "DK2")


# (dataset, UTC time column, DKK/MWh price column, resolution)
DATASETS = (
    ("Elspotprices", "HourUTC", "SpotPriceDKK", "1h"),
    ("DayAheadPrices", "TimeUTC", "DayAheadPriceDKK", "15min"),
)


def build_url(dataset: str, year: int, area: str, time_col: str, price_col: str) -> str:
    # Pad one day either side; the exact local-year window is cut in code
    # (start/end interpretation across tz is then irrelevant).
    start, end = local_year_window_utc(year)
    params = {
        "start": (start - pd.Timedelta(days=1)).strftime("%Y-%m-%dT%H:%M"),
        "end": (end + pd.Timedelta(days=1)).strftime("%Y-%m-%dT%H:%M"),
        "filter": json.dumps({"PriceArea": [area]}),
        "columns": f"{time_col},{price_col}",
        "timezone": "utc",
        "limit": 0,
    }
    return f"{API_BASE}/{dataset}?{urllib.parse.urlencode(params)}"


def http_get_json(url: str, retries: int = 3) -> dict:
    for attempt in range(1, retries + 1):
        try:
            with urllib.request.urlopen(url, timeout=120) as resp:
                return json.load(resp)
        except Exception as exc:  # noqa: BLE001 - network errors vary
            if attempt == retries:
                raise
            print(f"  retry {attempt}/{retries - 1} after error: {exc}")
            time.sleep(2 * attempt)
    raise AssertionError("unreachable")


def records_to_series(records: list[dict], time_col: str, price_col: str) -> pd.Series:
    """EDS records -> UTC-indexed series in DKK/MWh (NaN for null prices)."""
    if not records:
        return pd.Series(dtype=float, index=pd.DatetimeIndex([], tz="UTC"))
    df = pd.DataFrame(records)
    idx = parse_utc(df[time_col])
    return pd.Series(pd.to_numeric(df[price_col], errors="coerce").to_numpy(), index=idx)


def series_from_payloads(payloads: dict[str, list[dict]], year: int, area: str) -> pd.Series:
    """Raw EDS records per dataset -> validated 15-min local reference series
    in DKK/kWh. Pure (no network) so tests can feed fabricated payloads."""
    hourly = quarter = None
    for dataset, time_col, price_col, res in DATASETS:
        s = records_to_series(payloads.get(dataset, []), time_col, price_col)
        if res == "1h":
            hourly = s
        else:
            quarter = s
    name = f"spot {area} {year}"
    combined = combine_resolutions(hourly, quarter, year, name)
    local = to_reference_grid(dkk_per_mwh_to_dkk_per_kwh(combined), year, name)
    validate_spot_values(local, name)
    return local


def fetch_area(year: int, area: str) -> tuple[pd.Series, list[str]]:
    payloads: dict[str, list[dict]] = {}
    urls = []
    for dataset, time_col, price_col, _ in DATASETS:
        url = build_url(dataset, year, area, time_col, price_col)
        print(f"GET {url}")
        try:
            payload = http_get_json(url)
        except Exception as exc:  # noqa: BLE001
            # One dataset may not exist for the requested period; the
            # coverage check in validation decides if what we have suffices.
            print(f"  {dataset}: request failed ({exc}); continuing with other dataset(s)")
            continue
        records = payload.get("records", [])
        print(f"  {dataset}: {len(records)} records")
        payloads[dataset] = records
        urls.append(url)
        RAW_DIR.mkdir(parents=True, exist_ok=True)
        (RAW_DIR / f"eds_{dataset}_{area}_{year}.json").write_text(
            json.dumps(payload), encoding="utf-8"
        )
    return series_from_payloads(payloads, year, area), urls


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--year", type=int, default=DEFAULT_REFERENCE_YEAR)
    args = parser.parse_args()

    fetched_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    results: dict[str, pd.Series] = {}
    urls: list[str] = []
    stats: dict[str, dict] = {}
    try:
        for area in AREAS:
            series, area_urls = fetch_area(args.year, area)
            results[area] = series
            urls += area_urls
            stats[area] = validate_spot_values(series, area)
            print(f"  {area}: OK {stats[area]}")
    except ValidationError as exc:
        sys.exit(f"VALIDATION FAILED — nothing written: {exc}")

    for area, series in results.items():
        df = pd.DataFrame({"timestamp": series.index, "price_dkk_per_kwh": series.to_numpy()})
        write_reference(df, f"spot_{area.lower()}.parquet")

    update_meta(
        reference_year=args.year,
        spot_source="Energi Data Service (Elspotprices + DayAheadPrices), DKK/MWh -> DKK/kWh",
        spot_source_urls=urls,
        spot_fetched_at=fetched_at,
        spot_validation=stats,
        spot_synthetic=False,
    )


if __name__ == "__main__":
    main()
