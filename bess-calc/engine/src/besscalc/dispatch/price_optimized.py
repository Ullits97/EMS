"""Strategy B′ — price-optimized, rule-based (SPEC §7.2).

Ported from claude/improve-dispatch (the "improved B"): it replaces the
original quantile rules (charge in the cheapest quarter, discharge in the
dearest three quarters, one daily grid-charge budget) as the
`price_optimized` strategy.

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
   residual load pays more than its buy price / roundtrip efficiency plus
   the marginal wear cost of the extra delivered kWh (wear.py):
   (later price - wear) * rte > price. The same wear enters the charge
   target (sinks must beat price / rte + wear) and the reserve (a grid
   refill only replaces a discharge now if (price - wear) * rte exceeds
   it). Storing PV surplus and discharging stored energy are not gated by
   wear: Danish buy prices incl. tariffs, tax and VAT are far above the
   feed-in price and the wear cost (docs/slid.md).
4. Charge target: grid charging stops at the stored energy needed for the
   profitable later load, net of expected PV surplus and of cheaper grid
   slots ahead. PV surplus is counted first, so grid energy never crowds
   out (free) solar; charge carried over midnight is counted at run time.
5. Battery-to-grid export disallowed in MVP (only PV surplus exports).

The thresholds are computed from forecasts; the simulation loop compares
them with the actual state of charge, so the plan is robust to carry-over
and capacity degradation. Because of the profitability gate the plan
depends on the absolute price level, so the lifetime loop re-plans for every
distinct price level (elafgift/Energinet shift).

All arithmetic is float64 and element-wise in a fixed order, so the browser
port (standalone/engine.js, planPriceOptimized) reproduces it bit for bit.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from .base import DayPlan, DispatchStrategy, Lookahead

_UNBOUNDED_KWH = 1.0e9  # stands in for "no power/capacity limit" (keeps arithmetic finite)
_CHUNK_DAYS = 400  # days evaluated per vectorized batch (a whole year at once)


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
        wear_dkk_kwh: float = 0.0,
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
        # Marginal wear cost per delivered kWh (wear.py); 0 reproduces the
        # wear-blind rules bit for bit (x - 0.0 == x, x + 0.0 == x).
        self.wear_dkk_kwh = float(wear_dkk_kwh)

    def _charge_allowed(self, buy: np.ndarray) -> np.ndarray:
        n = len(buy)
        top_thr = np.sort(buy)[min(int(n * self.no_charge_quantile), n - 1)]
        return buy < top_thr

    def plan_day(
        self,
        buy_price_day: np.ndarray,
        pv_day: np.ndarray,
        load_day: np.ndarray,
        lookahead: Lookahead | None = None,
    ) -> DayPlan:
        return self.plan_days([(buy_price_day, pv_day, load_day, lookahead)])[0]

    def plan_days(self, days) -> list[DayPlan]:
        prepared = [self._prepare(*d) for d in days]
        plans: list[DayPlan] = []
        for i in range(0, len(prepared), _CHUNK_DAYS):
            plans.extend(self._plan_chunk(prepared[i : i + _CHUNK_DAYS]))
        return plans

    def _prepare(self, buy, pv, load, lookahead) -> _Day:
        buy = np.asarray(buy, dtype=float)
        n = len(buy)
        charge_ok = self._charge_allowed(buy)
        k = self.lookahead_slots
        if lookahead is not None and k > 0 and len(lookahead[0]):
            next_buy, next_pv, next_load = (np.asarray(a, dtype=float)[:k] for a in lookahead)
            p = np.concatenate([buy, next_buy])
            net = np.concatenate([load - pv, next_load - next_pv])
            charge_ok_h = np.concatenate(
                [charge_ok, self._charge_allowed(np.asarray(lookahead[0], dtype=float))[:k]]
            )
        else:
            p = buy
            net = load - pv
            charge_ok_h = charge_ok

        rte = self.roundtrip_efficiency
        step = self.power_step_kwh
        slot_cap = min(step, self.usable_kwh / self.efficiency)  # bus energy one slot can store
        need = np.minimum(np.maximum(net, 0.0), step)
        pv_in = np.where(charge_ok_h, np.minimum(np.maximum(-net, 0.0), slot_cap), 0.0)

        # Profitability gate: most expensive strictly-later residual load.
        sink_price = np.where(need > 0.0, p, -np.inf)
        later_max = np.maximum.accumulate(sink_price[::-1])[::-1]
        later_max = np.append(later_max[1:], -np.inf)
        gridable = charge_ok_h & ((later_max - self.wear_dkk_kwh) * rte > p)
        grid_refill = np.where(gridable, np.maximum(slot_cap - pv_in, 0.0) * rte, 0.0)
        return _Day(n, p, need, pv_in * rte, grid_refill, gridable, charge_ok)

    def _plan_chunk(self, days: list[_Day]) -> list[DayPlan]:
        """Stored energy required ahead of each slot t, for all days at once.

        Sinks are later residual loads priced above a threshold; refills
        arriving before them (PV, grid slots below a threshold) reduce the
        requirement. Rows 0..N-1 give the discharge reserve (sinks dearer than
        t; grid refills profitable against discharging at t), rows N..2N-1 the
        grid-charge target (sinks profitable against charging at t; only
        cheaper grid slots count as refills).

        Walking backwards from the horizon end, slot u adds to every row t < u

            flow = need[u]·[p_u > sink_thr] − grid[u]·[p_u < refill_thr] − pv[u]

        and the requirement is clipped to [0, capacity] after each slot
        (refills cannot push the battery above full).
        """
        rte = self.roundtrip_efficiency
        eff = self.efficiency
        cap = self.usable_kwh * eff  # deliverable energy of a full battery
        n_max = max(d.n for d in days)
        m_max = max(len(d.price) for d in days)
        c = len(days)
        # Slot-major (horizon slot, day) inputs, zero-padded past each horizon.
        price = np.zeros((m_max, c))
        need = np.zeros((m_max, c))
        pv_refill = np.zeros((m_max, c))
        grid_refill = np.zeros((m_max, c))
        for i, d in enumerate(days):
            m = len(d.price)
            price[:m, i] = d.price
            need[:m, i] = d.need
            pv_refill[:m, i] = d.pv_refill
            grid_refill[:m, i] = d.grid_refill

        today = price[:n_max].T
        w = self.wear_dkk_kwh  # a grid round trip costs one extra delivered kWh of wear
        sink_thr = np.concatenate([today, today / rte + w], axis=1)  # (c, 2n)
        refill_thr = np.concatenate([(today - w) * rte, today], axis=1)
        row_t = np.tile(np.arange(n_max), 2)  # slot t of each row

        req = np.zeros((c, 2 * n_max))
        flow = np.empty((c, 2 * n_max))
        tmp = np.empty((c, 2 * n_max))
        for u in range(m_max - 1, 0, -1):
            later = row_t < u  # rows whose slot t lies strictly before u
            p_u = price[u][:, None]
            np.multiply(need[u][:, None], p_u > sink_thr, out=flow)
            np.multiply(grid_refill[u][:, None], p_u < refill_thr, out=tmp)
            np.subtract(flow, tmp, out=flow)
            np.subtract(flow, pv_refill[u][:, None], out=flow)
            np.multiply(flow, later, out=flow)
            np.add(req, flow, out=req)
            np.minimum(req, cap, out=req)
            np.maximum(req, 0.0, out=req)
        req = req / eff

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
