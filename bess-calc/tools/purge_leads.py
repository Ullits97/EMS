"""Apply the GDPR retention policy to the leads DB.

For every tenant in api/tenants/*.yaml with `gdpr.retention_days` set,
leads created more than that many days ago are anonymised (contact fields
cleared, simulation numbers kept for aggregate statistics) or, with
--delete, removed. Idempotent: already-anonymised leads are skipped, so it
is safe to run daily from cron:

    cd bess-calc && PYTHONPATH=engine/src python tools/purge_leads.py
    python tools/purge_leads.py --dry-run               # list, change nothing
    python tools/purge_leads.py --tenant demo --retention-days 365

The DB path follows BESSCALC_LEADS_DB (default data/leads.db).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "engine" / "src"))

from api import gdpr  # noqa: E402
from api.tenant_config import tenants_dir  # noqa: E402

DEFAULT_TENANTS_DIR = tenants_dir()  # honours BESSCALC_TENANTS_DIR


def tenant_retention(tenants_dir: Path) -> dict[str, int | None]:
    """tenant_id -> retention_days (None when the tenant has no policy)."""
    out: dict[str, int | None] = {}
    for path in sorted(tenants_dir.glob("*.yaml")):
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        out[path.stem] = gdpr.gdpr_config(raw).retention_days
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--tenant", help="only this tenant id")
    parser.add_argument(
        "--retention-days", type=int, help="override the tenant's gdpr.retention_days"
    )
    parser.add_argument("--dry-run", action="store_true", help="report, change nothing")
    parser.add_argument(
        "--delete", action="store_true", help="delete rows instead of anonymising them"
    )
    parser.add_argument("--tenants-dir", type=Path, default=DEFAULT_TENANTS_DIR)
    args = parser.parse_args(argv)

    if args.retention_days is not None and args.retention_days < 1:
        parser.error("--retention-days must be >= 1")

    policies = tenant_retention(args.tenants_dir)
    if args.tenant:
        if args.tenant not in policies and args.retention_days is None:
            parser.error(f"unknown tenant {args.tenant!r} (pass --retention-days to force)")
        policies = {args.tenant: policies.get(args.tenant)}

    mode = "delete" if args.delete else "anonymise"
    total = 0
    for tenant_id, days in policies.items():
        days = args.retention_days or days
        if not days:
            print(f"{tenant_id}: no gdpr.retention_days, skipped")
            continue
        report = gdpr.purge_expired_leads(tenant_id, days, mode=mode, dry_run=args.dry_run)
        verb = "would " + mode if args.dry_run else mode + "d"
        print(
            f"{tenant_id}: {verb} {len(report.affected_ids)} lead(s) older than "
            f"{days} days (before {report.cutoff})"
            + (f": ids {report.affected_ids}" if report.affected_ids else "")
        )
        total += len(report.affected_ids)
    print(f"total: {total}{' (dry run)' if args.dry_run else ''}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
