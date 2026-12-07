"""Fetch one calendar year of CO2 emission intensity for DK1/DK2 from
Energi Data Service and save as reference Parquet (optional CO2 feature).

Usage:
    python ingestion/fetch_co2.py [--year 2025] [--dataset CO2Emis|DeclarationEmissionHour]

Datasets (Energinet, https://www.energidataservice.dk):
  * CO2Emis (default) - 5-min "CO2 emission per kWh", g/kWh per price area.
    Resampled to 15-min means.
  * DeclarationEmissionHour - hourly environmental-declaration emissions
    (consumption-based incl. imports), g CO2/kWh; filtered on
    FuelAllocationMethod (default "125%"). Forward-filled onto 15-min slots.

Produces data/reference/co2_dk1.parquet and co2_dk2.parquet with columns
[timestamp, co2_g_per_kwh] on the same uniform 15-min Europe/Copenhagen index
as the spot data, plus provenance in data/reference/co2_meta.json (kept
separate from meta.json so the rest of the engine is unaffected).
Runtime code never calls the network - only this script does.

NOTE: written against the dataset/column names documented by Energinet; not
run end-to-end from the sandbox it was written in (no network access).
"""

from __future__ import annotations

import argparse
import json
import urllib.parse
import urllib.request
from datetime import UTC, datetime

import pandas as pd
from common import DEFAULT_REFERENCE_YEAR, REFERENCE_DIR, reference_index, write_reference

API = "https://api.energidataservice.dk/dataset/"

DATASETS = {
    "CO2Emis": {"time": "Minutes5UTC", "value": "CO2Emission", "extra_filter": {}},
    "DeclarationEmissionHour": {
        "time": "HourUTC",
        "value": "CO2PerkWh",
        "extra_filter": {"FuelAllocationMethod": "125%"},
    },
}


def fetch_area(year: int, area: str, dataset: str, allocation: str | None) -> pd.DataFrame:
    spec = DATASETS[dataset]
    flt: dict[str, list[str]] = {"PriceArea": [area]}
    for key, default in spec["extra_filter"].items():
        flt[key] = [allocation or default]
    params = {
        "start": f"{year}-01-01T00:00",
        "end": f"{year + 1}-01-01T00:00",
        "filter": json.dumps(flt),
        "columns": f"{spec['time']},{spec['value']}",
        "limit": 0,
        "timezone": "utc",
    }
    url = f"{API}{dataset}?{urllib.parse.urlencode(params)}"
    print(f"GET {url}")
    with urllib.request.urlopen(url, timeout=300) as resp:
        payload = json.load(resp)
    records = payload.get("records") or []
    if not records:
        raise SystemExit(f"No {dataset} records returned for {area} {year} (filter {flt})")
    df = pd.DataFrame(records).dropna(subset=[spec["value"]])
    ts = pd.to_datetime(df[spec["time"]], utc=True)
    series = pd.Series(df[spec["value"]].astype(float).to_numpy(), index=ts).sort_index()
    series = series[~series.index.duplicated(keep="first")]

    # 5-min data -> 15-min means; hourly data -> one value per 15-min slot (ffill).
    binned = series.resample("15min").mean()
    idx = reference_index(year)
    local = binned.tz_convert("Europe/Copenhagen")
    out = local.reindex(local.index.union(idx)).ffill().bfill().reindex(idx)
    if out.isna().any():
        raise SystemExit(f"Gaps remain in {dataset} {area} {year} after resampling")
    return pd.DataFrame({"timestamp": idx, "co2_g_per_kwh": out.to_numpy()})


def write_co2_meta(**fields) -> None:
    REFERENCE_DIR.mkdir(parents=True, exist_ok=True)
    fields["updated_at"] = datetime.now(UTC).isoformat(timespec="seconds")
    path = REFERENCE_DIR / "co2_meta.json"
    path.write_text(json.dumps(fields, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {path}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--year", type=int, default=DEFAULT_REFERENCE_YEAR)
    parser.add_argument("--dataset", choices=sorted(DATASETS), default="CO2Emis")
    parser.add_argument(
        "--allocation",
        default=None,
        help="FuelAllocationMethod for DeclarationEmissionHour (default 125%%)",
    )
    args = parser.parse_args()

    for area in ("DK1", "DK2"):
        df = fetch_area(args.year, area, args.dataset, args.allocation)
        write_reference(df, f"co2_{area.lower()}.parquet")

    write_co2_meta(
        co2_reference_year=args.year,
        co2_source=f"Energi Data Service ({args.dataset})",
        co2_synthetic=False,
    )


if __name__ == "__main__":
    main()
