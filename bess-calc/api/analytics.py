"""Privacy-friendly funnel analytics: daily aggregated event counts.

Stdlib only (sqlite3), so the operator CLI (`tools/stats.py`) can use it
without the web stack. What is stored, and nothing more:

    (tenant_id, day, event) -> count

No cookies, no visitor/session IDs, no IP addresses, no user agents, no
timestamps finer than a calendar day (Europe/Copenhagen). A widget event
can therefore never be linked to a person or to another event.

DB path: BESSCALC_ANALYTICS_DB (default data/analytics.db, gitignored),
read at call time so tests can isolate a temp file.
"""

from __future__ import annotations

import os
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

try:  # Danish calendar days for installers; UTC if tzdata is unavailable.
    from zoneinfo import ZoneInfo

    _TZ = ZoneInfo("Europe/Copenhagen")
except Exception:  # pragma: no cover - platform without tz database
    _TZ = timezone.utc

# Funnel order matters: conversion rates are computed between these steps.
EVENTS: tuple[str, ...] = (
    "widget_loaded",
    "calculation_started",
    "result_shown",
    "lead_form_opened",
    "lead_submitted",
)

# (name, numerator, denominator)
CONVERSIONS: tuple[tuple[str, str, str], ...] = (
    ("calculation_per_load", "calculation_started", "widget_loaded"),
    ("result_per_calculation", "result_shown", "calculation_started"),
    ("form_open_per_result", "lead_form_opened", "result_shown"),
    ("lead_per_result", "lead_submitted", "result_shown"),
    ("lead_per_load", "lead_submitted", "widget_loaded"),
)

DEFAULT_WINDOWS: tuple[int, ...] = (30, 90)

_DEFAULT_DB_PATH = Path(__file__).parent.parent / "data" / "analytics.db"


def db_path() -> Path:
    override = os.environ.get("BESSCALC_ANALYTICS_DB")
    return Path(override) if override else _DEFAULT_DB_PATH


def _connect(path: Path | None = None) -> sqlite3.Connection:
    path = path or db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False, timeout=5)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS event_counts (
            tenant_id TEXT NOT NULL,
            day TEXT NOT NULL,
            event TEXT NOT NULL,
            count INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (tenant_id, day, event)
        )
        """
    )
    return conn


def today() -> date:
    return datetime.now(_TZ).date()


def record_event(tenant_id: str, event: str, day: date | None = None) -> None:
    """Increment the daily counter for (tenant, day, event)."""
    if event not in EVENTS:
        raise ValueError(f"Unknown event: {event}")
    conn = _connect()
    try:
        conn.execute(
            """
            INSERT INTO event_counts (tenant_id, day, event, count) VALUES (?, ?, ?, 1)
            ON CONFLICT (tenant_id, day, event) DO UPDATE SET count = count + 1
            """,
            (tenant_id, (day or today()).isoformat(), event),
        )
        conn.commit()
    finally:
        conn.close()


def _rate(num: int, den: int) -> float | None:
    return round(num / den, 4) if den else None


def window_stats(conn: sqlite3.Connection, tenant_id: str, days: int, end: date) -> dict:
    """Counts + conversion rates for the `days` calendar days ending `end`
    (inclusive)."""
    start = end - timedelta(days=days - 1)
    rows = conn.execute(
        """
        SELECT event, SUM(count) FROM event_counts
        WHERE tenant_id = ? AND day >= ? AND day <= ?
        GROUP BY event
        """,
        (tenant_id, start.isoformat(), end.isoformat()),
    ).fetchall()
    counts = {event: 0 for event in EVENTS}
    for event, total in rows:
        if event in counts:
            counts[event] = int(total)
    return {
        "days": days,
        "from": start.isoformat(),
        "to": end.isoformat(),
        "counts": counts,
        "conversion": {name: _rate(counts[num], counts[den]) for name, num, den in CONVERSIONS},
    }


def tenant_stats(
    tenant_id: str, windows: tuple[int, ...] = DEFAULT_WINDOWS, end: date | None = None
) -> dict:
    end = end or today()
    conn = _connect()
    try:
        return {
            "tenant_id": tenant_id,
            "windows": {f"{d}d": window_stats(conn, tenant_id, d, end) for d in windows},
        }
    finally:
        conn.close()


def known_tenants() -> list[str]:
    conn = _connect()
    try:
        return [r[0] for r in conn.execute("SELECT DISTINCT tenant_id FROM event_counts ORDER BY 1")]
    finally:
        conn.close()
