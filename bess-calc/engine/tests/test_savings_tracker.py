"""Savings tracker (opt-in): CSV parsing, actual-vs-predicted comparison, causes."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from besscalc.components.consumption import consumption_series
from besscalc.components.pv import pv_generation
from besscalc.data import TIMEZONE, load_spot
from besscalc.models import SimulationRequest
from besscalc.savings_tracker import (
    SavingsTrackerError,
    SavingsTrackerRequest,
    _quarter_slots,
    _reference_positions,
    parse_meter_csv,
    run_savings_tracker,
    track_savings,
)


def make_meter_csv(
    request: SimulationRequest,
    start: str,
    end: str,
    *,
    consumption_scale: float = 1.0,
    power_scale: float = 1.0,
    with_soc: bool = True,
    with_spot: bool = False,
) -> str:
    """Synthetic metered data: the calculator's own load/PV profile for the
    period, run through a simple hourly self-consumption battery."""
    hours = pd.date_range(start, end, freq="h", tz=TIMEZONE, inclusive="left")
    ref = load_spot(request.site.price_area)
    pos = _reference_positions(ref.index, _quarter_slots(hours))
    load = consumption_series(request.consumption, len(ref))[pos].reshape(-1, 4).sum(1)
    load = load * consumption_scale
    pv = pv_generation(request.pv, len(ref))[pos].reshape(-1, 4).sum(1)
    spot = ref.to_numpy()[pos].reshape(-1, 4).mean(1)
    b = request.battery
    eff = math.sqrt(b.roundtrip_efficiency)
    soc_min = (1 - b.depth_of_discharge) * b.capacity_kwh
    soc = soc_min
    power = b.power_kw * power_scale
    head = ["timestamp", "import_kwh", "export_kwh"]
    head += ["soc_pct"] if with_soc else []
    head += ["spot_dkk_kwh"] if with_spot else []
    lines = [",".join(head)]
    for i, h in enumerate(hours):
        net = load[i] - pv[i]
        if net < 0:
            c = min(-net, power, (b.capacity_kwh - soc) / eff)
            soc += c * eff
            net += c
        else:
            d = min(net, power, (soc - soc_min) * eff)
            soc -= d / eff
            net -= d
        row = [h.isoformat(), f"{max(net, 0.0):.5f}", f"{max(-net, 0.0):.5f}"]
        row += [f"{soc / b.capacity_kwh * 100:.4f}"] if with_soc else []
        row += [f"{spot[i]:.5f}"] if with_spot else []
        lines.append(",".join(row))
    return "\n".join(lines) + "\n"


# --- parsing --------------------------------------------------------------------


def test_parse_semicolon_decimal_comma_danish_headers():
    text = (
        "Tidspunkt;Købt (kWh);Solgt (kWh);SoC (%);Spotpris\n"
        + "\n".join(
            f"2026-05-01 {h:02d}:00;0,{h + 10};0,0;{50 + h};0,{h + 10}" for h in range(24)
        )
    )
    df = parse_meter_csv(text)
    assert len(df) == 24
    assert str(df.index.tz) == TIMEZONE
    assert df["import_kwh"].iloc[0] == pytest.approx(0.10)
    assert df["soc_frac"].iloc[0] == pytest.approx(0.50)
    assert df["spot_dkk_kwh"].iloc[23] == pytest.approx(0.33)


def test_parse_aggregates_quarter_hours_and_fraction_soc():
    idx = pd.date_range("2026-05-01", periods=4 * 30, freq="15min", tz=TIMEZONE)
    rows = [f"{t.isoformat()},0.25,0.1,{0.2 + i / 1000:.4f}" for i, t in enumerate(idx)]
    df = parse_meter_csv("timestamp,import_kwh,export_kwh,soc\n" + "\n".join(rows))
    assert len(df) == 30
    assert df["import_kwh"].iloc[0] == pytest.approx(1.0)
    assert df["export_kwh"].iloc[0] == pytest.approx(0.4)
    assert df["soc_frac"].iloc[0] == pytest.approx(0.203)  # last reading of the hour


def test_parse_local_timestamps_across_dst():
    hours = pd.date_range("2026-03-28", "2026-03-31", freq="h", tz=TIMEZONE, inclusive="left")
    naive = [h.strftime("%Y-%m-%d %H:%M") for h in hours]
    df = parse_meter_csv("timestamp,import_kwh,export_kwh\n" + "\n".join(f"{t},1,0" for t in naive))
    assert len(df) == len(hours) == 71  # 29 March has 23 hours


@pytest.mark.parametrize(
    "text,fragment",
    [
        ("timestamp,import_kwh\n2026-01-01 00:00,1\n", "export_kwh"),
        ("timestamp,import_kwh,export_kwh\n", "ingen"),
        ("timestamp,import_kwh,export_kwh\n2026-01-01 00:00,1,0\n", "mindst"),
        ("timestamp,import_kwh,export_kwh\n2026-01-01 00:00,x,0\n", "ikke et tal"),
    ],
)
def test_parse_errors_are_danish(text, fragment):
    with pytest.raises(SavingsTrackerError, match=fragment):
        parse_meter_csv(text)


# --- comparison -----------------------------------------------------------------


def test_replaying_the_model_matches_prediction(request_pv):
    csv = make_meter_csv(request_pv, "2026-04-01", "2026-06-01")
    res = run_savings_tracker(
        SavingsTrackerRequest(request=request_pv, csv=csv, strategy="self_consumption")
    )
    assert [m.month for m in res.months] == ["2026-04", "2026-05"]
    assert res.baseline_method == "soc" and res.has_soc and not res.has_spot
    assert res.totals.predicted_savings_dkk > 0
    assert abs(res.totals.deviation_pct) < 10
    assert res.causes[0].code == "on_track"
    assert res.totals.actual_net_consumption_kwh == pytest.approx(
        res.totals.predicted_net_consumption_kwh, rel=0.05
    )
    assert sum(m.actual_savings_dkk for m in res.months) == pytest.approx(
        res.totals.actual_savings_dkk
    )


def test_idle_battery_gives_zero_actual_savings_and_low_cycling(request_pv):
    csv = make_meter_csv(request_pv, "2026-06-01", "2026-06-15", power_scale=0.0)
    res = track_savings(request_pv, parse_meter_csv(csv))
    assert res.totals.actual_savings_dkk == pytest.approx(0.0, abs=1e-6)
    assert res.totals.actual_discharge_kwh == pytest.approx(0.0)
    assert res.totals.deviation_pct == -100.0
    codes = [c.code for c in res.causes]
    assert codes[0] == "low_cycling"
    assert res.causes[0].severity == "high"
    assert res.causes[0].impact_dkk == pytest.approx(res.totals.deviation_dkk)


def test_uploaded_spot_prices_are_used(request_pv):
    csv = make_meter_csv(request_pv, "2026-05-01", "2026-05-08", with_spot=True)
    res = run_savings_tracker(SavingsTrackerRequest(request=request_pv, csv=csv))
    assert res.has_spot
    assert res.totals.predicted_reference_prices_dkk is not None
    # Same spot as the reference year here -> both predictions agree closely.
    assert res.totals.predicted_reference_prices_dkk == pytest.approx(
        res.totals.predicted_savings_dkk, rel=0.05
    )


def test_flat_spot_prices_flag_lower_price_spread(request_no_pv):
    csv = make_meter_csv(request_no_pv, "2026-01-05", "2026-01-19", with_spot=True)
    lines = csv.splitlines()
    flat = [lines[0]] + [",".join(ln.split(",")[:-1] + ["0.50000"]) for ln in lines[1:]]
    res = run_savings_tracker(SavingsTrackerRequest(request=request_no_pv, csv="\n".join(flat)))
    codes = {c.code: c for c in res.causes}
    assert "lower_price_spread" in codes
    assert codes["lower_price_spread"].impact_dkk < 0
    assert res.months[0].price_spread_dkk_kwh < res.months[0].reference_price_spread_dkk_kwh


def test_different_consumption_detected(request_pv):
    csv = make_meter_csv(request_pv, "2026-02-01", "2026-03-01", consumption_scale=1.6)
    res = track_savings(request_pv, parse_meter_csv(csv))
    cause = next(c for c in res.causes if c.code == "different_consumption")
    assert "højere" in cause.detail_da


def test_without_soc_uses_model_baseline(request_pv):
    csv = make_meter_csv(request_pv, "2026-04-01", "2026-04-15", with_soc=False)
    res = track_savings(request_pv, parse_meter_csv(csv))
    assert res.baseline_method == "model" and not res.has_soc
    assert res.totals.actual_discharge_kwh is None and res.totals.actual_cycles is None
    assert np.isfinite(res.totals.actual_savings_dkk)
    assert any("skøn" in n for n in res.notes)


def test_partial_month_noted(request_pv):
    csv = make_meter_csv(request_pv, "2026-04-20", "2026-05-03")
    res = track_savings(request_pv, parse_meter_csv(csv))
    assert res.months[0].coverage_pct < 50
    assert any("ufuldstændige" in n for n in res.notes)
