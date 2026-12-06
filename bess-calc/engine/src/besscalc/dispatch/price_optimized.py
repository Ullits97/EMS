"""Strategy B — price-optimized, rule-based (SPEC §7.2).

Day-ahead prices assumed known (they are, in reality); PV/load forecasts
assumed known too (discounted by the realism factor). Rules, per day, looking
`lookahead_hours` into the next day (its prices are published ~13:00 today)
so that cheap late-evening slots can prepare the next morning:

1. No charging (grid or PV) in the day's top-priced quartile.
2. Most expensive first: a slot may only discharge the stored energy that
   is not reserved for strictly more expensive residual load later on,
   net of the refills (PV surplus, profitable grid charging) expected before
   that load. Scarce energy is never spent on mid-priced slots while the
   evening peak would go short, but a morning peak is served when a midday
   refill can cover the evening.
3. Profitability gate: grid charging in a slot is allowed only if some later
   residual load pays more than its buy price / roundtrip efficiency.
4. Charge target: grid charging stops at the stored energy needed for the
   profitable later load, net of expected PV surplus and of cheaper grid
   slots ahead. PV surplus is counted first, so grid energy never crowds
   out (free) solar; charge carried over midnight is counted at run time.
5. Battery-to-grid export disallowed in MVP (only PV surplus exports).

The thresholds are computed from forecasts; the simulation loop compares
them with the actual state of charge, so the plan is robust to carry-over
and capacity degradation.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from functools import lru_cache

import numpy as np

from .base import DayPlan, DispatchStrategy

_UNBOUNDED_KWH = 1.0e9  # stands in for "no power/capacity limit" (keeps arithmetic finite)
_CHUNK_DAYS = 32  # days evaluated per vectorized batch (bounds memory use)


@lru_cache(maxsize=8)
def _later_mask(n: int, m: int) -> np.ndarray:
    """(m, 1, 2n) bool: slot u lies strictly after row t (rows t repeat twice)."""
    later = np.triu(np.ones((n, m), dtype=bool), k=1)
    return np.ascontiguousarray(np.vstack([later, later]).T)[:, None, :]


@dataclass
class _Day:
    """One day's horizon (today + lookahead) as planner inputs."""

    n: int  # slots of today
    price: np.ndarray  # buy price over the horizon
    need: np.ndarray  # bus energy a discharge could deliver per slot
    pv_refill: np.ndarray  # PV surplus storable per slot, as deliverable energy
    grid_refill: np.ndarray  # grid charging per gated slot, as deliverable energy
    gridable: np.ndarray  # profitability gate passed (and outside top quartile)
    charge_ok: np.ndarray  # today's slots outside the top-priced quartile


class PriceOptimizedStrategy(DispatchStrategy):
    name = "price_optimized"
    label_da = "Prisoptimeret styring"

    def __init__(
        self,
        no_charge_quantile: float = 0.75,
        roundtrip_efficiency: float = 0.92,
        power_kw: float | None = None,
        usable_kwh: float | None = None,
        step_hours: float = 0.25,
        lookahead_hours: float = 12.0,
    ):
        if not 0.0 <= no_charge_quantile <= 1.0:
            raise ValueError("no_charge_quantile must be in [0, 1]")
        if not 0.0 < roundtrip_efficiency <= 1.0:
            raise ValueError("roundtrip_efficiency must be in (0, 1]")
        self.no_charge_quantile = no_charge_quantile
        self.roundtrip_efficiency = roundtrip_efficiency
        self.efficiency = math.sqrt(roundtrip_efficiency)
        self.power_step_kwh = _UNBOUNDED_KWH if power_kw is None else power_kw * step_hours
        self.usable_kwh = _UNBOUNDED_KWH if usable_kwh is None else usable_kwh
        self.lookahead_slots = round(lookahead_hours / step_hours)

    def _charge_allowed(self, buy: np.ndarray) -> np.ndarray:
        n = len(buy)
        top_thr = np.sort(buy)[min(int(n * self.no_charge_quantile), n - 1)]
        return buy < top_thr

    def plan_day(
        self,
        buy_price_day: np.ndarray,
        pv_day: np.ndarray,
        load_day: np.ndarray,
        lookahead: tuple[np.ndarray, np.ndarray, np.ndarray] | None = None,
    ) -> DayPlan:
        return self.plan_days([(buy_price_day, pv_day, load_day, lookahead)])[0]

    def plan_days(self, days) -> list[DayPlan]:
        prepared = [self._prepare(*d) for d in days]
        plans: list[DayPlan] = []
        for i in range(0, len(prepared), _CHUNK_DAYS):
            plans.extend(self._plan_chunk(prepared[i : i + _CHUNK_DAYS]))
        return plans

    def _prepare(self, buy, pv, load, lookahead) -> _Day:
        n = len(buy)
        charge_ok = self._charge_allowed(buy)
        k = self.lookahead_slots
        if lookahead is not None and k > 0 and len(lookahead[0]):
            next_buy, next_pv, next_load = (a[:k] for a in lookahead)
            p = np.concatenate([buy, next_buy])
            net = np.concatenate([load - pv, next_load - next_pv])
            charge_ok_h = np.concatenate([charge_ok, self._charge_allowed(lookahead[0])[:k]])
        else:
            p = np.asarray(buy, dtype=float)
            net = load - pv
            charge_ok_h = charge_ok

        rte = self.roundtrip_efficiency
        step = self.power_step_kwh
        slot_cap = min(step, self.usable_kwh / self.efficiency)  # bus energy one slot can store
        need = np.minimum(np.maximum(net, 0.0), step)
        pv_in = np.minimum(np.maximum(-net, 0.0), slot_cap) * charge_ok_h

        # Profitability gate: most expensive strictly-later residual load.
        sink_price = np.where(need > 0.0, p, -np.inf)
        later_max = np.maximum.accumulate(sink_price[::-1])[::-1]
        later_max = np.append(later_max[1:], -np.inf)
        gridable = charge_ok_h & (later_max * rte > p)
        grid_refill = np.where(gridable, np.maximum(slot_cap - pv_in, 0.0), 0.0) * rte
        return _Day(n, p, need, pv_in * rte, grid_refill, gridable, charge_ok)

    def _plan_chunk(self, days: list[_Day]) -> list[DayPlan]:
        """Stored energy required ahead of each slot t, for all days at once.

        Sinks are later residual loads priced above a threshold; refills
        arriving before them (PV, grid slots below a threshold) reduce the
        requirement. Rows 0..N-1 give the discharge reserve (sinks dearer than
        t; grid refills profitable against discharging at t), rows N..2N-1 the
        grid-charge target (sinks profitable against charging at t; only
        cheaper grid slots count as refills).
        """
        rte = self.roundtrip_efficiency
        eff = self.efficiency
        cap = self.usable_kwh * eff  # deliverable energy of a full battery
        n_max = max(d.n for d in days)
        m_max = max(len(d.price) for d in days)
        c = len(days)
        # Slot-major (horizon slot, day, row) float32 layout: the backward
        # walk reads contiguous columns and memory traffic is halved.
        price = np.zeros((m_max, c), dtype=np.float32)
        need = np.zeros((m_max, c), dtype=np.float32)
        pv_refill = np.zeros((m_max, c), dtype=np.float32)
        grid_refill = np.zeros((m_max, c), dtype=np.float32)
        for i, d in enumerate(days):
            m = len(d.price)
            price[:m, i] = d.price
            need[:m, i] = d.need
            pv_refill[:m, i] = d.pv_refill
            grid_refill[:m, i] = d.grid_refill

        today = price[:n_max].T
        sink_thr = np.concatenate([today, today / np.float32(rte)], axis=1)[None]
        refill_thr = np.concatenate([today * np.float32(rte), today], axis=1)[None]
        later = _later_mask(n_max, m_max)
        p_u = price[:, :, None]
        flow = need[:, :, None] * ((p_u > sink_thr) & later)
        flow -= grid_refill[:, :, None] * ((p_u < refill_thr) & later)
        flow -= pv_refill[:, :, None] * later

        # Walk backwards from the horizon end; refills cannot push the
        # battery above full, so the requirement is clipped to capacity.
        cap32 = np.float32(cap)
        req = np.zeros(c * 2 * n_max, dtype=np.float32)
        for col in flow.reshape(m_max, -1)[::-1]:
            np.add(req, col, out=req)
            np.minimum(req, cap32, out=req)
            np.maximum(req, 0.0, out=req)
        req = req.reshape(c, 2 * n_max).astype(float) / eff

        plans = []
        for i, d in enumerate(days):
            n = d.n
            plans.append(
                DayPlan(
                    pv_charge_ok=d.charge_ok,
                    grid_charge_ok=d.gridable[:n],
                    discharge_ok=np.ones(n, dtype=bool),
                    grid_charge_budget_kwh=math.inf,
                    discharge_reserve_kwh=np.where(d.need[:n] > 0.0, req[i, :n], 0.0),
                    grid_charge_target_kwh=np.where(
                        d.gridable[:n], req[i, n_max : n_max + n], 0.0
                    ),
                )
            )
        return plans
