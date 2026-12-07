"""Tenant opt-in for the optional capacity-tariff (effektbetaling) scenario.

Tenant YAML (TenantConfig), both keys optional:

    capacity_tariff_scenarios: true          # show the widget checkbox
    capacity_tariff_design: monthly_peak_17_21   # default: config meta.default_design

The catalog exposes the two fields only when the scenario is switched on, so
catalogs of tenants that do not opt in are byte-identical to before.
"""

from __future__ import annotations

from typing import Any

from besscalc.capacity_tariff_models import default_design_id, load_capacity_tariffs


def check_design(design: str | None) -> str | None:
    """TenantConfig validator: a configured design must exist."""
    if design is not None and design not in load_capacity_tariffs()["designs"]:
        raise ValueError(f"Unknown capacity_tariff_design {design!r} in tenant config")
    return design


def catalog_fields(cfg: Any) -> dict:
    """Extra TenantCatalog kwargs for a tenant config ({} when off).

    Accepts a TenantConfig or a parsed tenant YAML dict."""
    get = cfg.get if isinstance(cfg, dict) else lambda key: getattr(cfg, key, None)
    if not get("capacity_tariff_scenarios"):
        return {}
    design = check_design(get("capacity_tariff_design") or default_design_id())
    return {"capacity_tariff_scenarios": True, "capacity_tariff_design": design}
