"""Build normalized household consumption profiles from real Danish metering
data (DataHub, published on Energi Data Service) — SPEC §6.3.

Usage:
    python ingestion/fetch_consumption.py [--year 2025]

Source: dataset `PrivateConsumptionHeatingNationalHour` — hourly national
consumption of private households by housing and heating category. We use
HousingCategory "Parcel- og rækkehuse" (detached and terraced houses, the
home-battery target group):

  share_base        <- HeatingCategory "Andet" (not electrically heated)
  share_base_hp     <- HeatingCategory "Elvarme eller varmepumpe"
                       (electric heating or heat pump; whole-house load)
  share_base_ev     <- share_base + synthetic night EV-charging block
  share_base_ev_hp  <- share_base_hp + synthetic night EV-charging block

No public category isolates EV owners, so the EV block stays the seeded
synthetic one from build_consumption.py. Caveat: the aggregates are metered
grid consumption, i.e. net of behind-the-meter rooftop PV, and already
include today's (mixed) EV charging — see meta.json consumption_detail.

Produces data/reference/consumption_profiles.parquet (same schema as
build_consumption.py, which remains the offline fallback).
"""

from __future__ import annotations

import argparse

import numpy as np
import pandas as pd

from build_consumption import (
    BASE_ANNUAL_KWH,
    EV_ANNUAL_KWH,
    HP_ANNUAL_KWH,
    SEED,
    ev_shape,
)
from common import (
    DEFAULT_REFERENCE_YEAR,
    eds_records,
    reference_index,
    to_reference_grid,
    update_meta,
    write_reference,
)

DATASET = "PrivateConsumptionHeatingNationalHour"
HOUSING = "Parcel- og rækkehuse"
HEATING_BASE = "Andet"
HEATING_HP = "Elvarme eller varmepumpe"


def fetch_category(year: int, heating: str, idx: pd.DatetimeIndex) -> tuple[np.ndarray, dict]:
    records = eds_records(
        DATASET,
        year,
        {"HousingCategory": [HOUSING], "HeatingCategory": [heating]},
        columns="TimeUTC,ConsumptionkWh",
    )
    if not records:
        raise SystemExit(f"No {DATASET} records for {heating} {year}")
    df = pd.DataFrame(records)
    ts = pd.to_datetime(df["TimeUTC"], utc=True)
    kwh = df["ConsumptionkWh"].astype(float)
    if kwh.isna().any():
        raise SystemExit(f"{DATASET} {heating}: {int(kwh.isna().sum())} empty values")
    step_min = int(pd.Series(ts).sort_values().diff().dropna().mode().iloc[0].total_seconds() // 60)
    # Energy per source interval -> energy per 15-min step (spread evenly).
    per_step = pd.Series(kwh.to_numpy() / (step_min // 15), index=ts)
    on_grid = to_reference_grid(per_step, idx, step_min)
    if on_grid.isna().any():
        gaps = on_grid[on_grid.isna()].index[:5]
        raise SystemExit(f"{on_grid.isna().sum()} gaps for {heating} {year}, e.g. {list(gaps)}")
    stats = {
        "records": len(df),
        "resolution_min": step_min,
        "total_gwh": round(float(kwh.sum()) / 1e6, 1),
    }
    print(f"  {heating}: {stats}")
    return on_grid.to_numpy(), stats


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--year", type=int, default=DEFAULT_REFERENCE_YEAR)
    args = parser.parse_args()

    idx = reference_index(args.year)
    base_raw, base_stats = fetch_category(args.year, HEATING_BASE, idx)
    hp_raw, hp_stats = fetch_category(args.year, HEATING_HP, idx)

    def normalize(arr: np.ndarray) -> np.ndarray:
        return arr / arr.sum()

    base_n = normalize(base_raw)
    hp_n = normalize(hp_raw)
    ev_n = normalize(ev_shape(idx, np.random.default_rng(SEED)))

    def combine(*blocks: tuple[np.ndarray, float]) -> np.ndarray:
        return normalize(sum(shape * kwh for shape, kwh in blocks))

    out = pd.DataFrame(
        {
            "timestamp": idx,
            "share_base": base_n,
            "share_base_ev": combine((base_n, BASE_ANNUAL_KWH), (ev_n, EV_ANNUAL_KWH)),
            "share_base_hp": hp_n,
            "share_base_ev_hp": combine(
                (hp_n, BASE_ANNUAL_KWH + HP_ANNUAL_KWH), (ev_n, EV_ANNUAL_KWH)
            ),
        }
    )
    write_reference(out, "consumption_profiles.parquet")
    update_meta(
        consumption_source=(
            "Energi Data Service / DataHub: husstandsforbrug for parcel- og rækkehuse "
            f"{args.year} (EV-opladning syntetisk tillæg)"
        ),
        consumption_synthetic=False,
        consumption_detail={
            "url": f"https://api.energidataservice.dk/dataset/{DATASET}",
            "housing_category": HOUSING,
            "base": {"heating_category": HEATING_BASE, **base_stats},
            "hp": {"heating_category": HEATING_HP, **hp_stats},
            "ev_block": f"synthetic night charging 23-06, ~4 nights/week (seed {SEED}), "
            f"weight {EV_ANNUAL_KWH:.0f} kWh vs {BASE_ANNUAL_KWH:.0f} base / "
            f"{BASE_ANNUAL_KWH + HP_ANNUAL_KWH:.0f} heat-pump house",
            "caveats": "national aggregate (smooth, no single-home spikes); metered grid "
            "consumption, net of behind-the-meter rooftop PV; hourly values spread evenly "
            "over 4 x 15 min",
            "retrieved_at": pd.Timestamp.now(tz="UTC").strftime("%Y-%m-%d"),
        },
    )


if __name__ == "__main__":
    main()
