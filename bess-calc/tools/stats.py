"""Print anonymous widget funnel stats from the analytics SQLite DB.

Operator CLI; reads the same file the API writes (BESSCALC_ANALYTICS_DB,
default data/analytics.db). Run from the bess-calc directory:

    python tools/stats.py                  # every tenant with data, 30 + 90 days
    python tools/stats.py --tenant demo --days 7 --days 30
    python tools/stats.py --json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from api import analytics  # noqa: E402  (stdlib-only module)

LABELS = {
    "widget_loaded": "Beregner vist",
    "calculation_started": "Beregning startet",
    "result_shown": "Resultat vist",
    "lead_form_opened": "Kontaktformular åbnet",
    "lead_submitted": "Henvendelse sendt",
}


def _pct(value: float | None) -> str:
    return "–" if value is None else f"{value * 100:.1f} %"


def format_table(stats: dict) -> str:
    windows = list(stats["windows"].values())
    header = f"{'':26}" + "".join(f"{w['days']:>10} d" for w in windows)
    lines = [f"Tenant: {stats['tenant_id']}", header]
    for event in analytics.EVENTS:
        lines.append(
            f"{LABELS[event]:26}" + "".join(f"{w['counts'][event]:>12}" for w in windows)
        )
    lines.append("Konvertering")
    for name, _, _ in analytics.CONVERSIONS:
        lines.append(f"  {name:24}" + "".join(f"{_pct(w['conversion'][name]):>12}" for w in windows))
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tenant", action="append", help="tenant id (repeatable; default: all)")
    parser.add_argument("--days", action="append", type=int, help="window length (repeatable)")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    args = parser.parse_args(argv)

    if not analytics.db_path().exists():
        print(f"Ingen analytics-data endnu ({analytics.db_path()})", file=sys.stderr)
        return 1
    tenants = args.tenant or analytics.known_tenants()
    windows = tuple(args.days) if args.days else analytics.DEFAULT_WINDOWS
    if any(d < 1 for d in windows):
        parser.error("--days must be >= 1")
    results = [analytics.tenant_stats(t, windows) for t in tenants]

    if args.json:
        print(json.dumps(results, indent=2, ensure_ascii=False))
    else:
        print("\n\n".join(format_table(s) for s in results) or "Ingen tenants med data.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
