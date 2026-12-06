#!/usr/bin/env python3
"""Create a new installer (tenant) config: api/tenants/<id>.yaml.

Flag-driven (scriptable):
    python tools/new_tenant.py --id solfix --name "Solfix ApS" \\
        --primary-color "#0b5394" --logo-url https://solfix.dk/logo.svg \\
        --batteries batteries.csv [--pv-products pv.csv] \\
        [--contact-email kontakt@solfix.dk --contact-phone "+45 12 34 56 78"] \\
        [--notify-email leads@solfix.dk]

Interactive: run with --interactive (or just run it in a terminal with
required values missing) and you are prompted for them.

batteries.csv — header row required; ',' ';' or tab separated; decimal
comma is accepted (Danish Excel export):
    name,capacity_kwh,power_kw,price_dkk_installed[,roundtrip_efficiency,
    depth_of_discharge,calendar_degradation_pct_yr,cycle_life,lifetime_years]
Optional columns default to the demo tenant's values. pv.csv:
    name,kwp,price_dkk_installed

Safety: the file is validated against the API's own models plus plausibility
checks *before* anything is written; an existing tenant is never
overwritten; with --notify-email a random leads key is generated, printed
once, and only its SHA-256 digest (`leads.api_key_sha256`) is written — or
pass --leads-api-key-env NAME to have the API read the key from an env var.

Exit codes: 0 written (or printed with --dry-run), 1 validation errors,
2 usage error, 3 tenant already exists.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import re
import secrets
import sys
from pathlib import Path
from typing import Callable

sys.path.insert(0, str(Path(__file__).resolve().parent))

import yaml  # noqa: E402

from tenant_schema import (  # noqa: E402
    BATTERY_DEFAULTS,
    DEFAULT_TENANTS_DIR,
    HEX_COLOR_RE,
    Issue,
    check_tenant_id,
    contrast_ratio,
    has_errors,
    normalize_hex,
    validate_tenant_data,
)

EXIT_OK, EXIT_INVALID, EXIT_USAGE, EXIT_EXISTS = 0, 1, 2, 3

BATTERY_REQUIRED = ("name", "capacity_kwh", "power_kw", "price_dkk_installed")
BATTERY_OPTIONAL = tuple(BATTERY_DEFAULTS)
INT_FIELDS = {"cycle_life", "lifetime_years"}
PV_REQUIRED = ("name", "kwp", "price_dkk_installed")


class UsageError(Exception):
    pass


# --- parsing helpers ---------------------------------------------------------


_DK_THOUSANDS_RE = re.compile(r"^[1-9]\d{0,2}(?:\.\d{3})+$")


def parse_number(text: str, *, danish: bool = False) -> float:
    """Parse '52000', '52 000', '52.000,50', '52,000.50', '0,92' -> float.

    With danish=True (semicolon-separated CSV, i.e. Danish Excel) a lone
    '52.000' is read as fifty-two thousand rather than 52.0."""
    s = text.strip().replace(" ", "").replace(" ", "")
    for suffix in ("kr.", "kr", "DKK", "dkk"):
        s = s.removesuffix(suffix)
    if "," in s and "." in s:
        # whichever separator comes last is the decimal separator
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif "," in s:
        s = s.replace(",", ".")
    elif danish and _DK_THOUSANDS_RE.fullmatch(s):
        s = s.replace(".", "")
    return float(s)


def _num(value: float, field: str) -> float | int:
    if field in INT_FIELDS:
        if value != int(value):
            raise ValueError(f"{field} must be a whole number, got {value}")
        return int(value)
    return int(value) if field == "price_dkk_installed" and value == int(value) else value


def read_csv_rows(path: Path) -> tuple[list[dict[str, str]], bool]:
    """Rows plus whether the file looks Danish-formatted (';' separated)."""
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise UsageError(f"cannot read {path}: {exc}") from exc
    try:
        dialect = csv.Sniffer().sniff(text.splitlines()[0] if text else "", delimiters=",;\t")
        delimiter = dialect.delimiter
    except csv.Error:
        delimiter = ","
    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
    rows = []
    for row in reader:
        clean = {
            (k or "").strip().lower(): (v or "").strip()
            for k, v in row.items()
            if k is not None
        }
        if any(clean.values()):
            rows.append(clean)
    return rows, delimiter == ";"


def _rows_to_products(
    rows: list[dict[str, str]],
    required: tuple[str, ...],
    optional: dict,
    source: str,
    danish: bool = False,
) -> list[dict]:
    if not rows:
        raise UsageError(f"{source}: no data rows")
    missing = [c for c in required if c not in rows[0]]
    if missing:
        raise UsageError(
            f"{source}: missing column(s) {', '.join(missing)}; header must contain "
            f"{', '.join(required)}"
        )
    known = set(required) | set(optional)
    unknown = sorted(set(rows[0]) - known)
    if unknown:
        raise UsageError(f"{source}: unknown column(s) {', '.join(unknown)}")
    products = []
    for n, row in enumerate(rows, start=2):  # header is line 1
        product: dict = {"name": row["name"]}
        if not row["name"]:
            raise UsageError(f"{source} line {n}: empty name")
        for field in [*required[1:], *optional]:
            raw = row.get(field, "")
            if raw == "":
                if field in optional:
                    product[field] = optional[field]
                    continue
                raise UsageError(f"{source} line {n}: {field} is empty")
            try:
                product[field] = _num(parse_number(raw, danish=danish), field)
            except ValueError as exc:
                raise UsageError(f"{source} line {n}: {field}={raw!r} is not a number ({exc})") from exc
        products.append(product)
    return products


def batteries_from_csv(path: Path) -> list[dict]:
    rows, danish = read_csv_rows(path)
    return _rows_to_products(rows, BATTERY_REQUIRED, BATTERY_DEFAULTS, str(path), danish)


def pv_from_csv(path: Path) -> list[dict]:
    rows, danish = read_csv_rows(path)
    return _rows_to_products(rows, PV_REQUIRED, {}, str(path), danish)


def darken(color: str, factor: float = 0.6) -> str:
    h = normalize_hex(color).lstrip("#")
    rgb = [round(int(h[i : i + 2], 16) * factor) for i in (0, 2, 4)]
    return "#" + "".join(f"{c:02x}" for c in rgb)


# --- interactive prompts -----------------------------------------------------


def _prompt(
    label: str,
    *,
    default: str | None = None,
    check: Callable[[str], str | None] | None = None,
    required: bool = True,
    input_fn: Callable[[str], str] = input,
) -> str:
    suffix = f" [{default}]" if default else ""
    while True:
        value = input_fn(f"{label}{suffix}: ").strip()
        if not value and default is not None:
            value = default
        if not value:
            if not required:
                return ""
            print("  required")
            continue
        problem = check(value) if check else None
        if problem:
            print(f"  {problem}")
            continue
        return value


def _check_id(value: str) -> str | None:
    issues = check_tenant_id(value, new=True)
    return issues[0].message if issues else None


def _check_color(value: str) -> str | None:
    if not HEX_COLOR_RE.fullmatch(value):
        return "use a hex colour like #1d7a5f"
    ratio = contrast_ratio(value, "#ffffff")
    if ratio < 4.5:
        print(f"  note: white text on {value} has contrast {ratio:.2f}:1 (< 4.5:1 WCAG AA)")
    return None


def _check_number(value: str) -> str | None:
    try:
        parse_number(value)
    except ValueError:
        return "not a number"
    return None


def fill_interactively(args: argparse.Namespace, input_fn: Callable[[str], str] = input) -> None:
    """Prompt for every required value not given as a flag."""
    print("New installer (tenant) — press Enter to accept [defaults].")
    if not args.id:
        args.id = _prompt("Tenant id (slug, e.g. solfix)", check=_check_id, input_fn=input_fn)
    if not args.name:
        args.name = _prompt("Company name shown in the widget", input_fn=input_fn)
    if not args.primary_color:
        args.primary_color = _prompt(
            "Primary colour (hex)", default="#1d7a5f", check=_check_color, input_fn=input_fn
        )
    if args.logo_url is None:
        args.logo_url = _prompt("Logo URL (https://..., optional)", required=False, input_fn=input_fn)
    if args.contact_email is None:
        args.contact_email = _prompt("Contact email (optional)", required=False, input_fn=input_fn)
    if args.contact_phone is None:
        args.contact_phone = _prompt("Contact phone (optional)", required=False, input_fn=input_fn)
    if args.notify_email is None:
        args.notify_email = _prompt(
            "Email for new leads (optional; empty = lead form off)", required=False, input_fn=input_fn
        )
    if not args.batteries and not getattr(args, "_battery_list", None):
        products = []
        print("Battery products (installed price incl. VAT). Empty name to finish.")
        while True:
            name = _prompt(
                f"  Battery {len(products) + 1} name", required=not products, input_fn=input_fn
            )
            if not name:
                break
            product: dict = {"name": name}
            for field, label in (
                ("capacity_kwh", "capacity kWh"),
                ("power_kw", "power kW"),
                ("price_dkk_installed", "installed price DKK incl. VAT"),
            ):
                product[field] = _num(
                    parse_number(_prompt(f"    {label}", check=_check_number, input_fn=input_fn)),
                    field,
                )
            for field, default in BATTERY_DEFAULTS.items():
                raw = _prompt(f"    {field}", default=str(default), check=_check_number, input_fn=input_fn)
                product[field] = _num(parse_number(raw), field)
            products.append(product)
        args._battery_list = products


# --- build / write -----------------------------------------------------------


def build_tenant(args: argparse.Namespace) -> dict:
    branding: dict = {"name": args.name.strip()}
    branding["logo_url"] = args.logo_url or ""
    primary = args.primary_color
    branding["primary_color"] = normalize_hex(primary) if HEX_COLOR_RE.fullmatch(primary) else primary
    if args.secondary_color:
        sec = args.secondary_color
        branding["secondary_color"] = normalize_hex(sec) if HEX_COLOR_RE.fullmatch(sec) else sec
    elif HEX_COLOR_RE.fullmatch(primary):
        branding["secondary_color"] = darken(primary)
    for field in ("contact_phone", "contact_email", "cta_text", "cta_url"):
        value = getattr(args, field)
        if value:
            branding[field] = value
    if "cta_text" not in branding and "cta_url" not in branding and args.contact_email:
        branding["cta_text"] = "Få et gratis tilbud"
        branding["cta_url"] = f"mailto:{args.contact_email}"

    tenant: dict = {"branding": branding}
    if args.notify_email:
        # Never write the key itself: store a digest (or an env var name).
        leads: dict = {"notify_email": args.notify_email}
        if getattr(args, "leads_api_key_env", None):
            leads["api_key_env"] = args.leads_api_key_env
            args._leads_key = None
        else:
            key = args.leads_api_key or secrets.token_urlsafe(24)
            leads["api_key_sha256"] = hashlib.sha256(key.encode("utf-8")).hexdigest()
            args._leads_key = key
        tenant["leads"] = leads
    batteries = getattr(args, "_battery_list", None)
    if batteries is None:
        batteries = batteries_from_csv(args.batteries)
    tenant["products"] = batteries
    if args.pv_products:
        tenant["pv_products"] = pv_from_csv(args.pv_products)
    return tenant


HEADER = """\
# Tenant: {name}
# Generated by tools/new_tenant.py. Validate after editing:
#   python tools/validate_tenants.py
# The `leads` block is internal (never returned by GET /catalog); the key
# (stored only as api_key_sha256, or read from the env var named by
# api_key_env) gates the /leads endpoints and /admin via X-Leads-Key.
# Battery prices are installed prices incl. VAT (DKK).

"""


def render_yaml(tenant_id: str, tenant: dict) -> str:
    body = yaml.safe_dump(tenant, sort_keys=False, allow_unicode=True, default_flow_style=False, width=100)
    return HEADER.format(name=tenant["branding"]["name"], tid=tenant_id) + body


def print_issues(issues: list[Issue], stream=None) -> None:
    stream = stream or sys.stderr
    for issue in issues:
        print(f"  {issue}", file=stream)


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description=__doc__.split("\n\n")[0], epilog=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--id", help="tenant id: lower-case slug, used as data-tenant and filename")
    ap.add_argument("--name", help="installer company name shown in the widget")
    ap.add_argument("--primary-color", help="brand colour (hex); buttons use white text on it")
    ap.add_argument("--secondary-color", help="hex; default: primary darkened")
    ap.add_argument("--logo-url", help="https URL of the logo (shown 40px high)")
    ap.add_argument("--contact-phone")
    ap.add_argument("--contact-email")
    ap.add_argument("--cta-text", help="call-to-action button text (needs --cta-url)")
    ap.add_argument("--cta-url", help="https:, mailto: or tel: link for the CTA button")
    ap.add_argument("--batteries", type=Path, help="CSV of battery products (see below)")
    ap.add_argument("--pv-products", type=Path, help="optional CSV of PV packages")
    ap.add_argument("--notify-email", help="enables lead capture; new leads are emailed here")
    ap.add_argument(
        "--leads-api-key", help="key for the leads endpoints (default: random); only its SHA-256 is stored"
    )
    ap.add_argument(
        "--leads-api-key-env",
        metavar="NAME",
        help="instead of a stored digest, let the API read the key from env var NAME",
    )
    ap.add_argument("--tenants-dir", type=Path, default=DEFAULT_TENANTS_DIR)
    ap.add_argument("--dry-run", action="store_true", help="validate and print YAML; write nothing")
    ap.add_argument("--strict", action="store_true", help="treat warnings as errors")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("-i", "--interactive", action="store_true", help="prompt for missing values")
    mode.add_argument("--no-input", action="store_true", help="never prompt (CI/scripts)")
    return ap


def main(argv: list[str] | None = None, input_fn: Callable[[str], str] = input) -> int:
    ap = build_parser()
    args = ap.parse_args(argv)

    missing = [f for f in ("id", "name", "primary_color", "batteries") if not getattr(args, f)]
    interactive = args.interactive or (missing and not args.no_input and sys.stdin.isatty())
    try:
        if interactive:
            fill_interactively(args, input_fn=input_fn)
        else:
            if missing:
                ap.print_usage(sys.stderr)
                print(
                    "error: missing " + ", ".join("--" + m.replace("_", "-") for m in missing)
                    + " (or use --interactive)",
                    file=sys.stderr,
                )
                return EXIT_USAGE
            for opt in ("logo_url", "contact_phone", "contact_email", "notify_email"):
                if getattr(args, opt) is None:
                    setattr(args, opt, "")
        if (args.leads_api_key or args.leads_api_key_env) and not args.notify_email:
            raise UsageError(
                "--leads-api-key/--leads-api-key-env need --notify-email (lead capture off otherwise)"
            )
        if args.leads_api_key and args.leads_api_key_env:
            raise UsageError("use either --leads-api-key or --leads-api-key-env, not both")
        if args.leads_api_key is not None and len(args.leads_api_key) < 16:
            raise UsageError("--leads-api-key must be at least 16 characters")
        tenant = build_tenant(args)
    except UsageError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_USAGE
    except (EOFError, KeyboardInterrupt):
        print("\naborted, nothing written", file=sys.stderr)
        return EXIT_USAGE

    tenant_id = args.id
    text = render_yaml(tenant_id, tenant)
    # Validate exactly what will be written (YAML round-trip), with the
    # strict slug rule for new tenant ids.
    issues = validate_tenant_data(tenant_id, yaml.safe_load(text), new=True)
    errors = [i for i in issues if i.severity == "error"]
    warnings = [i for i in issues if i.severity == "warning"]
    if warnings:
        print(f"{len(warnings)} warning(s):", file=sys.stderr)
        print_issues(warnings)
    if errors or (args.strict and warnings):
        print(f"{len(errors)} error(s) — nothing written:", file=sys.stderr)
        print_issues(errors)
        return EXIT_INVALID
    assert not has_errors(issues)

    if args.dry_run:
        sys.stdout.write(text)
        return EXIT_OK

    tenants_dir: Path = args.tenants_dir
    target = tenants_dir / f"{tenant_id}.yaml"
    clash = [
        p for p in (tenants_dir.glob("*.y*ml") if tenants_dir.is_dir() else [])
        if p.stem.lower() == tenant_id.lower()
    ]
    if target.exists() or clash:
        existing = target if target.exists() else clash[0]
        print(f"error: {existing} already exists — refusing to overwrite", file=sys.stderr)
        return EXIT_EXISTS
    tenants_dir.mkdir(parents=True, exist_ok=True)
    try:
        with open(target, "x", encoding="utf-8") as fh:  # 'x' = fail if it appeared meanwhile
            fh.write(text)
    except FileExistsError:
        print(f"error: {target} already exists — refusing to overwrite", file=sys.stderr)
        return EXIT_EXISTS

    print(f"wrote {target}")
    if "leads" in tenant:
        if getattr(args, "_leads_key", None):
            print(
                "lead capture ON. Give the installer this key for /admin and "
                f"/api/v1/tenants/{tenant_id}/leads (header X-Leads-Key). It is shown only "
                f"now; the file stores just its SHA-256: {args._leads_key}"
            )
        else:
            print(
                f"lead capture ON. Set env var {tenant['leads']['api_key_env']} (min. 16 chars) "
                "on the API host; the installer uses that value as X-Leads-Key."
            )
    print("embed snippet:")
    print(f'  <div id="bess-calc" data-tenant="{tenant_id}" data-api="https://API-HOST"></div>')
    print('  <script src="https://API-HOST/widget.js"></script>')
    print("A running API picks up new tenants immediately; edits to an existing tenant need an API restart (cached).")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
