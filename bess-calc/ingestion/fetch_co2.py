"""Fetch one calendar year of hourly CO2 emission intensity of consumed
electricity (DK1, DK2) from Energi Data Service and save it as reference
Parquet (docs/co2.md).

Usage:
    python ingestion/fetch_co2.py [--year 2025]

Produces data/reference/co2_intensity.parquet with columns
[timestamp, co2_g_per_kwh_dk1, co2_g_per_kwh_dk2] on the uniform 15-min
Europe/Copenhagen reference index (hourly values held over 4 x 15 min).
Runtime code never calls the network — only this script does.

Source: dataset `DeclarationGridEmission` (Energinet's environmental
declaration, *average* grid mix per hour and price area, imports included,
grid losses included via the T/D factors). We use:
  * FuelAllocationMethod "125%" (Energinet's standard for the declaration),
  * column CO2PerkWh [g CO2/kWh consumed] (fossil CO2; biogenic CO2 from
    biomass is not counted, like the official declaration),
  * Version "Final" where published, else "Preliminary", else "Initial".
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

DATASET = "DeclarationGridEmission"
METHOD = "125%"
VERSION_RANK = {"Final": 0, "Preliminary": 1, "Initial": 2}
AREAS = ("DK1", "DK2")


def fetch_area(year: int, area: str) -> tuple[np.ndarray, dict]:
    idx = reference_index(year)
    records = eds_records(
        DATASET,
        year,
        {"PriceArea": [area], "FuelAllocationMethod": [METHOD]},
        columns="HourUTC,PriceArea,Version,CO2PerkWh",
    )
    if not records:
        raise SystemExit(f"{DATASET} {area} {year}: no records")
    df = pd.DataFrame(records)
    if df["CO2PerkWh"].isna().any():
        raise SystemExit(f"{DATASET} {area}: records without CO2PerkWh")
    df["rank"] = df["Version"].map(VERSION_RANK).fillna(9)
    df = df.sort_values(["HourUTC", "rank"]).drop_duplicates("HourUTC", keep="first")
    versions = df["Version"].value_counts().to_dict()
    ts = pd.to_datetime(df["HourUTC"], utc=True)
    series = pd.Series(df["CO2PerkWh"].astype(float).to_numpy(), index=ts)
    on_grid = to_reference_grid(series, idx, 60)
    if on_grid.isna().any():
        gaps = on_grid[on_grid.isna()].index[:5]
        raise SystemExit(f"{on_grid.isna().sum()} gaps in {area} {year}, e.g. {list(gaps)}")
    values = on_grid.to_numpy()
    local = ts.dt.tz_convert("Europe/Copenhagen")
    detail = {
        "hours": int(len(df)),
        "versions": {str(k): int(v) for k, v in versions.items()},
        "coverage_local_time": f"{local.min():%Y-%m-%d %H:%M} .. {local.max():%Y-%m-%d %H:%M}",
        "mean_g_per_kwh": round(float(values.mean()), 1),
        "min_g_per_kwh": round(float(values.min()), 1),
        "max_g_per_kwh": round(float(values.max()), 1),
    }
    print(f"  {area}: {detail}")
    return values, detail


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--year", type=int, default=DEFAULT_REFERENCE_YEAR)
    args = parser.parse_args()

    idx = reference_index(args.year)
    cols = {"timestamp": idx}
    details = {}
    for area in AREAS:
        values, details[area] = fetch_area(args.year, area)
        cols[f"co2_g_per_kwh_{area.lower()}"] = values
    write_reference(pd.DataFrame(cols), "co2_intensity.parquet")
    update_meta(
        co2_source=(
            "Energi Data Service, Energinets miljødeklaration (DeclarationGridEmission, "
            "gennemsnitlig CO2 pr. forbrugt kWh, 125 %-metoden)"
        ),
        co2_detail={
            "url": f"https://api.energidataservice.dk/dataset/{DATASET}",
            "filter": {"FuelAllocationMethod": METHOD, "column": "CO2PerkWh"},
            "method": "average (attributional) grid-mix intensity per hour, imports included",
            "unit": "g CO2 per kWh consumed",
            "resolution": "hourly held flat over 4 x 15 min",
            "year": args.year,
            "areas": details,
            "retrieved_at": pd.Timestamp.now(tz="UTC").strftime("%Y-%m-%d"),
        },
    )


if __name__ == "__main__":
    main()
