"""List tariff/tax config values that are unverified, expired or lack a
source, plus the reference-data provenance (synthetic flag).

Usage (from bess-calc/):
    python tools/check_config.py              # report, always exit 0
    python tools/check_config.py --strict     # exit 1 if anything is open
    python tools/check_config.py --as-of 2027-01-01 --strict

Exit codes: 0 = clean (or not --strict), 1 = open items in --strict mode,
2 = config could not be parsed.

"Open item" = a value with verified != true, a value whose valid_to lies
before --as-of (default: today), a value without `source`, or (unless
--config-only) synthetic reference data in data/reference/meta.json.
To close an item: check the value against its `source`, fix value/dates,
then set `verified: true` in engine/src/besscalc/config/*.yaml.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

import yaml

BESS_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BESS_ROOT / "engine" / "src"))

from besscalc.data import CONFIG_DIR, load_reference_meta  # noqa: E402
from besscalc.provenance import CONFIG_FILES, ConfigValue, all_config_values  # noqa: E402


def load_configs(config_dir: Path) -> dict[str, dict]:
    configs = {}
    for name in CONFIG_FILES:
        with open(config_dir / name, encoding="utf-8") as fh:
            configs[name] = yaml.safe_load(fh)
    return configs


def issues_for(v: ConfigValue, as_of: date) -> list[str]:
    out = []
    if not v.verified:
        out.append("unverified")
    if v.is_expired(as_of):
        out.append(f"expired {v.valid_to.isoformat()}")
    if not v.has_provenance:
        out.append("no source")
    return out


def _fmt_range(v: ConfigValue) -> str:
    lo = v.valid_from.isoformat() if v.valid_from else "open"
    hi = v.valid_to.isoformat() if v.valid_to else "open"
    return f"{lo}..{hi}"


def run(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--strict", action="store_true", help="exit 1 if any open item")
    parser.add_argument(
        "--as-of",
        type=date.fromisoformat,
        default=None,
        help="expiry reference date (default today)",
    )
    parser.add_argument("--config-dir", type=Path, default=CONFIG_DIR)
    parser.add_argument(
        "--data-dir", type=Path, default=None, help="reference data dir (meta.json)"
    )
    parser.add_argument(
        "--config-only", action="store_true", help="ignore reference-data synthetic flag"
    )
    parser.add_argument(
        "--sources", action="store_true", help="print the source of every listed value"
    )
    args = parser.parse_args(argv)
    as_of = args.as_of or date.today()

    try:
        values = all_config_values(load_configs(args.config_dir))
    except (OSError, yaml.YAMLError, ValueError) as exc:
        print(f"ERROR: cannot read config: {exc}", file=sys.stderr)
        return 2

    open_items = 0
    print(f"Config values in {args.config_dir} (as of {as_of.isoformat()}):")
    for v in values:
        problems = issues_for(v, as_of)
        if not problems:
            continue
        open_items += 1
        label = f"{v.file}:{v.path}"
        print(f"  {label:<56} {v.value:>8.4f}  {_fmt_range(v):<22}  {', '.join(problems)}")
        if args.sources:
            print(f"      source: {v.source or '-'}")
    n_ver = sum(v.verified for v in values)
    print(f"  -> {len(values)} values, {n_ver} verified, {open_items} with open items")

    if not args.config_only:
        if args.data_dir is not None:
            meta_path = args.data_dir / "meta.json"
            meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
        else:
            meta = load_reference_meta()
        print("Reference data (meta.json):")
        if not meta:
            print("  missing meta.json -> provenance unknown")
            open_items += 1
        else:
            synthetic = bool(meta.get("synthetic", True))
            print(f"  reference_year={meta.get('reference_year')} synthetic={synthetic}")
            for key in ("spot_source", "pv_source", "spot_fetched_at", "pv_fetched_at"):
                if key in meta:
                    print(f"  {key}: {meta[key]}")
            if synthetic:
                print("  -> SYNTHETIC reference data: run ingestion/fetch_spot.py and fetch_pv.py")
                open_items += 1

    if open_items == 0:
        print("OK: all values verified and current; reference data is real.")
        return 0
    print(f"{open_items} open item(s)." + (" FAIL (--strict)" if args.strict else ""))
    return 1 if args.strict else 0


if __name__ == "__main__":
    sys.exit(run())
