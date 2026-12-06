"""Validate the reference datasets in data/reference/ (offline).

Usage:
    python ingestion/validate_reference.py [--data-dir DIR]

Checks every Parquet the engine loads: exact 15-min Europe/Copenhagen grid
for one calendar year (35,040 / 35,136 rows, no gaps, DST days 92/100
slots), plausible spot prices in DKK/kWh, plausible PV yield/shape,
normalized consumption profiles, all files on the same year, and that
meta.json agrees. Exit 0 = all good, 1 = at least one failure.
(The committed SYNTHETIC PV placeholder fails the peak-power check by
design: its 1.4 kW/kWp peak is not physical.)
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from common import REFERENCE_DIR
from validation import (
    ValidationError,
    validate_pv_frame,
    validate_reference_grid,
    validate_spot_frame,
)


def _year_of(df: pd.DataFrame) -> int:
    ts = pd.DatetimeIndex(df["timestamp"])
    if ts.tz is None:
        raise ValidationError("timestamps are naive — store tz-aware")
    return int(ts.tz_convert("Europe/Copenhagen")[0].year)


def validate_dir(data_dir: Path) -> list[str]:
    """Return a list of failure messages (empty = all good)."""
    failures: list[str] = []
    years: dict[str, int] = {}
    meta_path = data_dir / "meta.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}

    def check(fname: str, fn) -> None:
        path = data_dir / fname
        if not path.exists():
            failures.append(f"{fname}: missing")
            return
        try:
            df = pd.read_parquet(path)
            year = _year_of(df)
            years[fname] = year
            report = fn(df, year)
            print(f"OK   {fname} ({year}): {report}")
        except ValidationError as exc:
            failures.append(f"{fname}: {exc}")
            print(f"FAIL {fname}: {exc}")

    for area in ("dk1", "dk2"):
        check(f"spot_{area}.parquet", lambda df, y, a=area: validate_spot_frame(df, y, a.upper()))
    check("pv_profiles.parquet", lambda df, y: validate_pv_frame(df, y))
    check("consumption_profiles.parquet", _validate_consumption)

    if len(set(years.values())) > 1:
        failures.append(f"datasets cover different years: {years}")
    if meta.get("reference_year") is not None and years:
        spot_year = years.get("spot_dk1.parquet")
        if spot_year is not None and int(meta["reference_year"]) != spot_year:
            failures.append(
                f"meta.json reference_year {meta['reference_year']} != spot data year {spot_year}"
            )
    if not meta:
        failures.append("meta.json missing — provenance unknown")
    elif meta.get("synthetic", True):
        print("NOTE meta.json says synthetic: true (run fetch_spot.py and fetch_pv.py)")
    return failures


def _validate_consumption(df: pd.DataFrame, year: int) -> dict:
    ts = pd.DatetimeIndex(df["timestamp"]).tz_convert("Europe/Copenhagen")
    cols = [c for c in df.columns if c.startswith("share_")]
    if not cols:
        raise ValidationError("no share_* columns")
    for col in cols:
        s = pd.Series(df[col].to_numpy(dtype=float), index=ts)
        validate_reference_grid(s, year, col)
        if (s < 0).any() or not np.isclose(s.sum(), 1.0, atol=1e-9):
            raise ValidationError(f"{col}: must be >= 0 and sum to 1 (sum={s.sum():.12f})")
    return {"profiles": len(cols)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=REFERENCE_DIR)
    args = parser.parse_args()
    failures = validate_dir(args.data_dir)
    if failures:
        print(f"\n{len(failures)} failure(s):")
        for f in failures:
            print(f"  - {f}")
        sys.exit(1)
    print("\nAll reference datasets valid.")


if __name__ == "__main__":
    main()
