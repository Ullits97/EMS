"""Optional savings-tracker endpoint (tenant flag `savings_tracker`, off by default).

    POST /api/v1/tenants/{tenant_id}/savings-tracker

Body: ``SavingsTrackerRequest`` (the original calculation + metered CSV text).
Returns 404 unless the tenant YAML has ``savings_tracker: true``, so tenants
that have not opted in see no new behaviour. Kept out of the OpenAPI schema
so the published API description is unchanged while the feature is opt-in.

The flag is read straight from the tenant YAML here (not via main.py's
tenant loader) so this module stays self-contained.
"""

from __future__ import annotations

import os
from pathlib import Path

import yaml
from fastapi import APIRouter, HTTPException

from besscalc.data import DataError
from besscalc.savings_tracker import (
    SavingsTrackerError,
    SavingsTrackerRequest,
    SavingsTrackerResult,
    run_savings_tracker,
)

TENANTS_DIR = Path(__file__).parent / "tenants"

router = APIRouter()


def _tenant_raw(tenant_id: str) -> dict:
    safe = "".join(c for c in tenant_id if c.isalnum() or c in "-_")
    base = Path(os.environ.get("BESSCALC_TENANTS_DIR") or TENANTS_DIR)
    path = base / f"{safe}.yaml"
    if not safe or safe != tenant_id or not path.is_file():
        raise HTTPException(status_code=404, detail=f"Ukendt tenant: {tenant_id}")
    with open(path, encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def savings_tracker_enabled(tenant_raw: dict) -> bool:
    return tenant_raw.get("savings_tracker", False) is True


@router.post(
    "/api/v1/tenants/{tenant_id}/savings-tracker",
    response_model=SavingsTrackerResult,
    include_in_schema=False,
)
def savings_tracker(tenant_id: str, body: SavingsTrackerRequest) -> SavingsTrackerResult:
    if not savings_tracker_enabled(_tenant_raw(tenant_id)):  # 404 on unknown tenant too
        raise HTTPException(
            status_code=404, detail="Besparelsesopfølgning er ikke aktiveret for denne tenant"
        )
    try:
        return run_savings_tracker(body)
    except SavingsTrackerError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except DataError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
