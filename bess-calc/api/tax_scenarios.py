"""Opt-in endpoint: Danish elafgift/tariff policy scenarios.

    POST /api/v1/tax-scenarios   {tenant_id, request}  -> TaxScenariosResult

Enabled per tenant with `tax_scenarios: true` in api/tenants/<id>.yaml.
When off (the default) the endpoint answers 204 No Content and the widget
hides the section; 204 rather than 403 so non-enabled embeds don't log a
failed request in the browser console on every result. Kept out of the
OpenAPI schema so existing API outputs stay byte-identical when unused.
Self-contained (own tenant-file read) so it merges cleanly with branches that
restructure api/main.py: wiring it in is a single `include_router` line.
"""

from __future__ import annotations

from pathlib import Path

import yaml
from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, Field

from besscalc.data import DataError
from besscalc.models import SimulationRequest
from besscalc.tax_scenarios import TaxScenariosResult, compute_tax_scenarios

TENANTS_DIR = Path(__file__).parent / "tenants"

router = APIRouter(include_in_schema=False)


class TaxScenariosRequest(BaseModel):
    tenant_id: str = Field(default="demo", min_length=1, max_length=64)
    request: SimulationRequest


def tenant_enabled(tenant_id: str) -> bool:
    """True iff the tenant YAML sets `tax_scenarios: true`. 404 if unknown."""
    safe = "".join(c for c in tenant_id if c.isalnum() or c in "-_")
    path = TENANTS_DIR / f"{safe}.yaml"
    if safe != tenant_id or not path.exists():
        raise HTTPException(status_code=404, detail=f"Ukendt tenant: {tenant_id}")
    with open(path, encoding="utf-8") as fh:
        raw = yaml.safe_load(fh) or {}
    return raw.get("tax_scenarios") is True


@router.post(
    "/api/v1/tax-scenarios",
    response_model=TaxScenariosResult,
    responses={204: {"description": "Feature not enabled for this tenant"}},
)
def tax_scenarios(body: TaxScenariosRequest):
    if not tenant_enabled(body.tenant_id):
        return Response(status_code=204)
    try:
        return compute_tax_scenarios(body.request)
    except DataError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
