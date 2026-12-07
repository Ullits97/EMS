"""Optional CO2 add-on for POST /api/v1/simulate (off by default).

Enabled per tenant in api/tenants/<id>.yaml:

    co2: true
    # or, with an embodied-CO2 override (kg CO2e per kWh battery capacity):
    co2:
      enabled: true
      embodied_kg_per_kwh: 85

When enabled, the simulate response is the normal SimulationResult plus one
extra top-level key "co2" (besscalc.co2.Co2Estimate). When disabled/absent,
api.main never reaches this module and the response is unchanged.
"""

from __future__ import annotations

from typing import Any

from besscalc.co2 import estimate_co2
from besscalc.data import DataError
from besscalc.economics import run_simulation
from besscalc.models import SimulationRequest
from fastapi import HTTPException
from fastapi.responses import JSONResponse


def co2_settings(tenant_raw: dict) -> dict[str, Any] | None:
    """Parsed `co2` tenant setting, or None when the feature is off."""
    cfg = tenant_raw.get("co2", False)
    if cfg is True:
        return {}
    if isinstance(cfg, dict) and cfg.get("enabled", True):
        out: dict[str, Any] = {}
        if cfg.get("embodied_kg_per_kwh") is not None:
            out["embodied_kg_per_kwh"] = float(cfg["embodied_kg_per_kwh"])
        return out
    return None


def simulate_with_co2(request: SimulationRequest, settings: dict[str, Any]) -> JSONResponse:
    try:
        result = run_simulation(request)
        co2 = estimate_co2(request, embodied_kg_per_kwh=settings.get("embodied_kg_per_kwh"))
    except DataError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    body = result.model_dump(mode="json")
    body["co2"] = co2.model_dump(mode="json")
    return JSONResponse(content=body)
