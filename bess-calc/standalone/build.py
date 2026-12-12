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

import dataclasses

import numpy as np
from besscalc import ENGINE_VERSION, co2, data, format_da, prices
from besscalc.degradation import EOL_SOH, SOH_FLOOR
from besscalc.dispatch.optimal import LABEL_DA as OPTIMAL_LABEL_DA
from besscalc.dispatch.optimal import NAME as OPTIMAL_NAME
from besscalc.dispatch.optimal import pv_forecast_factor
from besscalc.economics import _STRATEGY_SHORT_DA
from besscalc.models import DISCLAIMER
from besscalc.optimal_lifetime import load_optimal_config
from besscalc import price_scenarios  # price-scenarios hook
from besscalc.price_scenarios import load_price_scenario_config
from besscalc.wear import load_wear_config  # wear-cost hook
from besscalc.pv_ownership import EXISTING_PV_ASSUMPTION_DA
from besscalc.simulate import _day_start_indices, make_strategies

from besscalc.ancillary import load_ancillary_config  # ancillary hook
from besscalc.ancillary_sim import load_ancillary_meta, load_capacity_prices

ORIENTATIONS = ("S", "SE_SW", "E_W")
PROFILES = ("base", "base_ev", "base_hp", "base_ev_hp")
STATIC_FILES = ("index.html", "custom_load.js", "engine.js", "shim.js")
WIDGET_BUNDLE = ROOT / "widget" / "dist" / "widget.js"


def _tenant_catalog(tenant_id: str) -> dict:
    """The public catalog exactly as GET /api/v1/tenants/{id}/catalog returns it."""
    from api.main import load_tenant

    return load_tenant(tenant_id).model_dump(mode="json")


def export_reference(out: Path, tenant_id: str = "demo") -> dict:
    """Write reference.json (config + manifest) and reference-data.json (arrays)."""
    out.mkdir(parents=True, exist_ok=True)
    spot = {area: data.load_spot(area) for area in ("DK1", "DK2")}
    idx = spot["DK1"].index
    optimal_cfg = load_optimal_config()
    if not spot["DK2"].index.equals(idx):
        raise ValueError("DK1 and DK2 spot series must share one index")

    cols = {
        "spot_DK1": spot["DK1"].to_numpy(),
        "spot_DK2": spot["DK2"].to_numpy(),
        **{f"pv_{o}": data.load_pv_profile(o).to_numpy() for o in ORIENTATIONS},
        **{f"cons_{p}": data.load_consumption_profile(p).to_numpy() for p in PROFILES},
        "hour": idx.hour.to_numpy().astype(float),
        "winter": np.isin(idx.month.to_numpy(), list(prices.WINTER_MONTHS)).astype(float),
        "month": idx.month.to_numpy().astype(float),  # dso-years hook: per-sheet seasons
        # Strategy C's seeded PV forecast error, shipped as data so both engines
        # use the identical noise (no RNG port needed).
        "pv_forecast_factor": pv_forecast_factor(len(idx), optimal_cfg),
        **_ancillary_columns(idx),  # ancillary hook
    }
    co2_year = co2.co2_data_year("DK1")  # co2 hook: hourly CO2 intensity, if bundled
    if co2_year is not None:
        for area in ("DK1", "DK2"):
            cols[f"co2_{area}"] = co2.co2_intensity(area, idx)
    n = len(idx)
    for name, values in cols.items():
        if len(values) != n:
            raise ValueError(f"{name} has {len(values)} steps, expected {n}")
    history = _price_history(spot, idx)  # price-scenarios hook: historical price years
    blob = np.concatenate(
        [np.asarray(v, dtype="<f8") for v in [*cols.values(), *history["arrays"].values()]]
    ).tobytes()

    tariffs = data.load_tariffs()
    taxes = data.load_taxes()
    manifest = {
        "engine_version": ENGINE_VERSION,
        "disclaimer": DISCLAIMER,
        "n": n,
        "columns": list(cols),
        "reference_year": int(idx[0].year),
        "day_starts": [int(s) for s in _day_start_indices(idx)],
        "start": idx[0].isoformat(),  # operation-chart hook: series start + zone
        "timezone": str(idx.tz),
        "dso_rates": {
            dso: {season: r.tolist() for season, r in prices._band_rates_by_season(dso).items()}
            for dso in tariffs["dsos"]
        },
        "dso_names": {d: c.get("display_name", d) for d, c in tariffs["dsos"].items()},
        "dso_years": _dso_years(tariffs["dsos"]),  # dso-years hook
        "tariff_meta": tariffs.get("meta", {}),
        "energinet_flat": {  # year-indexed like elafgift ("default" = other years)
            str(year): sum(prices._for_year(v, year) for v in tariffs["energinet"].values())
            for year in _energinet_years(tariffs["energinet"])
        },
        "vat_rate": prices._config_value(taxes["vat_rate"]),
        # Energinet production tariff + the DSO's feed-in tariff, per DSO.
        "feed_in_fees": {dso: prices.feed_in_fees(dso) for dso in tariffs["dsos"]},
        "elafgift": {
            scenario: {str(year): prices._for_year(timeline, year) for year in timeline}
            for scenario, timeline in taxes["elafgift_dkk_kwh"].items()
        },
        "sell_side_note_da": taxes.get("sell_side_note_da", ""),
        "labels_da": {
            "orientation": format_da.ORIENTATION_DA,
            "profile": format_da.CONSUMPTION_PROFILE_DA,
            "tax_scenario": format_da.TAX_SCENARIO_DA,
        },
        "existing_pv_assumption_da": EXISTING_PV_ASSUMPTION_DA,
        "defaults": data.load_defaults(),
        "strategy_labels": {
            **{s.name: s.label_da for s in make_strategies()},
            OPTIMAL_NAME: OPTIMAL_LABEL_DA,
        },
        "strategy_short_da": _STRATEGY_SHORT_DA,
        "degradation": {"eol_soh": EOL_SOH, "soh_floor": SOH_FLOOR},
        "optimal_config": dataclasses.asdict(optimal_cfg),
        "price_scenarios": {
            **dataclasses.asdict(load_price_scenario_config()),
            "max_gap": price_scenarios.MAX_GAP,
            "history": history["manifest"],
        },
        "wear_config": dataclasses.asdict(load_wear_config()),  # wear-cost hook
        "meta": data.load_reference_meta(),
        "co2": None if co2_year is None else {"data_year": co2_year},  # co2 hook
        "tenant": _tenant_catalog(tenant_id),
        "ancillary": _ancillary_manifest(),  # ancillary hook
    }
    (out / "reference.json").write_text(
        json.dumps(manifest, ensure_ascii=False, default=str), encoding="utf-8"
    )
    packed = {"encoding": "base64-float64le", "data": base64.b64encode(blob).decode("ascii")}
    (out / "reference-data.json").write_text(json.dumps(packed), encoding="utf-8")
    return manifest


def _price_history(spot: dict, idx) -> dict:
    """Spot series of the price-year scenarios (historic_prices.py), aligned and
    normalised by the engine itself. Historical years are hourly, held flat
    over the four 15-min slots of each hour, so one value per hour is shipped
    (after the regular columns, n/4 float64 each); the reference year is the
    regular spot column."""
    from besscalc.historic_prices import history_token, scenario_spot

    token = history_token()
    ref = int(idx[0].year)
    years = [d.year for d in load_price_scenario_config().scenarios if d.year != ref]
    arrays, stats = {}, {}
    for area in ("DK1", "DK2"):
        stats[area] = {}
        for year in [*years, ref]:
            s = price_scenarios.scenario_stats(area, year, token)
            stats[area][str(year)] = {
                "normalisation_factor": s["normalisation_factor"],
                "daily_spread": s["daily_spread"],
            }
        for year in years:
            values = scenario_spot(area, year, token)[0].to_numpy(dtype=float)
            hourly = values[::4]
            if not np.array_equal(np.repeat(hourly, 4), values):
                raise ValueError(f"{area} {year}: price-year series is not hourly")
            arrays[f"hist_{area}_{year}"] = hourly
    return {
        "arrays": arrays,
        "manifest": {"columns": list(arrays), "length": len(idx) // 4, "stats": stats},
    }


def _dso_years(dsos: dict) -> dict:
    """Per DSO: published sheet years and each sheet's rates, winter months
    and sell-side fees (dso_years.py)."""
    from besscalc import dso_years

    out = {}
    for dso in dsos:
        years = dso_years.published_years(dso)
        out[dso] = {
            "published": years,
            "sheets": {
                str(y): {
                    **{s: r.tolist() for s, r in prices._band_rates_by_season(dso, None, y).items()},
                    "winter_months": sorted(dso_years.winter_months(dso, y)),
                    "feed_in_fees": prices.feed_in_fees(dso, y),
                }
                for y in years
            },
        }
    return out
def _ancillary_columns(idx) -> dict:
    """Weekday + capacity prices of the markets open to households (ancillary.py)."""
    cfg = load_ancillary_config()
    cols = {"weekday": np.asarray(idx.weekday, dtype=float)}
    for market in cfg.markets.values():
        if market.available:
            cols[f"anc_{market.price_column}"] = load_capacity_prices(market.price_column)
    return cols


def _ancillary_manifest() -> dict:
    cfg = load_ancillary_config()
    meta = load_ancillary_meta()
    averages = meta.get("yearly_average_dkk_mw_h", {})
    return {
        "default_power_share": cfg.default_power_share,
        "annual_decline": cfg.annual_decline,
        "floor_share": cfg.floor_share,
        "markets": {key: dataclasses.asdict(m) for key, m in cfg.markets.items()},
        "reference_year": meta.get("reference_year", ""),
        "yearly_average": {
            m.price_column: averages.get(m.price_column, {})
            for m in cfg.markets.values()
            if m.available
        },
    }


def _energinet_years(cfg: dict) -> list:
    """Explicit years of the year-indexed Energinet tariffs, plus "default"."""
    years = {y for v in cfg.values() if isinstance(v, dict) for y in v if y != "default"}
    return [*sorted(years), "default"]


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
