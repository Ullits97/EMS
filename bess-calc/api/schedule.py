"""Opt-in next-day schedule export endpoint ("schedule export" feature).

    POST /api/v1/tenants/{tenant_id}/schedule[?format=ha]

Disabled unless the tenant YAML sets ``schedule_export: true`` — a tenant
without the flag (or with ``false``) gets 404, exactly as if the route did
not exist. Default response is the full plan JSON; ``format=ha`` returns the
Home Assistant RESTful-sensor shape (``state`` + ``attributes``).

Planning logic lives in ``besscalc.schedule`` (strategy B reused); this
module only wires it to HTTP and the tenant flag.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from typing import Literal

from besscalc.data import DataError
from besscalc.schedule import ScheduleRequest, build_schedule, to_home_assistant
from fastapi import APIRouter, HTTPException, Query


def schedule_export_enabled(raw_tenant: dict) -> bool:
    return raw_tenant.get("schedule_export") is True


def build_schedule_router(load_tenant_raw: Callable[[str], dict]) -> APIRouter:
    """Router factory; takes main's tenant loader to avoid a circular import."""
    router = APIRouter()

    @router.post("/api/v1/tenants/{tenant_id}/schedule")
    def tenant_schedule(
        tenant_id: str,
        body: ScheduleRequest,
        format: Literal["json", "ha"] = Query(default="json"),
        now: dt.datetime | None = Query(
            default=None, description="Override 'now' for the HA state (testing)"
        ),
    ) -> dict:
        raw = load_tenant_raw(tenant_id)  # 404 on unknown tenant
        if not schedule_export_enabled(raw):
            raise HTTPException(status_code=404, detail="Not Found")
        try:
            schedule = build_schedule(body, today=now)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except DataError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        if format == "ha":
            return to_home_assistant(schedule, now=now)
        return schedule.model_dump()

    return router
