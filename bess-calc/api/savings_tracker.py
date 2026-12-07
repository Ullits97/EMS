"""Optional savings-tracker endpoint (tenant flag `savings_tracker`, off by default).

    POST /api/v1/tenants/{tenant_id}/savings-tracker

Body: ``SavingsTrackerRequest`` (the original calculation + metered CSV text).
Returns 404 unless the tenant YAML has ``savings_tracker: true``, so tenants
that have not opted in see no new behaviour. Kept out of the OpenAPI schema
so the published API description is unchanged while the feature is opt-in.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from besscalc.data import DataError
from besscalc.savings_tracker import (
    SavingsTrackerError,
    SavingsTrackerRequest,
    SavingsTrackerResult,
    run_savings_tracker,
)

router = APIRouter()


def savings_tracker_enabled(tenant_raw: dict) -> bool:
    return bool(tenant_raw.get("savings_tracker", False))


@router.post(
    "/api/v1/tenants/{tenant_id}/savings-tracker",
    response_model=SavingsTrackerResult,
    include_in_schema=False,
)
def savings_tracker(tenant_id: str, body: SavingsTrackerRequest) -> SavingsTrackerResult:
    from .main import _load_tenant_raw  # late import: main includes this router

    if not savings_tracker_enabled(_load_tenant_raw(tenant_id)):  # 404 on unknown tenant too
        raise HTTPException(
            status_code=404, detail="Besparelsesopfølgning er ikke aktiveret for denne tenant"
        )
    try:
        return run_savings_tracker(body)
    except SavingsTrackerError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except DataError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
