"""Tenant opt-in for household meter data upload (Eloverblik CSV).

Off by default. A tenant enables it with `meter_data_upload: true` in its
YAML (TenantConfig); the public catalog then advertises the flag plus the
engine's reference year (the widget aligns the uploaded period onto that year
in the browser). With the flag off the catalog JSON is unchanged (fields are
omitted) and the simulate endpoints reject requests carrying a
`consumption_series`.
"""

from __future__ import annotations

from typing import Any

from besscalc.data import load_reference_meta
from besscalc.models import SimulationRequest

NOT_ENABLED_MESSAGE = "Upload af egne måledata er ikke slået til for denne forhandler."


def meter_data_enabled(cfg: Any) -> bool:
    """Accepts a TenantConfig or a parsed tenant YAML dict."""
    if isinstance(cfg, dict):
        return bool(cfg.get("meter_data_upload", False))
    return bool(getattr(cfg, "meter_data_upload", False))


def meter_data_catalog_fields(cfg: Any) -> dict:
    """Extra TenantCatalog kwargs; empty when the tenant has not opted in."""
    if not meter_data_enabled(cfg):
        return {}
    return {
        "meter_data_upload": True,
        "reference_year": int(load_reference_meta().get("reference_year", 2025)),
    }


def meter_data_allowed(cfg: Any, request: SimulationRequest) -> bool:
    """False when the request carries a series the tenant has not enabled."""
    return request.consumption.consumption_series is None or meter_data_enabled(cfg)
