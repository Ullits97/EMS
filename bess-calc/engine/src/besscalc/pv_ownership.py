"""Existing vs. considered PV (opt-in `PVSpec.ownership`).

A customer who already owns solar panels has a sunk PV cost: the battery
business case must use the battery price only, with PV production present in
both the with- and without-battery baseline (which the simulation already
does), and no PV-alone or PV+battery package investment case is meaningful.

`ownership=None` (field omitted, e.g. older clients) behaves exactly like
"considering", so existing API requests and outputs are unchanged.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .models import SimulationRequest

EXISTING_PV_ASSUMPTION_DA = (
    "Solcellerne findes allerede: deres produktion indgår både med og uden batteri, "
    "og solcelleprisen indgår ikke i investeringen — kun batteriets pris tæller."
)


def pv_is_existing(request: SimulationRequest) -> bool:
    return request.pv is not None and request.pv.ownership == "existing"
