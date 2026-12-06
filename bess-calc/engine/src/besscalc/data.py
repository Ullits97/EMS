"""Loaders for bundled config (YAML) and reference-year datasets (Parquet).

Runtime never touches the network. If a reference Parquet is missing the
loader raises DataError pointing at the ingestion script that produces it.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

import pandas as pd
import yaml

CONFIG_DIR = Path(__file__).parent / "config"

# bess-calc/engine/src/besscalc/data.py -> bess-calc/data/reference
_DEFAULT_DATA_DIR = Path(__file__).resolve().parents[3] / "data" / "reference"

TIMEZONE = "Europe/Copenhagen"
STEP_HOURS = 0.25  # 15-minute resolution


class DataError(RuntimeError):
    """Raised when required reference data or config is missing/invalid."""


def data_dir() -> Path:
    import os

    override = os.environ.get("BESSCALC_DATA_DIR")
    return Path(override) if override else _DEFAULT_DATA_DIR


def _load_yaml(name: str) -> dict:
    path = CONFIG_DIR / name
    if not path.exists():
        raise DataError(f"Missing bundled config file: {path}")
    with open(path, encoding="utf-8") as fh:
        return yaml.safe_load(fh)


# Provenance annotations carried next to config values (see provenance.py).
PROVENANCE_KEYS = frozenset({"source", "valid_from", "valid_to", "verified", "note"})


def strip_provenance(node, *, _top: bool = True):
    """Value-only view of an annotated config tree.

    - mappings of the form {value: x, source: ..., ...} collapse to x
    - provenance keys (source/valid_from/valid_to/verified/note) are dropped
    - top-level keys starting with "_" (YAML anchor holders) are dropped
    - the top-level `meta` block is kept verbatim (legacy fields)

    Plain legacy numbers pass through unchanged, so old and new schema both
    load to the exact same numeric structure.
    """
    if isinstance(node, dict):
        if "value" in node and set(node) - {"value"} <= PROVENANCE_KEYS:
            return node["value"]
        out = {}
        for key, val in node.items():
            if _top and isinstance(key, str) and key.startswith("_"):
                continue
            if _top and key == "meta":
                out[key] = val
                continue
            if key in PROVENANCE_KEYS:
                continue
            out[key] = strip_provenance(val, _top=False)
        return out
    if isinstance(node, list):
        return [strip_provenance(v, _top=False) for v in node]
    return node


@lru_cache(maxsize=None)
def load_config_raw(name: str) -> dict:
    """Annotated config incl. provenance fields (for provenance/check_config)."""
    return _load_yaml(name)


@lru_cache(maxsize=None)
def load_tariffs() -> dict:
    """Tariffs as plain numbers (provenance stripped)."""
    return strip_provenance(load_config_raw("tariffs.yaml"))


@lru_cache(maxsize=None)
def load_taxes() -> dict:
    """Taxes as plain numbers (provenance stripped)."""
    return strip_provenance(load_config_raw("taxes.yaml"))


@lru_cache(maxsize=None)
def load_defaults() -> dict:
    return _load_yaml("defaults.yaml")


def _parquet_path(filename: str, produced_by: str) -> Path:
    path = data_dir() / filename
    if not path.exists():
        raise DataError(
            f"Reference dataset missing: {path}. Runtime never calls the network — "
            f"generate it first with `python ingestion/{produced_by}` (see SPEC.md §6)."
        )
    return path


@lru_cache(maxsize=8)
def _read_parquet_cached(path: str, mtime_ns: int, size: int) -> pd.DataFrame:
    # Keyed on (path, mtime, size) so a re-generated file is picked up while
    # repeated simulate calls skip the Parquet read + tz conversion.
    return pd.read_parquet(path)


@lru_cache(maxsize=32)
def _series_cached(path: str, mtime_ns: int, size: int, value_col: str) -> pd.Series:
    df = _read_parquet_cached(path, mtime_ns, size)
    if value_col not in df.columns:
        raise DataError(f"{Path(path).name} has no column {value_col!r}")
    return _to_series(df, value_col)


def _load_series(filename: str, produced_by: str, value_col: str) -> pd.Series:
    """Load one value column as a tz-aware series (cached; returns a copy)."""
    path = _parquet_path(filename, produced_by)
    st = path.stat()
    return _series_cached(str(path), st.st_mtime_ns, st.st_size, value_col).copy()


def _to_series(df: pd.DataFrame, value_col: str) -> pd.Series:
    ts = pd.DatetimeIndex(df["timestamp"])
    if ts.tz is None:
        ts = ts.tz_localize("UTC").tz_convert(TIMEZONE)
    else:
        ts = ts.tz_convert(TIMEZONE)
    series = pd.Series(df[value_col].to_numpy(dtype=float), index=ts, name=value_col)
    if not series.index.is_monotonic_increasing:
        series = series.sort_index()
    return series


def load_spot(price_area: str) -> pd.Series:
    """Spot price [DKK/kWh] on the uniform 15-min reference-year index."""
    fname = f"spot_{price_area.lower()}.parquet"
    return _load_series(fname, "fetch_spot.py", "price_dkk_per_kwh")


def load_pv_profile(orientation: str) -> pd.Series:
    """Normalized PV production [kWh per kWp per 15-min step] for an orientation preset."""
    return _load_series("pv_profiles.parquet", "fetch_pv.py", f"kwh_per_kwp_{orientation.lower()}")


def load_consumption_profile(profile: str) -> pd.Series:
    """Normalized consumption profile (sums to 1.0 over the year)."""
    return _load_series(
        "consumption_profiles.parquet", "build_consumption.py", f"share_{profile}"
    )


def load_reference_meta() -> dict:
    """Provenance metadata written by the ingestion scripts."""
    path = data_dir() / "meta.json"
    if not path.exists():
        return {}
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def reference_index(price_area: str = "DK1") -> pd.DatetimeIndex:
    return load_spot(price_area).index
