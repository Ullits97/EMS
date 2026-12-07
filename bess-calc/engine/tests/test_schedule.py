"""Next-day schedule export (opt-in): planner reuse, physics, DST, HA shape."""

from __future__ import annotations

import datetime as dt

import numpy as np
import pytest
from pydantic import ValidationError

from besscalc.dispatch import PriceOptimizedStrategy
from besscalc.schedule import (
    SAMPLE_SPOT_DKK_KWH,
    ScheduleRequest,
    build_schedule,
    default_plan_date,
    to_home_assistant,
)

BATTERY = {
    "capacity_kwh": 10,
    "power_kw": 5,
    "roundtrip_efficiency": 0.92,
    "depth_of_discharge": 0.9,
}


def _req(**kw) -> ScheduleRequest:
    base = {"date": "2026-12-08", "battery": BATTERY, "soc_pct": 10, "load_kwh": 0.5}
    base.update(kw)
    return ScheduleRequest(**base)


def test_sample_prices_used_when_omitted():
    r = build_schedule(_req())
    assert r.price_source == "sample"
    assert r.resolution_minutes == 60
    assert len(r.slots) == 24
    assert [s.spot_price_dkk_kwh for s in r.slots] == SAMPLE_SPOT_DKK_KWH
    assert r.strategy == "price_optimized"


def test_uses_strategy_b_permissions(monkeypatch):
    """The plan must come from PriceOptimizedStrategy.plan_day, not a copy."""
    calls = []
    orig = PriceOptimizedStrategy.plan_day

    def spy(self, buy, pv, load):
        calls.append(len(buy))
        return orig(self, buy, pv, load)

    monkeypatch.setattr(PriceOptimizedStrategy, "plan_day", spy)
    r = build_schedule(_req())
    assert calls == [24]
    # Grid charging only in the cheapest quartile of buy prices.
    buy = np.array([s.buy_price_dkk_kwh for s in r.slots])
    thr = np.sort(buy)[5]
    for s in r.slots:
        if s.mode == "charge":
            assert s.buy_price_dkk_kwh <= thr + 1e-9


def test_charges_cheap_discharges_expensive():
    r = build_schedule(_req())
    charge = [s for s in r.slots if s.mode == "charge"]
    discharge = [s for s in r.slots if s.mode == "discharge"]
    assert charge and discharge
    assert max(s.buy_price_dkk_kwh for s in charge) < min(s.buy_price_dkk_kwh for s in discharge)
    assert r.summary.estimated_savings_dkk > 0
    # The 18:00 evening peak is covered by the battery.
    peak = next(s for s in r.slots if "T18:00" in s.start)
    assert peak.mode == "discharge"
    assert peak.grid_import_kwh == pytest.approx(0.0, abs=1e-6)


def test_soc_and_power_limits_respected():
    r = build_schedule(_req(soc_pct=50, load_kwh=4.0))
    for s in r.slots:
        assert 10.0 - 1e-6 <= s.soc_end_pct <= 100.0 + 1e-6  # DoD 0.9 -> floor 10 %
        assert abs(s.power_kw) <= 5.0 + 1e-9
    assert r.summary.soc_start_pct == 50.0


def test_full_battery_needs_no_grid_charge():
    r = build_schedule(_req(soc_pct=100, load_kwh=0.2))
    assert r.summary.grid_charge_kwh == 0.0
    assert all(s.mode != "charge" for s in r.slots)


def test_soc_below_floor_is_clamped():
    r = build_schedule(_req(soc_pct=0))
    assert r.summary.soc_start_pct == pytest.approx(10.0)


def test_pv_surplus_charges_battery():
    pv = [0.0] * 9 + [3.0] * 6 + [0.0] * 9
    r = build_schedule(_req(pv_kwh=pv, soc_pct=10))
    assert r.summary.pv_charge_kwh > 0
    assert any(s.mode == "solar_charge" for s in r.slots)


def test_quarter_hour_prices_and_hourly_load():
    prices = list(np.repeat(SAMPLE_SPOT_DKK_KWH, 4))
    r = build_schedule(_req(spot_prices_dkk_kwh=prices, load_kwh=[0.5] * 24))
    assert r.resolution_minutes == 15
    assert len(r.slots) == 96
    assert r.price_source == "request"


@pytest.mark.parametrize("day,hours", [("2026-03-29", 23), ("2026-10-25", 25)])
def test_dst_days(day, hours):
    r = build_schedule(_req(date=day))
    assert len(r.slots) == hours
    with pytest.raises(ValueError, match=f"{hours}"):
        build_schedule(_req(date=day, spot_prices_dkk_kwh=[1.0] * 24 if hours != 24 else [1.0]))


def test_wrong_lengths_rejected():
    with pytest.raises(ValueError):
        build_schedule(_req(spot_prices_dkk_kwh=[1.0] * 10))
    with pytest.raises(ValueError):
        build_schedule(_req(load_kwh=[0.5] * 10))
    with pytest.raises(ValidationError):
        _req(load_kwh=-1.0)
    with pytest.raises(ValidationError):
        _req(soc_pct=120)


def test_default_date_is_tomorrow_local():
    now = dt.datetime(2026, 12, 7, 23, 30, tzinfo=dt.UTC)  # 00:30 Dec 8 in DK
    assert default_plan_date(now) == dt.date(2026, 12, 9)


def test_home_assistant_projection():
    r = build_schedule(_req())
    tz = dt.timezone(dt.timedelta(hours=1))
    before = to_home_assistant(r, now=dt.datetime(2026, 12, 7, 20, 0, tzinfo=tz))
    assert before["state"] == "pending"
    assert before["attributes"]["next_mode"] == r.slots[0].mode
    during = to_home_assistant(r, now=dt.datetime(2026, 12, 8, 18, 15, tzinfo=tz))
    assert during["state"] == "discharge"
    assert during["attributes"]["current_power_kw"] < 0
    assert len(during["attributes"]["plan"]) == 24
    after = to_home_assistant(r, now=dt.datetime(2026, 12, 9, 1, 0, tzinfo=tz))
    assert after["state"] == "expired"
