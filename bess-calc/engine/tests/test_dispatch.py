"""Dispatch strategy rules (SPEC §7.2): A and the improved price strategy B′."""

import numpy as np
import pytest

from besscalc.components.battery import Battery
from besscalc.dispatch import PriceOptimizedStrategy, SelfConsumptionStrategy
from besscalc.models import BatterySpec
from besscalc.prices import PriceSet
from besscalc.simulate import build_year_plan, run_year

STEP_H = 0.25


def day(prices):
    return np.asarray(prices, dtype=float)


def strat(**kw) -> PriceOptimizedStrategy:
    kw.setdefault("roundtrip_efficiency", 1.0)
    kw.setdefault("lookahead_hours", 0)
    return PriceOptimizedStrategy(**kw)


def two_peak_day(n=96, morning=2.0, evening=3.0, night=1.0, midday=None, other=1.5):
    """Night cheap, morning peak 07-09, optional midday dip 11-15, evening 17-21."""
    p = np.full(n, other)
    p[:24] = night
    p[28:36] = morning
    if midday is not None:
        p[44:60] = midday
    p[68:84] = evening
    return p


def test_strategy_a_never_grid_charges():
    plan = SelfConsumptionStrategy().plan_day(day(range(96)), np.zeros(96), np.ones(96))
    assert not plan.grid_charge_ok.any()
    assert plan.pv_charge_ok.all()
    assert plan.discharge_ok.all()
    assert plan.grid_charge_budget_kwh == 0.0
    assert plan.discharge_reserve_kwh is None


def test_strategy_b_never_charges_in_top_quartile():
    prices = day(range(96))  # strictly increasing
    plan = strat(no_charge_quantile=0.75).plan_day(prices, np.full(96, 2.0), np.ones(96))
    top_quartile = prices >= np.sort(prices)[72]
    assert not (plan.grid_charge_ok & top_quartile).any()
    assert not (plan.pv_charge_ok & top_quartile).any()


def test_profitability_gate_blocks_unprofitable_spread():
    # Spread of 5% cannot pay for 8% roundtrip losses.
    prices = np.where(np.arange(96) < 48, 1.00, 1.05)
    plan = strat(roundtrip_efficiency=0.92).plan_day(prices, np.zeros(96), np.ones(96))
    assert not plan.grid_charge_ok.any()
    # A 20% spread is worth it, but only before the expensive load.
    prices = np.where(np.arange(96) < 48, 1.00, 1.20)
    plan = strat(roundtrip_efficiency=0.92).plan_day(prices, np.zeros(96), np.ones(96))
    assert plan.grid_charge_ok[:48].all()
    assert not plan.grid_charge_ok[48:].any()


def test_no_grid_charging_after_last_profitable_load():
    prices = two_peak_day()
    load = np.ones(96)
    load[84:] = 0.0  # nothing to serve after the evening peak
    plan = strat().plan_day(prices, np.zeros(96), load)
    assert not plan.grid_charge_ok[84:].any()


def test_reserve_keeps_scarce_energy_for_the_evening_peak():
    # No profitable refill between morning and evening: a battery that cannot
    # cover both must keep its energy for the dearer evening.
    prices = two_peak_day(other=1.9)
    load = np.ones(96)
    s = strat(power_kw=4.0, usable_kwh=5.0, roundtrip_efficiency=0.81)
    plan = s.plan_day(prices, np.zeros(96), load)
    morning, evening = slice(28, 36), slice(68, 84)
    assert plan.discharge_reserve_kwh[morning] == pytest.approx(5.0)  # whole battery
    # Within the evening, only the remaining dearer-or-later slots are reserved.
    assert plan.discharge_reserve_kwh[evening][-1] == 0.0


def test_reserve_released_when_midday_refill_is_cheap():
    prices = two_peak_day(midday=1.0)
    load = np.ones(96)
    plan = strat(power_kw=4.0, usable_kwh=5.0).plan_day(prices, np.zeros(96), load)
    # Cheap midday grid charging can refill for the evening: morning may discharge.
    assert plan.discharge_reserve_kwh[28:36].max() == pytest.approx(0.0)
    assert plan.grid_charge_ok[44:60].all()


def test_pv_surplus_lowers_grid_charge_target():
    prices = two_peak_day()
    load = np.ones(96) * 0.5
    no_pv = strat(power_kw=4.0, usable_kwh=10.0).plan_day(prices, np.zeros(96), load)
    pv = np.zeros(96)
    pv[40:64] = 1.0  # 24 slots x 0.5 kWh surplus = 12 kWh around noon
    with_pv = strat(power_kw=4.0, usable_kwh=10.0).plan_day(prices, pv, load)
    # Without PV the night target covers the morning plus the evening (capped).
    assert no_pv.grid_charge_target_kwh[0] == pytest.approx(10.0)
    # With PV, the night only covers the load until the PV surplus starts
    # (slots 24-39 at 0.5 kWh); PV then refills for the evening.
    assert with_pv.grid_charge_target_kwh[0] == pytest.approx(8.0)


def test_lookahead_lets_late_evening_prepare_next_morning():
    today = np.full(96, 2.0)
    today[88:] = 1.0  # cheap late evening
    tomorrow = np.full(96, 1.5)
    tomorrow[28:36] = 3.0  # morning peak tomorrow
    load = np.zeros(96)
    load_tomorrow = np.ones(96)
    lookahead = (tomorrow, np.zeros(96), load_tomorrow)
    without = strat(lookahead_hours=0).plan_day(today, np.zeros(96), load, lookahead)
    with_la = strat(lookahead_hours=12).plan_day(today, np.zeros(96), load, lookahead)
    assert not without.grid_charge_ok.any()
    assert with_la.grid_charge_ok[88:].all()
    assert with_la.grid_charge_target_kwh[88] > 0.0


def test_strategy_b_handles_dst_day_lengths():
    for n in (92, 96, 100):
        plan = strat(power_kw=5.0, usable_kwh=9.0).plan_day(
            day(range(n)), np.zeros(n), np.ones(n), (day(range(96)), np.zeros(96), np.ones(96))
        )
        assert len(plan.grid_charge_ok) == n
        assert len(plan.discharge_reserve_kwh) == n
        assert len(plan.grid_charge_target_kwh) == n


def test_invalid_parameters_rejected():
    with pytest.raises(ValueError):
        PriceOptimizedStrategy(no_charge_quantile=1.5)
    with pytest.raises(ValueError):
        PriceOptimizedStrategy(roundtrip_efficiency=0.0)


def _run(strategy, buy, load, capacity=5.0, power=4.0, rte=1.0):
    n = len(buy)
    spec = BatterySpec(
        name="t",
        capacity_kwh=capacity,
        power_kw=power,
        roundtrip_efficiency=rte,
        depth_of_discharge=1.0,
        price_dkk_installed=1.0,
    )
    prices = PriceSet(buy=buy, sell=np.zeros(n), spot_component=buy, tariff_tax_component=np.zeros(n))
    pv = np.zeros(n)
    day_starts = np.arange(0, n, 96)
    plan = build_year_plan(buy, pv, load, day_starts, strategy)
    battery = Battery(spec, 1.0, STEP_H)
    return run_year(pv, load, prices, plan, battery, 1e-6)


def test_run_year_serves_evening_before_morning_when_energy_is_scarce():
    buy = two_peak_day(other=1.9)
    load = np.ones(96)
    b = strat(power_kw=4.0, usable_kwh=5.0, roundtrip_efficiency=0.81)
    run = _run(b, buy, load, rte=0.81)
    # A full battery bought at night (1.0) is delivered (x0.81) in the 3.0
    # evening peak, not in the 2.0 morning peak.
    charged = 5.0 / 0.9
    assert run.charge_kwh == pytest.approx(charged)
    assert run.savings_total_dkk == pytest.approx(charged * 0.81 * 3.0 - charged * 1.0)


def test_run_year_cycles_twice_with_a_cheap_midday():
    buy = two_peak_day(midday=1.0)
    load = np.ones(96)
    run = _run(strat(power_kw=4.0, usable_kwh=5.0), buy, load)
    # Morning (8 kWh, capped at 5) from the night, evening refilled at midday.
    assert run.charge_kwh == pytest.approx(10.0)
    assert run.savings_total_dkk == pytest.approx(5.0 * (2.0 - 1.0) + 5.0 * (3.0 - 1.0))


def test_run_year_carries_charge_over_midnight():
    today = np.full(96, 2.0)
    today[88:] = 1.0
    tomorrow = np.full(96, 1.6)
    tomorrow[28:36] = 3.0
    buy = np.concatenate([today, tomorrow])
    load = np.concatenate([np.zeros(96), np.ones(96)])
    run = _run(strat(power_kw=4.0, usable_kwh=5.0, lookahead_hours=12), buy, load)
    assert run.charge_kwh == pytest.approx(5.0)
    # Bought at 1.0 the evening before, used in tomorrow's 3.0 morning peak.
    assert run.savings_total_dkk == pytest.approx(5.0 * (3.0 - 1.0))


# --- B′ vs the original quantile rules (main's B) ------------------------------


class LegacyQuantileStrategy(PriceOptimizedStrategy):
    """The original strategy B (replaced by B′): grid charging in the cheapest
    quarter of the day up to one daily budget, discharge in every other slot
    above the cheapest quarter, no reserve. Kept here only as a benchmark."""

    def plan_day(self, buy_price_day, pv_day, load_day, lookahead=None):
        from besscalc.dispatch import DayPlan

        n = len(buy_price_day)
        ranked = np.sort(buy_price_day)
        charge_thr = ranked[max(int(n * 0.25) - 1, 0)]
        discharge_thr = ranked[min(int(n * 0.25), n - 1)]
        top_thr = ranked[min(int(n * 0.75), n - 1)]
        grid_charge_ok = buy_price_day <= charge_thr
        discharge_ok = (buy_price_day >= discharge_thr) & ~grid_charge_ok
        pv_charge_ok = buy_price_day < top_thr
        net = load_day - pv_day
        eff = self.roundtrip_efficiency**0.5
        need = float(np.maximum(net, 0.0)[discharge_ok].sum()) / eff
        pv_store = float(np.maximum(-net, 0.0)[pv_charge_ok].sum()) * eff
        return DayPlan(
            pv_charge_ok=pv_charge_ok,
            grid_charge_ok=grid_charge_ok,
            discharge_ok=discharge_ok,
            grid_charge_budget_kwh=max(0.0, (need - pv_store) / eff),
        )

    def plan_days(self, days):
        return [self.plan_day(*d) for d in days]


def test_b_prime_beats_original_b_on_a_price_spread_day():
    """Cheap night, mid-priced day, expensive evening peak: the original rules
    spend the night charge on the first mid-priced morning slots, B′ keeps it
    for the evening peak (and the lookahead prepares the next morning)."""
    day_prices = np.full(96, 1.8)
    day_prices[:24] = 1.0  # night 00-06
    day_prices[68:84] = 4.0  # evening peak 17-21
    buy = np.concatenate([day_prices, day_prices])
    load = np.full(192, 0.3)  # 1.2 kW flat
    kw = dict(power_kw=2.5, usable_kwh=4.5, roundtrip_efficiency=0.92)
    legacy = _run(LegacyQuantileStrategy(**kw), buy, load, capacity=4.5, power=2.5, rte=0.92)
    improved = _run(strat(**kw, lookahead_hours=12), buy, load, capacity=4.5, power=2.5, rte=0.92)
    assert improved.savings_total_dkk > legacy.savings_total_dkk * 1.5
    # Both cycle about the same energy; B′ sells it at the peak price.
    assert improved.discharge_kwh == pytest.approx(legacy.discharge_kwh, rel=0.05)
