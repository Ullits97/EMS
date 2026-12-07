"""Data-subject-rights endpoints (GDPR art. 15/17/20) for installers.

    GET    /api/v1/tenants/{tenant_id}/leads/{lead_id}/export   (X-Leads-Key)
    DELETE /api/v1/tenants/{tenant_id}/leads/{lead_id}          (X-Leads-Key)
           ?mode=delete (default) | anonymise

Mounted inside main.create_app via `build_gdpr_router(require_leads_key)`;
the guard (main.require_leads_key: env/hash key, constant-time compare,
per-IP lockout) is injected to avoid a circular import.
"""

from __future__ import annotations

from typing import Annotated, Any, Callable, Literal

from fastapi import APIRouter, Header, HTTPException, Query, Request

from . import gdpr

LeadsKeyGuard = Callable[[Request, str, "str | None"], Any]


def build_gdpr_router(require_leads_key: LeadsKeyGuard) -> APIRouter:
    router = APIRouter(prefix="/api/v1/tenants/{tenant_id}/leads", tags=["gdpr"])

    @router.get("/{lead_id}/export")
    def export_lead(
        tenant_id: str,
        lead_id: int,
        request: Request,
        x_leads_key: Annotated[str | None, Header(max_length=256)] = None,
    ) -> dict:
        require_leads_key(request, tenant_id, x_leads_key)
        data = gdpr.export_lead(tenant_id, lead_id)
        if data is None:
            raise HTTPException(status_code=404, detail=f"Ukendt lead: {lead_id}")
        return data

    @router.delete("/{lead_id}")
    def erase_lead(
        tenant_id: str,
        lead_id: int,
        request: Request,
        mode: Literal["delete", "anonymise"] = Query(default="delete"),
        x_leads_key: Annotated[str | None, Header(max_length=256)] = None,
    ) -> dict:
        require_leads_key(request, tenant_id, x_leads_key)
        if not gdpr.erase_lead(tenant_id, lead_id, mode):
            raise HTTPException(status_code=404, detail=f"Ukendt lead: {lead_id}")
        return {"id": lead_id, "mode": mode, "ok": True}

    return router
