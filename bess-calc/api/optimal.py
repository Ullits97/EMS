"""Opt-in strategy C ("Optimeret styring (avanceret)") for the API.

Enabled per tenant with ``optimal_dispatch: true`` in ``tenants/<id>.yaml``.
Requests opt in with ``"strategies": [..., "optimal"]``. Responses of tenants
or requests without the flag are untouched (byte-identical to the default
path), which is why the extra keys are added on a plain JSONResponse here
instead of on the shared response models.
"""

from __future__ import annotations

from besscalc.models import SimulationRequest
from besscalc.optimal_economics import run_simulation_optimal
from fastapi import HTTPException
from fastapi.responses import JSONResponse

OPTIMAL = "optimal"


def tenant_optimal_enabled(tenant_raw: dict) -> bool:
    return bool((tenant_raw or {}).get("optimal_dispatch", False))


def wants_optimal(strategies: list[str] | None) -> bool:
    return bool(strategies) and OPTIMAL in strategies


def catalog_response(catalog, tenant_raw: dict):
    """Catalog unchanged unless the tenant enabled strategy C."""
    if not tenant_optimal_enabled(tenant_raw):
        return catalog
    return JSONResponse(
        content={**catalog.model_dump(mode="json"), "optimal_dispatch": True}
    )


def simulate_optimal(request: SimulationRequest, tenant_raw: dict) -> JSONResponse:
    if not tenant_optimal_enabled(tenant_raw):
        raise HTTPException(
            status_code=403,
            detail="Optimeret styring (avanceret) er ikke aktiveret for denne forhandler.",
        )
    result, report = run_simulation_optimal(request)
    content = result.model_dump(mode="json")
    content["optimal_dispatch"] = report.model_dump(mode="json")
    return JSONResponse(content=content)
