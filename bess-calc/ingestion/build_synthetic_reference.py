"""OFFLINE FALLBACK: generate deterministic synthetic spot-price and PV
reference datasets with the exact schema the real ingestion scripts produce.

Use this only when fetch_spot.py / fetch_pv.py cannot reach the network
(e.g. sandboxed CI). The resulting datasets are clearly flagged
`synthetic: true` in data/reference/meta.json, and the engine surfaces a
warning in every result's assumptions until real data replaces them.

Usage:
    python ingestion/build_synthetic_reference.py [--year 2025]
"""

from __future__ import annotations

import argparse

import numpy as np
import pandas as pd

from common import DEFAULT_REFERENCE_YEAR, reference_index, update_meta, write_reference

SEED = 42


def synthetic_spot(idx: pd.DatetimeIndex, area: str) -> np.ndarray:
    """Two-peak diurnal shape + seasonal level + autocorrelated noise, DKK/kWh."""
    rng = np.random.default_rng(SEED + (0 if area == "DK1" else 1))
    hour = idx.hour.to_numpy() + idx.minute.to_numpy() / 60.0
    doy = idx.dayofyear.to_numpy()

    morning_peak = 0.30 * np.exp(-0.5 * ((hour - 8.0) / 1.8) ** 2)
    evening_peak = 0.55 * np.exp(-0.5 * ((hour - 18.5) / 2.0) ** 2)
    midday_solar_dip = -0.25 * np.exp(-0.5 * ((hour - 13.0) / 2.5) ** 2)
    seasonal = 0.15 * np.cos(2 * np.pi * (doy - 15) / 365.0)

    base_level = 0.55 if area == "DK1" else 0.60
    # Daily level noise (autocorrelated via per-day draw) + fast noise.
    n_days = int(doy.max())
    day_level = rng.normal(0.0, 0.18, n_days + 1)
    fast = rng.normal(0.0, 0.05, len(idx))
    price = (
        base_level
        + seasonal
        + morning_peak
        + evening_peak
        + midday_solar_dip
        + day_level[doy]
        + fast
    )
    # Occasional negative prices around sunny midday hours, like real DK data.
    return np.round(price, 5)


# --- Synthetic PV ---------------------------------------------------------
# Site and array geometry, matching fetch_pv.py's PVGIS defaults.
PV_LAT_DEG = 56.0
PV_LON_DEG = 10.0  # solar noon ~12:20 CET / ~13:20 CEST
PV_TILT_DEG = 35.0
PV_ALBEDO = 0.2
PV_PERFORMANCE_RATIO = 0.86  # ~14% system losses (PVGIS default), incl. temperature
PV_INVERTER_CAP_KW_PER_KWP = 0.88  # AC peak cap; realistic DK peak ~0.75-0.9 kW/kWp

# Orientation presets -> azimuths in degrees clockwise from north (S = 180).
# Split arrays are averaged per kWp, like fetch_pv.py does.
PV_ORIENTATIONS: dict[str, list[float]] = {
    "s": [180.0],
    "se_sw": [135.0, 225.0],
    "e_w": [90.0, 270.0],
}

# Typical Danish monthly yield shape for a south-facing 35 deg array
# [kWh/kWp], scaled to ~950 kWh/kWp/yr. The stochastic cloudiness is
# calibrated per month so the south profile hits these totals; the other
# orientations see the same weather through their own geometry.
PV_MONTHLY_SHAPE_S = np.array([15, 35, 70, 115, 140, 140, 140, 115, 80, 45, 18, 10], float)
PV_ANNUAL_TARGET_S = 950.0
PV_MONTHLY_TARGET_S = PV_MONTHLY_SHAPE_S * (PV_ANNUAL_TARGET_S / PV_MONTHLY_SHAPE_S.sum())

SOLAR_CONSTANT = 1361.0  # W/m2


def solar_position(times: pd.DatetimeIndex, lat_deg: float, lon_deg: float):
    """Sun direction as (east, north, up) unit-vector components (NOAA approx).

    `times` must be tz-aware; solar time is derived from UTC + longitude, so
    local clock time and DST shifts are handled correctly.
    """
    utc = times.tz_convert("UTC")
    doy = utc.dayofyear.to_numpy()
    hour = utc.hour.to_numpy() + utc.minute.to_numpy() / 60.0 + utc.second.to_numpy() / 3600.0
    gamma = 2 * np.pi / 365.0 * (doy - 1 + (hour - 12.0) / 24.0)
    eot_min = 229.18 * (
        0.000075
        + 0.001868 * np.cos(gamma)
        - 0.032077 * np.sin(gamma)
        - 0.014615 * np.cos(2 * gamma)
        - 0.040849 * np.sin(2 * gamma)
    )
    decl = (
        0.006918
        - 0.399912 * np.cos(gamma)
        + 0.070257 * np.sin(gamma)
        - 0.006758 * np.cos(2 * gamma)
        + 0.000907 * np.sin(2 * gamma)
        - 0.002697 * np.cos(3 * gamma)
        + 0.00148 * np.sin(3 * gamma)
    )
    true_solar_min = hour * 60.0 + eot_min + 4.0 * lon_deg
    hour_angle = np.deg2rad(true_solar_min / 4.0 - 180.0)
    lat = np.deg2rad(lat_deg)
    east = -np.cos(decl) * np.sin(hour_angle)
    north = np.sin(decl) * np.cos(lat) - np.cos(decl) * np.sin(lat) * np.cos(hour_angle)
    up = np.sin(decl) * np.sin(lat) + np.cos(decl) * np.cos(lat) * np.cos(hour_angle)
    return east, north, up


def clear_sky(up: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Clear-sky DNI and DHI [W/m2] (Meinel beam attenuation, ~10% diffuse)."""
    cosz = np.clip(up, 0.0, 1.0)
    zen_deg = np.rad2deg(np.arccos(cosz))
    air_mass = 1.0 / (cosz + 0.50572 * np.power(np.clip(96.07995 - zen_deg, 1e-6, None), -1.6364))
    dni = np.where(up > 0, SOLAR_CONSTANT * np.power(0.7, np.power(air_mass, 0.678)), 0.0)
    return dni, 0.1 * dni


def _ar1(rng: np.random.Generator, n: int, phi: float) -> np.ndarray:
    """Unit-variance AR(1) series."""
    eps = rng.standard_normal(n) * np.sqrt(1.0 - phi**2)
    out = np.empty(n)
    out[0] = rng.standard_normal()
    for i in range(1, n):
        out[i] = phi * out[i - 1] + eps[i]
    return out


def _ac_kw_per_kwp(
    sun: tuple[np.ndarray, np.ndarray, np.ndarray],
    dni_clear: np.ndarray,
    dhi_clear: np.ndarray,
    k: np.ndarray,
    azimuths: list[float],
) -> np.ndarray:
    """AC output [kW/kWp] for clear-sky index `k` (0..1), averaged over azimuths."""
    east, north, up = sun
    cosz = np.clip(up, 0.0, None)
    ghi_clear = dni_clear * cosz + dhi_clear
    # Beam survives only on clearer skies; the rest of GHI becomes diffuse.
    beam_frac = np.clip((k - 0.15) / 0.85, 0.0, 1.0) ** 1.5
    dni = dni_clear * beam_frac
    ghi = ghi_clear * k
    dhi = np.clip(ghi - dni * cosz, 0.0, None)
    tilt = np.deg2rad(PV_TILT_DEG)
    out = np.zeros_like(up)
    for az_deg in azimuths:
        az = np.deg2rad(az_deg)
        cos_aoi = (
            east * np.sin(tilt) * np.sin(az)
            + north * np.sin(tilt) * np.cos(az)
            + up * np.cos(tilt)
        )
        poa = (
            dni * np.clip(cos_aoi, 0.0, None)
            + dhi * (1 + np.cos(tilt)) / 2
            + PV_ALBEDO * ghi * (1 - np.cos(tilt)) / 2
        )
        out += np.where(up > 0, poa, 0.0)
    out /= len(azimuths)
    return np.minimum(out / 1000.0 * PV_PERFORMANCE_RATIO, PV_INVERTER_CAP_KW_PER_KWP)


def synthetic_pv(idx: pd.DatetimeIndex) -> pd.DataFrame:
    """Physically shaped synthetic PV per orientation, kWh/kWp per 15-min step.

    Sun position from day-of-year and UTC time at ~56N 10E (so daylength,
    elevation and local-clock solar noon incl. DST are right), clear-sky
    irradiance on a 35 deg plane, and seeded stochastic cloudiness: an
    autocorrelated day-to-day clearness plus intraday AR(1) variation.
    Cloudiness is calibrated per month so the south profile follows the
    typical Danish monthly yield distribution (PV_MONTHLY_TARGET_S).
    """
    rng = np.random.default_rng(SEED + 10)
    step_h = 0.25
    # Evaluate the sun at the middle of each 15-min step.
    sun = solar_position(idx + pd.Timedelta(minutes=7.5), PV_LAT_DEG, PV_LON_DEG)
    dni_clear, dhi_clear = clear_sky(sun[2])

    # Day-to-day weather: AR(1) in normal space -> (0, 1) via a logistic map.
    local_day = np.asarray(pd.factorize(idx.normalize())[0])
    n_days = int(local_day.max()) + 1
    day_z = 1.0 / (1.0 + np.exp(-1.7 * _ar1(rng, n_days, 0.6)))
    day_clearness = 0.12 + 0.88 * day_z
    # Intraday passing clouds: strongest variation on mixed days.
    intraday_sigma = 0.08 + 1.2 * day_z * (1.0 - day_z)
    intraday = np.exp(intraday_sigma[local_day] * _ar1(rng, len(idx), 0.85))
    k_raw = day_clearness[local_day] * intraday

    months = idx.month.to_numpy()
    k = np.empty(len(idx))
    for m in range(1, 13):
        sel = months == m
        target = PV_MONTHLY_TARGET_S[m - 1]
        sub_sun = tuple(c[sel] for c in sun)

        def month_yield(scale: float) -> float:
            k_m = np.clip(scale * k_raw[sel], 0.03, 1.0)
            kw = _ac_kw_per_kwp(sub_sun, dni_clear[sel], dhi_clear[sel], k_m, PV_ORIENTATIONS["s"])
            return float(kw.sum() * step_h)

        lo, hi = 0.0, 1.0
        while month_yield(hi) < target and hi < 64.0:
            hi *= 2.0
        for _ in range(50):  # bisection; monthly yield is monotone in scale
            mid = 0.5 * (lo + hi)
            lo, hi = (mid, hi) if month_yield(mid) < target else (lo, mid)
        k[sel] = np.clip(hi * k_raw[sel], 0.03, 1.0)

    df = pd.DataFrame({"timestamp": idx})
    for name, azimuths in PV_ORIENTATIONS.items():
        kw = _ac_kw_per_kwp(sun, dni_clear, dhi_clear, k, azimuths)
        df[f"kwh_per_kwp_{name}"] = kw * step_h
    return df


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--year", type=int, default=DEFAULT_REFERENCE_YEAR)
    args = parser.parse_args()

    idx = reference_index(args.year)
    for area in ("DK1", "DK2"):
        df = pd.DataFrame({"timestamp": idx, "price_dkk_per_kwh": synthetic_spot(idx, area)})
        write_reference(df, f"spot_{area.lower()}.parquet")
    write_reference(synthetic_pv(idx), "pv_profiles.parquet")

    update_meta(
        reference_year=args.year,
        spot_source=f"SYNTHETIC placeholder (seed {SEED}) — run fetch_spot.py for real data",
        pv_source=f"SYNTHETIC placeholder (seed {SEED}) — run fetch_pv.py for real data",
        synthetic=True,
        spot_synthetic=True,
        pv_synthetic=True,
    )


if __name__ == "__main__":
    main()
