"""Dispatch strategy interface (ported HEMS dispatcher pattern).

A strategy is stateless w.r.t. the battery: given one day's buy prices it
returns per-slot permissions and SoC thresholds; the simulation loop applies
physics (SoC window, power caps, efficiency) and the actual state of charge.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class DayPlan:
    """Per-slot permissions for one local day (92/96/100 slots with DST).

    The optional thresholds are usable stored energy (storage side, kWh) and
    are compared against the battery's actual SoC at run time:
    - `discharge_reserve_kwh[t]`: discharge only the stored energy above it;
    - `grid_charge_target_kwh[t]`: grid-charge only up to it.
    """

    pv_charge_ok: np.ndarray  # bool: may store PV surplus this slot
    grid_charge_ok: np.ndarray  # bool: may charge from the grid this slot
    discharge_ok: np.ndarray  # bool: may discharge to cover residual load
    grid_charge_budget_kwh: float  # bus-side cap on the day's total grid charging
    discharge_reserve_kwh: np.ndarray | None = None
    grid_charge_target_kwh: np.ndarray | None = None


class DispatchStrategy(ABC):
    name: str
    label_da: str

    @abstractmethod
    def plan_day(
        self,
        buy_price_day: np.ndarray,
        pv_day: np.ndarray,
        load_day: np.ndarray,
        lookahead: tuple[np.ndarray, np.ndarray, np.ndarray] | None = None,
    ) -> DayPlan:
        """Compute slot permissions for one day.

        Day-ahead prices are known in reality; PV/load forecasts are assumed
        known too — the realism factor discounts this optimism (SPEC §7.2).
        `lookahead` optionally carries the next day's (buy, pv, load) so a
        strategy can prepare for tomorrow morning (tomorrow's day-ahead
        prices are published around 13:00 today).
        """

    def plan_days(
        self,
        days: list[
            tuple[
                np.ndarray,
                np.ndarray,
                np.ndarray,
                tuple[np.ndarray, np.ndarray, np.ndarray] | None,
            ]
        ],
    ) -> list[DayPlan]:
        """Plan many days, each given as (buy, pv, load, lookahead).

        Strategies may override this to vectorize across days; plans must
        not depend on the order or grouping of days.
        """
        return [self.plan_day(*day) for day in days]
