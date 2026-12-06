#!/usr/bin/env python3
"""Validate every tenant config (CI-friendly).

Usage (from bess-calc/):
    python tools/validate_tenants.py                 # all of api/tenants/*.yaml
    python tools/validate_tenants.py path/to/x.yaml  # specific files
    python tools/validate_tenants.py --strict        # warnings fail too

Exit codes: 0 = OK (warnings allowed unless --strict), 1 = problems found,
2 = usage error (e.g. no tenant files found).

Checks each file against the API's own pydantic models plus the sanity
rules in tools/tenant_schema.py, and across files: the same leads key
(same api_key_sha256 digest, same api_key_env variable, or same plain
api_key) must not be reused by two tenants (it would let one installer read
the other's leads).
"""

from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from tenant_schema import (  # noqa: E402
    DEFAULT_TENANTS_DIR,
    Issue,
    load_tenant_file,
    validate_tenant_file,
)


def _cross_file_issues(paths: list[Path]) -> dict[Path, list[Issue]]:
    by_key: dict[str, list[Path]] = {}
    for path in paths:
        raw, problems = load_tenant_file(path)
        if problems or not isinstance(raw, dict):
            continue
        leads = raw.get("leads")
        if not isinstance(leads, dict):
            continue
        idents = set()
        key = leads.get("api_key")
        if isinstance(key, str) and key:
            idents.add(("leads.api_key", "sha256:" + hashlib.sha256(key.encode("utf-8")).hexdigest()))
        digest = leads.get("api_key_sha256")
        if isinstance(digest, str) and digest:
            idents.add(("leads.api_key_sha256", "sha256:" + digest.lower()))
        env = leads.get("api_key_env")
        if isinstance(env, str) and env:
            idents.add(("leads.api_key_env", "env:" + env))
        for where, ident in idents:
            by_key.setdefault(ident, []).append((path, where))
    out: dict[Path, list[Issue]] = {}
    for shared in by_key.values():
        tenants = sorted({p.stem for p, _ in shared})
        if len(tenants) > 1:
            others = ", ".join(tenants)
            for p, where in shared:
                out.setdefault(p, []).append(
                    Issue("error", where, f"same key used by several tenants: {others}")
                )
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="*", type=Path, help="tenant YAML files (default: all in --tenants-dir)")
    ap.add_argument("--tenants-dir", type=Path, default=DEFAULT_TENANTS_DIR)
    ap.add_argument("--strict", action="store_true", help="treat warnings as errors")
    ap.add_argument("-q", "--quiet", action="store_true", help="only print errors and the summary")
    args = ap.parse_args(argv)

    paths = list(args.files) or sorted(args.tenants_dir.glob("*.yaml"))
    if not args.files:
        stray = sorted(args.tenants_dir.glob("*.yml"))
        if stray:
            print(
                "ERROR   "
                + ", ".join(p.name for p in stray)
                + ": the API only loads '<id>.yaml' — rename to .yaml",
            )
    else:
        stray = []
    if not paths:
        print(f"no tenant files found in {args.tenants_dir}", file=sys.stderr)
        return 2

    cross = _cross_file_issues(paths)
    n_err = n_warn = 0
    for path in paths:
        issues = validate_tenant_file(path) + cross.get(path, [])
        errors = [i for i in issues if i.severity == "error"]
        warnings = [i for i in issues if i.severity == "warning"]
        n_err += len(errors)
        n_warn += len(warnings)
        status = "FAIL" if errors or (args.strict and warnings) else "ok"
        print(f"{status:4} {path}  ({len(errors)} error(s), {len(warnings)} warning(s))")
        for issue in errors + ([] if args.quiet else warnings):
            print(f"     {issue}")

    n_err += len(stray)
    print(f"\n{len(paths)} tenant file(s): {n_err} error(s), {n_warn} warning(s)")
    if n_err or (args.strict and n_warn):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
