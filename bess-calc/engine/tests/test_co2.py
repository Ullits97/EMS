"""CO2 effect of the battery (co2.py, docs/co2.md)."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from golden_cases import GOLDEN_CASES

from besscalc import co2, data
from besscalc.economics import run_simulation
from besscalc.models import ScenarioConfig
from besscalc.simulate import (
    LifetimeInputs,
    build_dispatch_context,
    clear_caches,
    dispatch_year,
    request_strategies,
)


def test_intensity_dataset_is_plausible():
    spot_idx = data.load_spot("DK1").index
    for area in ("DK1", "DK2"):
        arr = co2.co2_intensity(area, spot_idx)
        assert arr is not None and len(arr) == len(spot_idx)
        assert np.isfinite(arr).all()
        assert (arr > 0).all() and (arr < 1000).all()  # g/kWh, Danish grid mix
        assert 10 < arr.mean() < 300
        # Hourly data held over 4 x 15 min: every hour has a single value.
        s = pd.Series(arr, index=spot_idx.tz_convert("UTC"))
        assert (s.groupby(s.index.floor("h")).nunique() == 1).all()
    assert co2.co2_data_year("DK1") == spot_idx[0].year


def test_year1_co2_matches_direct_computation():
    """Rebuild year 1 of A and B′ by hand: import x intensity, per step."""
    request = GOLDEN_CASES["b_pv_battery_dk1_n1"]()
    result = run_simulation(request)
    life = LifetimeInputs(request)
    intensity = life.co2
    net = life.load - life.pv
    base = float(np.maximum(net, 0.0) @ intensity) / 1000.0
    assert result.co2.without_battery_kg == pytest.approx(base, rel=1e-9)
    assert result.co2.without_pv_kg == pytest.approx(float(life.load @ intensity) / 1000, rel=1e-9)

    # B′ dispatches at the wear cost the economics use (wear.py): same dispatch.
    for strategy in request_strategies(request, None, None, result.wear_cost.wear_cost_dkk_kwh):
        _, ctx = life.plan_and_context(strategy, 0.0, None)
        battery = life.battery(1.0)
        trace = dispatch_year(ctx, battery)
        imp = ctx.res.copy()
        np.add.at(imp, trace.t, trace.c_g - trace.d)
        expected = float(imp @ intensity) / 1000.0
        eff = result.co2.strategies[strategy.name]
        assert eff.with_battery_kg == pytest.approx(expected, rel=1e-9)
        assert eff.change_kg == pytest.approx(expected - base, rel=1e-9, abs=1e-9)


def test_no_pv_effect_is_pure_time_shift_plus_losses():
    """Without PV nothing is exported: both accountings agree, and the extra
    import equals the battery's round-trip losses."""
    result = run_simulation(GOLDEN_CASES["a_no_pv_dk2_radius"]())
    c = result.co2
    assert c.without_battery_kg == pytest.approx(c.without_pv_kg)
    for eff in c.strategies.values():
        assert eff.change_kg_export_credited == pytest.approx(eff.change_kg, abs=1e-9)
        assert eff.import_change_kwh == pytest.approx(eff.losses_kwh, abs=1e-6)
    # Strategy A without PV never acts.
    assert c.strategies["self_consumption"].change_kg == 0.0


def test_every_computed_strategy_has_a_co2_effect():
    result = run_simulation(GOLDEN_CASES["b_pv_battery_dk1_n1"]())
    assert set(result.co2.strategies) == set(result.strategies)
    assert result.co2.data_year == result.reference_year
    assert result.co2.method == "average_hourly_declaration"
    # Keeping own PV instead of exporting it lowers the household's import CO2
    # far more than the export-credited (system) view.
    a = result.co2.strategies["self_consumption"]
    assert a.change_kg < 0
    assert a.change_kg < a.change_kg_export_credited


def test_tiny_battery_has_no_co2_effect():
    result = run_simulation(GOLDEN_CASES["c_pv_only_sanity"]())
    for eff in result.co2.strategies.values():
        assert abs(eff.change_kg) < 0.1


def test_optimal_off_has_no_optimal_co2():
    request = GOLDEN_CASES["b_pv_battery_dk1_n1"]().model_copy(
        update={"scenario": ScenarioConfig(optimal_dispatch=False)}
    )
    assert set(run_simulation(request).co2.strategies) == {"self_consumption", "price_optimized"}


def test_missing_dataset_omits_the_block(tmp_path, monkeypatch):
    """Without co2_intensity.parquet the result is exactly as before (no key)."""
    for f in data.data_dir().iterdir():
        if f.name != co2.CO2_FILE:
            (tmp_path / f.name).symlink_to(f)
    monkeypatch.setenv("BESSCALC_DATA_DIR", str(tmp_path))
    clear_caches()
    try:
        result = run_simulation(GOLDEN_CASES["a_no_pv_dk2_radius"]())
        assert result.co2 is None
        assert "co2" not in result.model_dump(mode="json")
    finally:
        monkeypatch.delenv("BESSCALC_DATA_DIR")
        clear_caches()


def test_misaligned_dataset_is_rejected(tmp_path, monkeypatch):
    for f in data.data_dir().iterdir():
        if f.name != co2.CO2_FILE:
            (tmp_path / f.name).symlink_to(f)
    df = pd.read_parquet(data.data_dir() / co2.CO2_FILE).iloc[1:]
    df.to_parquet(tmp_path / co2.CO2_FILE, index=False)
    monkeypatch.setenv("BESSCALC_DATA_DIR", str(tmp_path))
    clear_caches()
    try:
        with pytest.raises(data.DataError):
            run_simulation(GOLDEN_CASES["a_no_pv_dk2_radius"]())
    finally:
        monkeypatch.delenv("BESSCALC_DATA_DIR")
        clear_caches()


def test_co2_does_not_change_economics():
    """The CO2 booking is additive: dispatch with and without intensity data books
    identical money and energy."""
    request = GOLDEN_CASES["b_pv_battery_dk1_n1"]()
    life = LifetimeInputs(request)
    strategy = request_strategies(request)[1]
    plan, _ = life.plan_and_context(strategy, 0.0, None)
    ctx = build_dispatch_context(life.pv, life.load, plan)
    from besscalc.simulate import account_year

    _, _, prices, _, base_cost = life.year(0)
    runs = []
    for intensity in (None, life.co2):
        battery = life.battery(1.0)
        trace = dispatch_year(ctx, battery)
        runs.append(account_year(life.pv, life.load, prices, ctx, trace, battery,
                                 life.tolerance, base_cost, co2_g_per_kwh=intensity))
    a, b = runs
    assert a.co2_import_kg is None and b.co2_import_kg is not None
    assert (a.cost_dkk, a.import_kwh, a.losses_kwh) == (b.cost_dkk, b.import_kwh, b.losses_kwh)
