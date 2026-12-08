"""Shared helpers for ingestion scripts."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

TIMEZONE = "Europe/Copenhagen"
REFERENCE_DIR = Path(__file__).resolve().parents[1] / "data" / "reference"
RAW_DIR = Path(__file__).resolve().parents[1] / "data" / "raw"

DEFAULT_REFERENCE_YEAR = 2025  # most recent complete calendar year

EDS_API = "https://api.energidataservice.dk/dataset"


def reference_index(year: int) -> pd.DatetimeIndex:
    """Uniform 15-min index over one calendar year, Europe/Copenhagen local time."""
    return pd.date_range(
        start=pd.Timestamp(f"{year}-01-01 00:00", tz=TIMEZONE),
        end=pd.Timestamp(f"{year + 1}-01-01 00:00", tz=TIMEZONE),
        freq="15min",
        inclusive="left",
    )


def update_meta(**fields) -> None:
    """Merge provenance fields into data/reference/meta.json."""
    REFERENCE_DIR.mkdir(parents=True, exist_ok=True)
    path = REFERENCE_DIR / "meta.json"
    meta = {}
    if path.exists():
        meta = json.loads(path.read_text(encoding="utf-8"))
    meta.update(fields)
    # Overall flag: synthetic while any per-dataset flag still says so.
    per_dataset = [k for k in ("spot_synthetic", "pv_synthetic") if k in meta]
    if per_dataset:
        meta["synthetic"] = any(bool(meta[k]) for k in per_dataset) or len(per_dataset) < 2
    meta["updated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    path.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def write_reference(df: pd.DataFrame, filename: str) -> Path:
    REFERENCE_DIR.mkdir(parents=True, exist_ok=True)
    out = REFERENCE_DIR / filename
    df.to_parquet(out, index=False)
    print(f"wrote {out} ({len(df)} rows)")
    return out


def utc_bounds(year: int) -> tuple[str, str]:
    """UTC start/end (ISO minutes) covering the local calendar year."""
    idx = reference_index(year)
    start = idx[0].tz_convert("UTC")
    end = (idx[-1] + pd.Timedelta(minutes=15)).tz_convert("UTC")
    return start.strftime("%Y-%m-%dT%H:%M"), end.strftime("%Y-%m-%dT%H:%M")


def http_get_json(url: str, timeout: int = 180, retries: int = 5):
    """GET a JSON document, retrying on rate limiting (429) and 5xx."""
    for attempt in range(retries):
        print(f"GET {url}")
        try:
            with urllib.request.urlopen(url, timeout=timeout) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as exc:
            if exc.code == 429 or exc.code >= 500:
                wait = 65 if exc.code == 429 else 10 * (attempt + 1)
                print(f"  HTTP {exc.code}; retrying in {wait}s")
                time.sleep(wait)
                continue
            raise
    raise SystemExit(f"Giving up after {retries} attempts: {url}")


def eds_records(dataset: str, year: int, filter_: dict | None = None,
                columns: str | None = None) -> list[dict]:
    """All records of an Energi Data Service dataset within the local
    calendar `year` (queried by UTC bounds, so the first local hour and the
    DST days are included)."""
    start, end = utc_bounds(year)
    params = {"start": start, "end": end, "timezone": "utc", "limit": 0}
    if filter_:
        params["filter"] = json.dumps(filter_)
    if columns:
        params["columns"] = columns
    payload = http_get_json(f"{EDS_API}/{dataset}?{urllib.parse.urlencode(params)}")
    if "records" not in payload:
        raise SystemExit(f"Unexpected response from {dataset}: {str(payload)[:300]}")
    return payload["records"]


def to_reference_grid(series: pd.Series, idx: pd.DatetimeIndex, step_minutes: int) -> pd.Series:
    """Place a UTC-stamped series whose values each hold for `step_minutes`
    onto the 15-min reference index (values are held, not interpolated)."""
    series = series.sort_index()
    series = series[~series.index.duplicated(keep="last")]
    target = idx.tz_convert("UTC")
    repeats = step_minutes // 15
    held = series.reindex(series.index.union(target))
    if repeats > 1:
        held = held.ffill(limit=repeats - 1)
    out = held.reindex(target)
    out.index = idx
    return out
