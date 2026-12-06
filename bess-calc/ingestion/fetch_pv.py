"""Fetch PVGIS hourly production for central Denmark, validate, and build
normalized PV profiles per orientation preset (SPEC §6.2).

Usage:
    python ingestion/fetch_pv.py [--year 2025] [--lat 56.0] [--lon 10.0] [--pvgis-year 2020]

Produces data/reference/pv_profiles.parquet with columns
[timestamp, kwh_per_kwp_s, kwh_per_kwp_se_sw, kwh_per_kwp_e_w]:
kWh per installed kWp per 15-min step on the reference year's
Europe/Copenhagen grid (hourly kWh split in four).

PVGIS timestamps are UTC (stamped HH:10). The source year's hours are
mapped onto the reference year by UTC (month, day, hour), so solar noon
stays put in local time (validation checks the south profile's centroid).
Nothing is written unless every orientation passes validation; provenance
(source URLs, fetch timestamp, pv_synthetic: false) goes to meta.json.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from common import DEFAULT_REFERENCE_YEAR, RAW_DIR, update_meta, write_reference
from validation import (
    ValidationError,
    expand_hourly,
    map_profile_to_year,
    parse_utc,
    to_reference_grid,
    validate_pv_values,
)

API = "https://re.jrc.ec.europa.eu/api/v5_2/seriescalc"

# Orientation presets: PVGIS azimuth convention (0 = south, -90 = east, 90 = west).
ORIENTATIONS: dict[str, list[float]] = {
    "s": [0.0],
    "se_sw": [-45.0, 45.0],  # averaged split array
    "e_w": [-90.0, 90.0],
}


def build_url(lat: float, lon: float, azimuth: float, tilt: int, pvgis_year: int) -> str:
    params = {
        "lat": lat,
        "lon": lon,
        "pvcalculation": 1,
        "peakpower": 1,
        "loss": 14,
        "angle": tilt,
        "aspect": azimuth,
        "outputformat": "json",
        "startyear": pvgis_year,
        "endyear": pvgis_year,
    }
    return f"{API}?{urllib.parse.urlencode(params)}"


def http_get_json(url: str, retries: int = 3) -> dict:
    for attempt in range(1, retries + 1):
        try:
            with urllib.request.urlopen(url, timeout=180) as resp:
                return json.load(resp)
        except Exception as exc:  # noqa: BLE001
            if attempt == retries:
                raise
            print(f"  retry {attempt}/{retries - 1} after error: {exc}")
            time.sleep(2 * attempt)
    raise AssertionError("unreachable")


def hourly_from_payload(payload: dict) -> pd.Series:
    """PVGIS seriescalc JSON -> hourly kWh per kWp, UTC index."""
    hourly = payload["outputs"]["hourly"]
    ts = parse_utc(pd.to_datetime([h["time"] for h in hourly], format="%Y%m%d:%H%M"))
    power_w = np.array([h["P"] for h in hourly], dtype=float)
    return pd.Series(power_w / 1000.0, index=ts)  # W (1 kWp) -> kWh per hour


def profile_from_hourly(hourly_list: list[pd.Series], year: int, name: str) -> pd.Series:
    """Average split arrays, map onto `year`, split to 15-min, validate.
    Pure (no network) so tests can feed fabricated series."""
    hourly = sum(hourly_list) / len(hourly_list)
    mapped = map_profile_to_year(hourly, year, name)
    local = to_reference_grid(expand_hourly(mapped, "split"), year, name)
    validate_pv_values(local, name, south_facing=name.endswith("_s"))
    return local


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--year", type=int, default=DEFAULT_REFERENCE_YEAR)
    parser.add_argument("--pvgis-year", type=int, default=2020, help="PVGIS weather year")
    parser.add_argument("--lat", type=float, default=56.0)
    parser.add_argument("--lon", type=float, default=10.0)
    parser.add_argument("--tilt", type=int, default=35)
    args = parser.parse_args()

    fetched_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    columns: dict[str, np.ndarray] = {}
    stats: dict[str, dict] = {}
    urls: list[str] = []
    index = None
    try:
        for name, azimuths in ORIENTATIONS.items():
            series_list = []
            for az in azimuths:
                url = build_url(args.lat, args.lon, az, args.tilt, args.pvgis_year)
                print(f"GET {url}")
                payload = http_get_json(url)
                RAW_DIR.mkdir(parents=True, exist_ok=True)
                (RAW_DIR / f"pvgis_{name}_{int(az)}_{args.pvgis_year}.json").write_text(
                    json.dumps(payload), encoding="utf-8"
                )
                urls.append(url)
                series_list.append(hourly_from_payload(payload))
            col = f"kwh_per_kwp_{name}"
            profile = profile_from_hourly(series_list, args.year, col)
            index = profile.index
            columns[col] = profile.to_numpy()
            stats[col] = validate_pv_values(profile, col, south_facing=name == "s")
            print(f"  {name}: OK {stats[col]}")
    except ValidationError as exc:
        sys.exit(f"VALIDATION FAILED — nothing written: {exc}")

    out = pd.DataFrame({"timestamp": index, **columns})
    write_reference(out, "pv_profiles.parquet")
    update_meta(
        pv_source=(
            f"PVGIS seriescalc v5.2, weather year {args.pvgis_year} mapped onto "
            f"{args.year} ({args.lat}N {args.lon}E, tilt {args.tilt}, loss 14%)"
        ),
        pv_source_urls=urls,
        pv_fetched_at=fetched_at,
        pv_reference_year=args.year,
        pv_validation=stats,
        pv_synthetic=False,
    )


if __name__ == "__main__":
    main()
