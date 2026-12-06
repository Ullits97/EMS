"""Tenant opt-in for the optional capacity-tariff (effektbetaling) scenario.

Tenant YAML (api/tenants/<id>.yaml), both keys optional:

    capacity_tariff_scenarios: true          # show the widget checkbox
    capacity_tariff_design: monthly_peak_17_21   # default: config meta.default_design

The catalog exposes the two fields only when the scenario is switched on, so
catalogs of tenants that do not opt in are byte-identical to before.
"""

from __future__ import annotations

from besscalc.capacity_tariff_models import default_design_id, load_capacity_tariffs


def catalog_fields(raw_tenant: dict) -> dict:
    """Extra TenantCatalog kwargs for a parsed tenant YAML ({} when off)."""
    if not raw_tenant.get("capacity_tariff_scenarios"):
        return {}
    design = raw_tenant.get("capacity_tariff_design") or default_design_id()
    if design not in load_capacity_tariffs()["designs"]:
        raise ValueError(f"Unknown capacity_tariff_design {design!r} in tenant config")
    return {"capacity_tariff_scenarios": True, "capacity_tariff_design": design}
