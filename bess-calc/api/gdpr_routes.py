"""Data-subject-rights endpoints (GDPR art. 15/17/20) for installers.

    GET    /api/v1/tenants/{tenant_id}/leads/{lead_id}/export   (X-Leads-Key)
    DELETE /api/v1/tenants/{tenant_id}/leads/{lead_id}          (X-Leads-Key)
           ?mode=delete (default) | anonymise

Mounted from main.py via `build_gdpr_router(_load_tenant_raw)`; the tenant
loader is injected to avoid a circular import.
"""

from __future__ import annotations

from typing import Callable, Literal

from fastapi import APIRouter, Header, HTTPException, Query

from . import gdpr


def require_leads_key(
    load_tenant_raw: Callable[[str], dict], tenant_id: str, x_leads_key: str | None
) -> dict:
    """Leads-key guard shared by the installer endpoints: 404 on unknown
    tenant (raised by the loader), 403 unless X-Leads-Key matches."""
    raw = load_tenant_raw(tenant_id)
    if not gdpr.leads_key_ok(raw, x_leads_key):
        raise HTTPException(status_code=403, detail="Manglende eller forkert X-Leads-Key")
    return raw


def build_gdpr_router(load_tenant_raw: Callable[[str], dict]) -> APIRouter:
    router = APIRouter(prefix="/api/v1/tenants/{tenant_id}/leads", tags=["gdpr"])

    @router.get("/{lead_id}/export")
    def export_lead(
        tenant_id: str, lead_id: int, x_leads_key: str | None = Header(default=None)
    ) -> dict:
        require_leads_key(load_tenant_raw, tenant_id, x_leads_key)
        data = gdpr.export_lead(tenant_id, lead_id)
        if data is None:
            raise HTTPException(status_code=404, detail=f"Ukendt lead: {lead_id}")
        return data

    @router.delete("/{lead_id}")
    def erase_lead(
        tenant_id: str,
        lead_id: int,
        mode: Literal["delete", "anonymise"] = Query(default="delete"),
        x_leads_key: str | None = Header(default=None),
    ) -> dict:
        require_leads_key(load_tenant_raw, tenant_id, x_leads_key)
        if not gdpr.erase_lead(tenant_id, lead_id, mode):
            raise HTTPException(status_code=404, detail=f"Ukendt lead: {lead_id}")
        return {"id": lead_id, "mode": mode, "ok": True}

    return router
