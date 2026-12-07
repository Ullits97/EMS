"""Build the serverless browser demo into a self-contained static folder.

The folder holds the unchanged widget bundle, the JavaScript engine port, a
fetch shim that answers the widget's API calls in-page, and the reference
data exported through the engine's own loaders (so the JS engine sees exactly
what the Python engine sees). Reference arrays are shipped as base64 inside
JSON because some static hosts only serve standard web media types.

    python standalone/build.py [--out standalone/dist] [--tenant demo]
"""

from __future__ import annotations

import argparse
import base64
import json
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
for p in (ROOT / "engine" / "src", ROOT):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import numpy as np  # noqa: E402
from besscalc import ENGINE_VERSION, data, degradation, prices, sensitivity  # noqa: E402
from besscalc.models import DISCLAIMER  # noqa: E402
from besscalc.provenance import all_config_values  # noqa: E402
from besscalc.simulate import _day_start_indices, make_strategies  # noqa: E402
from besscalc.texts import TEXTS  # noqa: E402

ORIENTATIONS = ("S", "SE_SW", "E_W")
# Load components composed at runtime (components/consumption.py), stored as raw
# columns of consumption_profiles.parquet; the JS engine normalizes them itself.
LOAD_COMPONENTS = ("base", "ev_evening", "ev_night", "hp")
STATIC_FILES = ("index.html", "engine.js", "shim.js")
WIDGET_BUNDLE = ROOT / "widget" / "dist" / "widget.js"


def _tenant_catalog(tenant_id: str) -> dict:
    """The public catalog exactly as GET /api/v1/tenants/{id}/catalog returns it."""
    from api.main import TenantCatalog
    from api.tenant_config import load_tenant_config

    cfg = load_tenant_config(tenant_id)
    return TenantCatalog(
        tenant_id=tenant_id,
        branding=cfg.branding,
        products=cfg.products,
        pv_products=cfg.pv_products,
        leads_enabled=cfg.leads_enabled,
        default_language=cfg.default_language,
        languages=cfg.ui_languages,
    ).model_dump(mode="json")


def _api_bounds() -> dict:
    """api/main.py check_request_bounds limits (with their message formatting)."""
    from api import main as api_main

    return {
        "max_abs_value": api_main._MAX_ABS_VALUE,
        "max_abs_label": f"{api_main._MAX_ABS_VALUE:.0e}",
        "upper": [
            [section, field, bound, f"{bound:g}"]
            for (section, field), bound in api_main._UPPER_BOUNDS.items()
        ],
    }


def _config_values() -> list[dict]:
    """Tariff/tax provenance for the data-quality assumption line (provenance.py)."""
    return [
        {
            "path": v.path,
            "verified": v.verified,
            "valid_from": v.valid_from.isoformat() if v.valid_from else None,
            "valid_to": v.valid_to.isoformat() if v.valid_to else None,
        }
        for v in all_config_values()
    ]


def export_reference(out: Path, tenant_id: str = "demo") -> dict:
    """Write reference.json (config + manifest) and reference-data.json (arrays)."""
    out.mkdir(parents=True, exist_ok=True)
    spot = {area: data.load_spot(area) for area in ("DK1", "DK2")}
    idx = spot["DK1"].index
    if not spot["DK2"].index.equals(idx):
        raise ValueError("DK1 and DK2 spot series must share one index")

    cols = {
        "spot_DK1": spot["DK1"].to_numpy(),
        "spot_DK2": spot["DK2"].to_numpy(),
        **{f"pv_{o}": data.load_pv_profile(o).to_numpy() for o in ORIENTATIONS},
        **{f"cons_{c}": data.load_consumption_profile(c).to_numpy() for c in LOAD_COMPONENTS},
        "hour": idx.hour.to_numpy().astype(float),
        "winter": np.isin(idx.month.to_numpy(), list(prices.WINTER_MONTHS)).astype(float),
    }
    n = len(idx)
    for name, values in cols.items():
        if len(values) != n:
            raise ValueError(f"{name} has {len(values)} steps, expected {n}")
    blob = np.concatenate([np.asarray(v, dtype="<f8") for v in cols.values()]).tobytes()

    tariffs = data.load_tariffs()
    taxes = data.load_taxes()
    manifest = {
        "engine_version": ENGINE_VERSION,
        "disclaimer": DISCLAIMER,
        "n": n,
        "columns": list(cols),
        "reference_year": int(idx[0].year),
        "day_starts": [int(s) for s in _day_start_indices(idx)],
        "dso_rates": {
            dso: {season: r.tolist() for season, r in prices._band_rates_by_season(dso).items()}
            for dso in tariffs["dsos"]
        },
        "dso_names": {d: c.get("display_name", d) for d, c in tariffs["dsos"].items()},
        "tariff_meta": tariffs.get("meta", {}),
        "energinet_flat": prices.energinet_flat(),
        "vat_rate": taxes["vat_rate"],
        "feed_in_fees": prices.feed_in_fees(),
        "elafgift": {
            scenario: {str(year): float(v) for year, v in timeline.items()}
            for scenario, timeline in taxes["elafgift_dkk_kwh"].items()
        },
        "sell_side_notes": {lang: taxes.get(f"sell_side_note_{lang}", "") for lang in TEXTS},
        "defaults": data.load_defaults(),
        "strategy_labels": {s.name: s.label_da for s in make_strategies()},
        "meta": data.load_reference_meta(),
        "texts": TEXTS,
        "config_values": _config_values(),
        "constants": {
            "step_hours": data.STEP_HOURS,
            "eol_soh": degradation.EOL_SOH,
            "soh_floor": degradation.SOH_FLOOR,
        },
        "sensitivity": {
            "spot_low": sensitivity.SPOT_LOW,
            "spot_high": sensitivity.SPOT_HIGH,
            "tariff_low": sensitivity.TARIFF_LOW,
            "tariff_high": sensitivity.TARIFF_HIGH,
            "discount_delta": sensitivity.DISCOUNT_DELTA,
            "tiny_dkk": sensitivity._TINY_DKK,
            "max_approximation_error_pct": sensitivity.MAX_APPROXIMATION_ERROR_PCT,
        },
        "api_bounds": _api_bounds(),
        "tenant": _tenant_catalog(tenant_id),
    }
    (out / "reference.json").write_text(
        json.dumps(manifest, ensure_ascii=False, default=str), encoding="utf-8"
    )
    packed = {"encoding": "base64-float64le", "data": base64.b64encode(blob).decode("ascii")}
    (out / "reference-data.json").write_text(json.dumps(packed), encoding="utf-8")
    return manifest


def build(out: Path, tenant_id: str = "demo") -> Path:
    if not WIDGET_BUNDLE.exists():
        raise FileNotFoundError(f"{WIDGET_BUNDLE} missing — run `npm run build` in widget/")
    if out.exists():
        shutil.rmtree(out)
    export_reference(out, tenant_id)
    for name in STATIC_FILES:
        shutil.copy2(HERE / name, out / name)
    page = out / "index.html"
    html = page.read_text(encoding="utf-8")
    if tenant_id != "demo":
        html = html.replace('data-tenant="demo"', f'data-tenant="{tenant_id}"')
    page.write_text(html, encoding="utf-8")
    shutil.copy2(WIDGET_BUNDLE, out / "widget.js")
    return out


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=HERE / "dist")
    parser.add_argument("--tenant", default="demo")
    args = parser.parse_args(argv)
    out = build(args.out.resolve(), args.tenant)
    total = sum(f.stat().st_size for f in out.iterdir())
    print(f"Built {out} ({total / 1e6:.1f} MB): {', '.join(sorted(f.name for f in out.iterdir()))}")


if __name__ == "__main__":
    main()
