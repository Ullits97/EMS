#!/usr/bin/env python3
"""Generate a tenant battery product list from the market reference data.

Reads data/reference/battery_market.yaml (researched specs + indicative
Danish installed prices for common home batteries) and writes a `products:`
list in the tenant YAML format (api/tenants/<id>.yaml), or a CSV in the
`batteries.csv` column layout used by tenant onboarding.

Examples:
    python tools/catalog_from_market.py --list
    python tools/catalog_from_market.py --models huawei-luna2000-s0:10,byd-hvs:10.24
    python tools/catalog_from_market.py --models tesla-powerwall-3 \\
        --markup-pct 10 --price-point high -o /tmp/products.yaml
    python tools/catalog_from_market.py --all --format csv -o batteries.csv

A model id alone selects all its size options; `id:kwh` selects the option
whose usable (or nominal) capacity matches. Price = installed price point
(low/mid/high of the indicative range) x (1 + markup-pct/100) + markup-dkk,
rounded. Values not verified against a manufacturer document are reported
on stderr (and in the YAML header); --strict turns them into an error.

Offline and read-only: never touches api/tenants/ unless you point -o there.
Exit codes: 0 ok, 1 invalid data / strict failure, 2 usage error.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

BESS_CALC_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MARKET = BESS_CALC_ROOT / "data" / "reference" / "battery_market.yaml"

for _p in (BESS_CALC_ROOT / "engine" / "src",):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import yaml  # noqa: E402
from pydantic import ValidationError  # noqa: E402

from besscalc.models import BatterySpec  # noqa: E402

EXIT_OK, EXIT_INVALID, EXIT_USAGE = 0, 1, 2

# Column order of tenant-onboarding batteries.csv (required + optional).
CSV_COLUMNS = (
    "name",
    "capacity_kwh",
    "power_kw",
    "price_dkk_installed",
    "roundtrip_efficiency",
    "depth_of_discharge",
    "calendar_degradation_pct_yr",
    "cycle_life",
    "lifetime_years",
)
PRICE_POINTS = ("low", "mid", "high")
OPTION_VALUE_KEYS = ("nominal_kwh", "usable_kwh", "charge_kw", "discharge_kw")
MODEL_VALUE_KEYS = ("roundtrip_efficiency_ac", "depth_of_discharge")


class MarketDataError(ValueError):
    pass


@dataclass
class Generated:
    product: dict[str, Any]
    model_id: str
    price_basis: str
    unverified: list[str] = field(default_factory=list)


# --- loading & validation ----------------------------------------------------


def load_market(path: Path = DEFAULT_MARKET) -> dict:
    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f)
    errors = validate_market(data)
    if errors:
        raise MarketDataError("; ".join(errors))
    return data


def _check_value(v: Any, where: str, sources: dict, errors: list[str], required: bool) -> None:
    if not isinstance(v, dict) or "value" not in v or "verified" not in v or "source" not in v:
        errors.append(f"{where}: must be a mapping with value/source/verified")
        return
    if not isinstance(v["verified"], bool):
        errors.append(f"{where}.verified: must be true/false")
    if v["source"] is not None and v["source"] not in sources:
        errors.append(f"{where}.source: unknown source key {v['source']!r}")
    val = v["value"]
    if val is None:
        if required:
            errors.append(f"{where}.value: required")
        if v["verified"]:
            errors.append(f"{where}: null value cannot be verified")
        return
    if isinstance(val, bool) or not isinstance(val, (int, float)) or val < 0:
        errors.append(f"{where}.value: must be a non-negative number")
    if v["verified"] and v["source"] is None:
        errors.append(f"{where}: verified value needs a source")


def _check_price(p: Any, where: str, sources: dict, errors: list[str]) -> None:
    if not isinstance(p, dict) or not all(k in p for k in ("low", "high", "source", "verified")):
        errors.append(f"{where}: needs low/high/source/verified")
        return
    if not (isinstance(p["low"], (int, float)) and isinstance(p["high"], (int, float))) or not (
        0 < p["low"] <= p["high"]
    ):
        errors.append(f"{where}: need 0 < low <= high")
    if p["source"] not in sources:
        errors.append(f"{where}.source: unknown source key {p['source']!r}")


def validate_market(data: Any) -> list[str]:
    """Structural checks on the reference file; returns error strings."""
    if not isinstance(data, dict):
        return ["top level must be a mapping"]
    errors: list[str] = []
    sources = data.get("sources") or {}
    for key, s in sources.items():
        if not isinstance(s, dict) or not str(s.get("url", "")).startswith("https://"):
            errors.append(f"sources.{key}: needs an https url")
    band = data.get("price_band") or {}
    for k in ("fixed_low", "per_kwh_low", "fixed_high", "per_kwh_high"):
        if not isinstance(band.get(k), (int, float)):
            errors.append(f"price_band.{k}: required number")
    if band.get("source") not in sources:
        errors.append("price_band.source: unknown source key")
    ids: set[str] = set()
    models = data.get("models")
    if not isinstance(models, list) or not models:
        return errors + ["models: must be a non-empty list"]
    for i, m in enumerate(models):
        w = f"models[{i}]"
        mid = m.get("id")
        if not mid or mid in ids:
            errors.append(f"{w}.id: missing or duplicate")
        ids.add(mid)
        for k in ("brand", "model"):
            if not m.get(k):
                errors.append(f"{w}.{k}: required")
        for k in MODEL_VALUE_KEYS:
            _check_value(m.get(k), f"{w}.{k}", sources, errors, required=False)
        warranty = m.get("warranty") or {}
        for k in ("years", "cycles", "end_capacity_pct"):
            _check_value(warranty.get(k), f"{w}.warranty.{k}", sources, errors, required=False)
        opts = m.get("options")
        if not isinstance(opts, list) or not opts:
            errors.append(f"{w}.options: must be a non-empty list")
            continue
        for j, o in enumerate(opts):
            ow = f"{w}.options[{j}]"
            for k in OPTION_VALUE_KEYS:
                _check_value(o.get(k), f"{ow}.{k}", sources, errors, required=True)
            u, n = (o.get(k) or {} for k in ("usable_kwh", "nominal_kwh"))
            if isinstance(u.get("value"), (int, float)) and isinstance(n.get("value"), (int, float)):
                if u["value"] > n["value"] + 1e-9:
                    errors.append(f"{ow}: usable_kwh > nominal_kwh")
            for pk in ("price_dkk_incl_vat", "price_cross_check"):
                if pk in o:
                    _check_price(o[pk], f"{ow}.{pk}", sources, errors)
    return errors


# --- selection ---------------------------------------------------------------


def _models_by_id(data: dict) -> dict[str, dict]:
    return {m["id"]: m for m in data["models"]}


def select(data: dict, specs: list[str]) -> list[tuple[dict, dict]]:
    """Resolve 'id' / 'id:kwh' specs into (model, option) pairs, in order."""
    by_id = _models_by_id(data)
    out: list[tuple[dict, dict]] = []
    for spec in specs:
        spec = spec.strip()
        if not spec:
            continue
        mid, _, kwh = spec.partition(":")
        if mid not in by_id:
            raise KeyError(f"unknown model id {mid!r} (see --list)")
        model = by_id[mid]
        if not kwh:
            out += [(model, o) for o in model["options"]]
            continue
        try:
            want = float(kwh.replace(",", "."))
        except ValueError:
            raise KeyError(f"bad kWh in {spec!r}") from None
        match = [
            o
            for o in model["options"]
            if abs(o["usable_kwh"]["value"] - want) < 0.051 or abs(o["nominal_kwh"]["value"] - want) < 0.051
        ]
        if not match:
            sizes = ", ".join(f"{o['usable_kwh']['value']:g}" for o in model["options"])
            raise KeyError(f"{mid} has no {want:g} kWh option (usable: {sizes})")
        out.append((model, match[0]))
    return out


# --- building ----------------------------------------------------------------


def price_range(data: dict, option: dict) -> tuple[float, float, str, bool]:
    """(low, high, basis, verified) for an option: its own price or the size band."""
    own = option.get("price_dkk_incl_vat")
    if own:
        return float(own["low"]), float(own["high"]), f"model-specific ({own['source']})", bool(own["verified"])
    band = data["price_band"]
    usable = option["usable_kwh"]["value"]
    rnd = band.get("rounding", 1000)
    low = round((band["fixed_low"] + band["per_kwh_low"] * usable) / rnd) * rnd
    high = round((band["fixed_high"] + band["per_kwh_high"] * usable) / rnd) * rnd
    return float(low), float(high), "dk_market_band", bool(band.get("verified"))


def _val(v: dict | None, default: Any, label: str, unverified: list[str]) -> Any:
    if v is None or v.get("value") is None:
        unverified.append(f"{label} (missing, default {default})")
        return default
    if not v.get("verified"):
        unverified.append(label)
    return v["value"]


def build_product(
    data: dict,
    model: dict,
    option: dict,
    *,
    markup_pct: float = 0.0,
    markup_dkk: float = 0.0,
    price_point: str = "mid",
    rounding: int = 500,
    lifetime_years: int | None = None,
) -> Generated:
    if price_point not in PRICE_POINTS:
        raise ValueError(f"price_point must be one of {PRICE_POINTS}")
    d = data.get("defaults") or {}
    unv: list[str] = []
    nominal = _val(option["nominal_kwh"], None, "nominal_kwh", unv)
    usable = _val(option["usable_kwh"], None, "usable_kwh", unv)
    charge = _val(option["charge_kw"], None, "charge_kw", unv)
    discharge = _val(option["discharge_kw"], None, "discharge_kw", unv)
    rte = _val(model.get("roundtrip_efficiency_ac"), d.get("roundtrip_efficiency_ac", 0.90), "roundtrip_efficiency", unv)
    warranty = model.get("warranty") or {}
    cycles_v = warranty.get("cycles") or {}
    cycle_life = int(cycles_v["value"]) if cycles_v.get("value") else int(d.get("cycle_life", 6000))

    low, high, basis, price_verified = price_range(data, option)
    if not price_verified:
        unv.append("price")
    base = {"low": low, "mid": (low + high) / 2, "high": high}[price_point]
    price = base * (1 + markup_pct / 100.0) + markup_dkk
    price = round(price / rounding) * rounding if rounding > 0 else round(price)

    product = {
        "name": f"{model['brand']} {model['model']} {usable:g} kWh",
        "capacity_kwh": round(float(nominal), 3),
        # Engine uses one symmetric limit; take the lower of charge/discharge.
        "power_kw": round(float(min(charge, discharge)), 3),
        "roundtrip_efficiency": round(float(rte), 3),
        "depth_of_discharge": round(min(1.0, float(usable) / float(nominal)), 3),
        "calendar_degradation_pct_yr": float(d.get("calendar_degradation_pct_yr", 1.5)),
        "cycle_life": cycle_life,
        "lifetime_years": int(lifetime_years or d.get("lifetime_years", 15)),
        "price_dkk_installed": int(price),
    }
    BatterySpec(**product)  # raises ValidationError on nonsense
    return Generated(product=product, model_id=model["id"], price_basis=basis, unverified=unv)


def generate(data: dict, specs: list[str], **kw: Any) -> list[Generated]:
    out = [build_product(data, m, o, **kw) for m, o in select(data, specs)]
    names = [g.product["name"] for g in out]
    dupes = {n for n in names if names.count(n) > 1}
    if dupes:
        raise KeyError(f"duplicate selection: {', '.join(sorted(dupes))}")
    return out


# --- rendering ---------------------------------------------------------------


def render_yaml(items: list[Generated], data: dict, settings: str) -> str:
    lines = [
        "# Generated by tools/catalog_from_market.py — paste under a tenant's",
        "# `products:` (api/tenants/<id>.yaml) or merge by hand.",
        f"# Market data researched {data.get('researched')}; {settings}",
        "# Prices are INDICATIVE (installed, incl. moms) — replace with your own.",
    ]
    for g in items:
        if g.unverified:
            lines.append(f"#   {g.product['name']}: unverified -> {', '.join(g.unverified)}")
    body = yaml.safe_dump({"products": [g.product for g in items]}, sort_keys=False, allow_unicode=True)
    return "\n".join(lines) + "\n\n" + body


def render_csv(items: list[Generated]) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=CSV_COLUMNS, lineterminator="\n")
    w.writeheader()
    for g in items:
        w.writerow(g.product)
    return buf.getvalue()


def render_json(items: list[Generated]) -> str:
    return json.dumps(
        [
            {"product": g.product, "model_id": g.model_id, "price_basis": g.price_basis, "unverified": g.unverified}
            for g in items
        ],
        ensure_ascii=False,
        indent=2,
    ) + "\n"


def render_list(data: dict) -> str:
    rows = []
    for m in data["models"]:
        sizes = ", ".join(f"{o['usable_kwh']['value']:g}" for o in m["options"])
        rows.append(f"{m['id']:<24} {m['brand']} {m['model']}  [usable kWh: {sizes}]")
    return "\n".join(rows) + "\n"


# --- CLI ---------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--market", type=Path, default=DEFAULT_MARKET, help="market reference YAML")
    ap.add_argument("--list", action="store_true", help="list model ids and sizes")
    ap.add_argument("--models", action="append", default=[], help="comma list of id or id:kWh (repeatable)")
    ap.add_argument("--all", action="store_true", help="every option of every model")
    ap.add_argument("--markup-pct", type=float, default=0.0, help="percent added to the price point")
    ap.add_argument("--markup-dkk", type=float, default=0.0, help="fixed DKK added after the percent")
    ap.add_argument("--price-point", choices=PRICE_POINTS, default="mid")
    ap.add_argument("--round", dest="rounding", type=int, default=500, help="round price to N DKK")
    ap.add_argument("--lifetime-years", type=int, default=None)
    ap.add_argument("--format", choices=("yaml", "csv", "json"), default="yaml")
    ap.add_argument("-o", "--output", type=Path, help="write here instead of stdout")
    ap.add_argument("--strict", action="store_true", help="fail if any used value is unverified")
    args = ap.parse_args(argv)

    try:
        data = load_market(args.market)
    except (OSError, yaml.YAMLError, MarketDataError) as exc:
        print(f"error: market data: {exc}", file=sys.stderr)
        return EXIT_INVALID
    if args.list:
        sys.stdout.write(render_list(data))
        return EXIT_OK

    specs = [s for chunk in args.models for s in chunk.split(",")]
    if args.all:
        specs = [m["id"] for m in data["models"]]
    if not specs:
        print("error: give --models, --all or --list", file=sys.stderr)
        return EXIT_USAGE
    try:
        items = generate(
            data,
            specs,
            markup_pct=args.markup_pct,
            markup_dkk=args.markup_dkk,
            price_point=args.price_point,
            rounding=args.rounding,
            lifetime_years=args.lifetime_years,
        )
    except KeyError as exc:
        print(f"error: {exc.args[0]}", file=sys.stderr)
        return EXIT_USAGE
    except ValidationError as exc:
        print(f"error: generated product invalid: {exc}", file=sys.stderr)
        return EXIT_INVALID

    for g in items:
        if g.unverified:
            print(f"warning: {g.product['name']}: unverified {', '.join(g.unverified)}", file=sys.stderr)
    if args.strict and any(g.unverified for g in items):
        print("error: --strict and unverified values used", file=sys.stderr)
        return EXIT_INVALID

    settings = f"price point {args.price_point}, markup {args.markup_pct:g} % + {args.markup_dkk:g} kr"
    text = {"yaml": lambda: render_yaml(items, data, settings), "csv": lambda: render_csv(items),
            "json": lambda: render_json(items)}[args.format]()
    if args.output:
        args.output.write_text(text, encoding="utf-8")
        print(f"wrote {len(items)} product(s) to {args.output}", file=sys.stderr)
    else:
        sys.stdout.write(text)
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
