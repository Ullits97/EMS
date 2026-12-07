"""OFFLINE FALLBACK: deterministic SYNTHETIC CO2-intensity reference data
(g CO2/kWh) for DK1/DK2, with the exact schema fetch_co2.py produces.

Use only when fetch_co2.py cannot reach Energi Data Service. The output is
flagged `co2_synthetic: true` in data/reference/co2_meta.json and the engine
puts a warning in every CO2 estimate until real data replaces it.

Shape (plausible, NOT measured): hourly values around an annual mean of
~110 g/kWh (DK1) / ~125 g/kWh (DK2); evening peak, sunny-midday dip in
summer, multi-day "wind" swings, and a deliberate positive correlation
(~0.6) with the committed reference spot prices, mimicking the real Danish
pattern where windy hours are both cheap and low-carbon. Because that
correlation is a modelling choice, CO2 results on synthetic data are only
illustrative.

Usage:
    python ingestion/build_synthetic_co2.py [--year 2025]
"""

from __future__ import annotations

import argparse

import numpy as np
import pandas as pd
from common import DEFAULT_REFERENCE_YEAR, REFERENCE_DIR, reference_index, write_reference
from fetch_co2 import write_co2_meta

SEED = 4242
MEAN = {"DK1": 110.0, "DK2": 125.0}
SPREAD = 45.0  # g/kWh per standard deviation of the combined driver
PRICE_CORRELATION = 0.6


def _standardize(x: np.ndarray) -> np.ndarray:
    return (x - x.mean()) / (x.std() or 1.0)


def synthetic_co2(idx: pd.DatetimeIndex, area: str) -> np.ndarray:
    rng = np.random.default_rng(SEED + (0 if area == "DK1" else 1))
    n = len(idx)
    hour = idx.hour.to_numpy() + idx.minute.to_numpy() / 60.0
    doy = idx.dayofyear.to_numpy()

    spot_path = REFERENCE_DIR / f"spot_{area.lower()}.parquet"
    if spot_path.exists():
        spot = pd.read_parquet(spot_path)["price_dkk_per_kwh"].to_numpy(dtype=float)
        if len(spot) != n:
            raise SystemExit(f"{spot_path} length {len(spot)} != index length {n}")
    else:
        spot = rng.normal(0.0, 1.0, n)

    # Multi-day weather driver: AR(1) over days, plus hourly noise.
    n_days = int(doy.max()) + 1
    daily = np.zeros(n_days)
    for d in range(1, n_days):
        daily[d] = 0.8 * daily[d - 1] + rng.normal(0.0, 0.6)
    weather = _standardize(daily[doy] + rng.normal(0.0, 0.4, n))

    driver = PRICE_CORRELATION * _standardize(spot) + np.sqrt(1 - PRICE_CORRELATION**2) * weather

    summer = np.clip(np.cos(2 * np.pi * (doy - 172) / 365.0), 0.0, None)
    evening = 12.0 * np.exp(-0.5 * ((hour - 18.0) / 2.0) ** 2)
    solar_dip = -18.0 * summer * np.exp(-0.5 * ((hour - 13.0) / 2.5) ** 2)
    winter = 15.0 * np.clip(-np.cos(2 * np.pi * (doy - 172) / 365.0), 0.0, None)

    values = MEAN[area] + SPREAD * driver + evening + solar_dip + winter
    values = np.clip(values, 15.0, 400.0)
    # Hold one value per hour (UTC hours, so DST transitions are unambiguous),
    # like an hourly dataset.
    utc_hour = idx.tz_convert("UTC").floor("h")
    hourly = pd.Series(values, index=idx).groupby(utc_hour).transform("mean")
    return np.round(hourly.to_numpy(), 2)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--year", type=int, default=DEFAULT_REFERENCE_YEAR)
    args = parser.parse_args()

    idx = reference_index(args.year)
    for area in ("DK1", "DK2"):
        df = pd.DataFrame({"timestamp": idx, "co2_g_per_kwh": synthetic_co2(idx, area)})
        write_reference(df, f"co2_{area.lower()}.parquet")

    write_co2_meta(
        co2_reference_year=args.year,
        co2_source=f"SYNTETISK pladsholder (seed {SEED}) - kør fetch_co2.py for rigtige data",
        co2_synthetic=True,
    )


if __name__ == "__main__":
    main()
