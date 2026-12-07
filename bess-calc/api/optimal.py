"""Opt-in strategy C ("Optimeret styring (avanceret)") for the API.

Enabled per tenant with ``optimal_dispatch: true`` in ``tenants/<id>.yaml``.
Requests opt in with ``"strategies": [..., "optimal"]``. Without both, the
catalog and the simulate response are unchanged (the extra result field
``optimal_dispatch`` and the catalog flag are omitted while unset).
"""

from __future__ import annotations

from besscalc.models import SimulationRequest, SimulationResult
from besscalc.optimal_economics import add_optimal

OPTIMAL = "optimal"
OPTIMAL_NOT_ENABLED = "Optimeret styring (avanceret) er ikke aktiveret for denne forhandler."


def wants_optimal(strategies: list[str] | None) -> bool:
    return bool(strategies) and OPTIMAL in strategies


def run_optimal(
    request: SimulationRequest, base: SimulationResult, language: str
) -> SimulationResult:
    """`base` (the standard, possibly cached result) plus strategy C."""
    return add_optimal(request, base, language)
