"""Fetch PVGIS hourly PV output for central Denmark and build normalized PV
profiles per orientation preset (SPEC §6.2).

Usage:
    python ingestion/fetch_pv.py [--year 2025] [--lat 56.0] [--lon 10.0]
                                 [--pvgis-year typical|2005..2023]

Produces data/reference/pv_profiles.parquet with columns
[timestamp, kwh_per_kwp_s, kwh_per_kwp_se_sw, kwh_per_kwp_e_w]:
kWh per installed kWp per 15-min step (PVGIS hourly power samples interpolated
to the 15-min step midpoints).

PVGIS (v5.3, SARAH3 radiation database) only has satellite years up to 2023,
so the PV weather year cannot match a 2025 price year. `--pvgis-year typical`
(default) downloads the full 2005..2023 south-facing series and picks the
single real year whose annual yield is closest to the multi-year mean; that
year's weather is then used for every orientation. Values are mapped onto the
reference year by UTC (month, day, hour), so the sun stays at the right local
clock time across DST.
"""

from __future__ import annotations

import argparse
import urllib.parse

import numpy as np
import pandas as pd

from common import (
    DEFAULT_REFERENCE_YEAR,
    http_get_json,
    reference_index,
    update_meta,
    write_reference,
)

API = "https://re.jrc.ec.europa.eu/api/v5_3/seriescalc"
PVGIS_FIRST_YEAR = 2005
PVGIS_LAST_YEAR = 2023  # last year in PVGIS-SARAH3 as of v5.3
SYSTEM_LOSS_PCT = 14

# Orientation presets: PVGIS azimuth convention (0 = south, -90 = east, 90 = west).
ORIENTATIONS: dict[str, list[float]] = {
    "s": [0.0],
    "se_sw": [-45.0, 45.0],  # averaged split array
    "e_w": [-90.0, 90.0],
}


def fetch_hourly_kwh_per_kwp(
    lat: float, lon: float, azimuth: float, tilt: int, start_year: int, end_year: int
) -> tuple[pd.Series, dict]:
    """Hourly production for a 1 kWp system [kWh/h], UTC-stamped, plus PVGIS inputs."""
    params = {
        "lat": lat,
        "lon": lon,
        "pvcalculation": 1,
        "peakpower": 1,
        "loss": SYSTEM_LOSS_PCT,
        "angle": tilt,
        "aspect": azimuth,
        "outputformat": "json",
        "startyear": start_year,
        "endyear": end_year,
    }
    payload = http_get_json(f"{API}?{urllib.parse.urlencode(params)}")
    hourly = payload["outputs"]["hourly"]
    ts = pd.to_datetime([h["time"] for h in hourly], format="%Y%m%d:%H%M", utc=True)
    power_w = np.array([h["P"] for h in hourly], dtype=float)
    return pd.Series(power_w / 1000.0, index=ts), payload.get("inputs", {})  # W -> kWh/h


def pick_typical_year(lat: float, lon: float, tilt: int) -> tuple[int, dict[int, float]]:
    """Real PVGIS year whose south-facing annual yield is closest to the mean."""
    series, _ = fetch_hourly_kwh_per_kwp(lat, lon, 0.0, tilt, PVGIS_FIRST_YEAR, PVGIS_LAST_YEAR)
    annual = series.groupby(series.index.year).sum()
    mean = float(annual.mean())
    year = int((annual - mean).abs().idxmin())
    print(
        f"PVGIS S annual kWh/kWp {PVGIS_FIRST_YEAR}-{PVGIS_LAST_YEAR}: mean {mean:.0f}, "
        f"min {annual.min():.0f} ({annual.idxmin()}), max {annual.max():.0f} "
        f"({annual.idxmax()}); typical year {year} ({annual[year]:.0f})"
    )
    return year, {int(y): round(float(v), 1) for y, v in annual.items()}


def align_hourly_to_index(hourly: pd.Series, idx: pd.DatetimeIndex) -> np.ndarray:
    """Map a UTC-stamped hourly PVGIS series onto the local 15-min reference
    index [kWh/step], matching by UTC (month, day, hour) so the PVGIS year
    and the reference year may differ, and local DST never shifts the sun.

    PVGIS stamps each hourly value at the satellite observation time
    (HH:11 for SARAH3) and the value is the power [kW/kWp] at that instant,
    not the mean of HH:00-HH:59. Treating it as the hour's mean would shift
    production ~20 min late, so power is linearly interpolated in time to
    each 15-min step midpoint and multiplied by the step length.

    (Positional hour-of-year mapping would put UTC hours on local CET/CEST
    clock slots, shifting production 1-2 h early.)
    """
    utc = hourly.index.tz_convert("UTC")
    offsets = pd.Series(utc - utc.floor("h")).dt.total_seconds()
    offset = pd.Timedelta(seconds=float(offsets.mode().iloc[0]))
    src_key = utc.floor("h").strftime("%m-%d %H")
    lookup = pd.Series(hourly.to_numpy(dtype=float), index=src_key)
    lookup = lookup[~lookup.index.duplicated()]

    hours = idx.tz_convert("UTC").floor("h").unique()
    values = lookup.reindex(hours.strftime("%m-%d %H")).to_numpy()
    if np.isnan(values).any():
        missing = sorted(set(hours.strftime("%m-%d %H")[np.isnan(values)]))[:5]
        raise SystemExit(f"PVGIS data missing hours for reference index, e.g. {missing}")
    sample_t = (hours + offset).asi8.astype(float)
    mid_t = (idx.tz_convert("UTC") + pd.Timedelta(minutes=7.5)).asi8.astype(float)
    # Outside the sampled span (first/last minutes of the year, night) -> 0.
    power_kw = np.interp(mid_t, sample_t, values, left=0.0, right=0.0)
    return np.clip(power_kw, 0.0, None) * 0.25  # kW/kWp * 0.25 h -> kWh/kWp per step


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--year", type=int, default=DEFAULT_REFERENCE_YEAR)
    parser.add_argument("--lat", type=float, default=56.0)
    parser.add_argument("--lon", type=float, default=10.0)
    parser.add_argument("--tilt", type=int, default=35)
    parser.add_argument(
        "--pvgis-year", default="typical", help="'typical' (default) or a year 2005..2023"
    )
    args = parser.parse_args()

    annual_by_year: dict[int, float] = {}
    if args.pvgis_year == "typical":
        pv_year, annual_by_year = pick_typical_year(args.lat, args.lon, args.tilt)
    else:
        pv_year = int(args.pvgis_year)

    idx = reference_index(args.year)
    out = pd.DataFrame({"timestamp": idx})
    inputs: dict = {}
    totals: dict[str, float] = {}
    for name, azimuths in ORIENTATIONS.items():
        series_list = []
        for az in azimuths:
            series, inputs = fetch_hourly_kwh_per_kwp(
                args.lat, args.lon, az, args.tilt, pv_year, pv_year
            )
            series_list.append(series)
        hourly = sum(series_list) / len(series_list)
        per_step = align_hourly_to_index(hourly, idx)
        out[f"kwh_per_kwp_{name}"] = per_step
        totals[name] = round(float(per_step.sum()), 1)
        print(f"{name}: {per_step.sum():.0f} kWh/kWp/yr")

    write_reference(out, "pv_profiles.parquet")
    meteo = inputs.get("meteo_data", {})
    version = API.split("/")[-2].replace("v", "").replace("_", ".")
    update_meta(
        pv_source=(
            f"PVGIS {version} seriescalc, {meteo.get('radiation_db', 'PVGIS')} vejrår {pv_year} "
            f"({args.lat}N {args.lon}E, hældning {args.tilt}°, {SYSTEM_LOSS_PCT}% systemtab)"
        ),
        pv_synthetic=False,
        pv_detail={
            "url": API,
            "radiation_db": meteo.get("radiation_db"),
            "meteo_db": meteo.get("meteo_db"),
            "weather_year": pv_year,
            "year_selection": (
                f"real year whose south yield is closest to the "
                f"{PVGIS_FIRST_YEAR}-{PVGIS_LAST_YEAR} mean"
                if annual_by_year
                else "fixed by --pvgis-year"
            ),
            "annual_kwh_per_kwp_s_by_year": annual_by_year or None,
            "annual_kwh_per_kwp": totals,
            "location": {"lat": args.lat, "lon": args.lon, "tilt_deg": args.tilt},
            "system_loss_pct": SYSTEM_LOSS_PCT,
            "mapping": "UTC (month, day, hour) onto the reference year; instantaneous HH:11 power "
            "linearly interpolated to 15-min step midpoints",
            "retrieved_at": pd.Timestamp.now(tz="UTC").strftime("%Y-%m-%d"),
        },
    )


if __name__ == "__main__":
    main()
