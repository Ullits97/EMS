"""Optional warranty check for /api/v1/simulate (opt-in per tenant).

Tenant YAML:

    warranty_check: true          # default false: feature fully off
    products:
      - name: "Standard 10 kWh"
        ...
        warranty:                 # optional per product
          years: 10
          throughput_mwh: 30      # and/or cycles: 6000
          end_capacity_pct: 70

When enabled and the requested battery's name matches a catalog product with
a `warranty` block, the simulate response gains a top-level `warranty`
object (besscalc.warranty.WarrantyCheck). Otherwise the response is exactly
the plain SimulationResult. The catalog endpoint is never changed
(BatterySpec ignores the extra `warranty` key).
"""

from __future__ import annotations

import logging

from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from besscalc.models import SimulationRequest
from besscalc.warranty import WarrantyTerms, run_simulation_with_warranty

logger = logging.getLogger(__name__)


def warranty_terms_for(tenant_raw: dict, battery_name: str) -> WarrantyTerms | None:
    """Warranty terms for the requested product, or None when the feature is
    off for this tenant or the product has no warranty block."""
    if not tenant_raw.get("warranty_check", False):
        return None
    for product in tenant_raw.get("products") or []:
        if product.get("name") == battery_name and product.get("warranty"):
            try:
                return WarrantyTerms(**product["warranty"])
            except ValidationError:
                # Misconfigured terms must not break the customer-facing calculator.
                logger.warning("Ignoring invalid warranty terms for %r", battery_name)
                return None
    return None


def simulate_with_warranty(request: SimulationRequest, terms: WarrantyTerms) -> JSONResponse:
    result, check = run_simulation_with_warranty(request, terms)
    body = jsonable_encoder(result)
    body["warranty"] = jsonable_encoder(check)
    return JSONResponse(content=body)
