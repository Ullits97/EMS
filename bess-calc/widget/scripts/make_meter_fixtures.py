"""Generate the fabricated meter-data CSV fixtures in src/__fixtures__/.

All values are synthetic (seeded random household shape); no real personal
data. Re-run with `python scripts/make_meter_fixtures.py` from widget/.

1. eloverblik_hourly_2024_2025.csv — Eloverblik-style export: semicolon,
   decimal comma, dd-mm-yyyy HH:MM:SS, Jul 2024 - Jun 2025 (not calendar
   aligned), DST days with 25/23 rows, a 1-week gap (~2 %), 2 duplicate rows.
2. quarter_2025_iso_offset.csv — 15-min, comma-delimited with quoted
   decimal-comma values and ISO timestamps carrying UTC offsets, Dec 2024 -
   Nov 2025 with a ~6-week gap (~12 %, accepted with warning).
3. hourly_two_months.csv — only two months of hourly data in dd.mm.yyyy
   format: rejected (>20 % missing).
"""

from __future__ import annotations

import math
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

OUT = Path(__file__).resolve().parents[1] / "src" / "__fixtures__"
CPH = ZoneInfo("Europe/Copenhagen")


def shape(local: datetime, rng: random.Random) -> float:
    """Synthetic hourly kWh for a ~4,000 kWh/yr house."""
    h = local.hour + local.minute / 60
    season = 1.0 + 0.35 * math.cos(2 * math.pi * (local.timetuple().tm_yday - 15) / 365)
    weekend = local.weekday() >= 5
    base = 0.28
    morning = 0.35 * math.exp(-((h - (8.5 if weekend else 7.0)) ** 2) / 1.5)
    evening = 0.9 * math.exp(-((h - 18.5) ** 2) / 3.0)
    return max(0.05, (base + morning + evening) * season * rng.uniform(0.8, 1.2))


def local_slots(start_local: datetime, end_local: datetime, step_min: int):
    """Yield aware local datetimes stepping in UTC (so DST days get 23/25 h)."""
    t = start_local.replace(tzinfo=CPH).astimezone(timezone.utc)
    end = end_local.replace(tzinfo=CPH).astimezone(timezone.utc)
    while t < end:
        yield t.astimezone(CPH)
        t += timedelta(minutes=step_min)


def dk_num(v: float, decimals: int = 3) -> str:
    return f"{v:.{decimals}f}".replace(".", ",")


def fixture_1(rng: random.Random) -> None:
    rows = ["Målepunkt id;Fra dato;Til dato;Mængde;Måleenhed;Kvalitet;Type"]
    gap_start = datetime(2025, 2, 10)
    gap_end = datetime(2025, 2, 17)
    dup_at = {datetime(2024, 9, 3, 12), datetime(2025, 5, 1, 0)}
    for t in local_slots(datetime(2024, 7, 1), datetime(2025, 7, 1), 60):
        naive = t.replace(tzinfo=None)
        if gap_start <= naive < gap_end:
            continue
        end = (t.astimezone(timezone.utc) + timedelta(hours=1)).astimezone(CPH)
        line = (
            f"571313100000012345;{t:%d-%m-%Y %H:%M:%S};{end:%d-%m-%Y %H:%M:%S};"
            f"{dk_num(shape(t, rng))};KWH;Målt;Tidsserie"
        )
        rows.append(line)
        if naive in dup_at:
            rows.append(line)
    (OUT / "eloverblik_hourly_2024_2025.csv").write_text("﻿" + "\r\n".join(rows) + "\r\n", encoding="utf-8")


def fixture_2(rng: random.Random) -> None:
    rows = ["Start,Forbrug (kWh)"]
    gap_start = datetime(2025, 7, 1)
    gap_end = datetime(2025, 8, 12)
    for t in local_slots(datetime(2024, 12, 1), datetime(2025, 12, 1), 15):
        if gap_start <= t.replace(tzinfo=None) < gap_end:
            continue
        rows.append(f'{t.isoformat(timespec="minutes")},"{dk_num(shape(t, rng) / 4, 4)}"')
    (OUT / "quarter_2025_iso_offset.csv").write_text("\n".join(rows) + "\n", encoding="utf-8")


def fixture_3(rng: random.Random) -> None:
    rows = ["Tidspunkt;Forbrug kWh"]
    for t in local_slots(datetime(2025, 1, 1), datetime(2025, 3, 1), 60):
        rows.append(f"{t:%d.%m.%Y %H:%M};{dk_num(shape(t, rng))}")
    (OUT / "hourly_two_months.csv").write_text("\n".join(rows) + "\n", encoding="utf-8")


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    fixture_1(random.Random(1))
    fixture_2(random.Random(2))
    fixture_3(random.Random(3))
