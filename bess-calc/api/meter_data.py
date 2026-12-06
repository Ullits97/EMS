"""Tenant opt-in for household meter data upload (Eloverblik CSV).

Off by default. A tenant enables it with `meter_data_upload: true` in its
YAML; the public catalog then advertises the flag plus the engine's reference
year (the widget aligns the uploaded period onto that year in the browser).
With the flag off the catalog JSON is unchanged (fields are excluded) and
/simulate rejects requests carrying a `consumption_series`.
"""

from __future__ import annotations

from fastapi import HTTPException

from besscalc.data import load_reference_meta
from besscalc.models import SimulationRequest


def meter_data_enabled(raw_tenant: dict) -> bool:
    return bool(raw_tenant.get("meter_data_upload", False))


def meter_data_catalog_fields(raw_tenant: dict) -> dict:
    """Extra TenantCatalog kwargs; empty when the tenant has not opted in."""
    if not meter_data_enabled(raw_tenant):
        return {}
    return {
        "meter_data_upload": True,
        "reference_year": int(load_reference_meta().get("reference_year", 2025)),
    }


def check_meter_data_allowed(raw_tenant: dict, request: SimulationRequest) -> None:
    if request.consumption.consumption_series is not None and not meter_data_enabled(raw_tenant):
        raise HTTPException(
            status_code=422,
            detail="Upload af egne måledata er ikke slået til for denne forhandler.",
        )
