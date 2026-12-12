"""Year-1 operation time series (besscalc.timeseries): per-step energy
balance, consistency with the lifetime run, reuse of the stored traces and
the compact encoding."""

from __future__ import annotations

import random

import numpy as np
import pytest
from golden_cases import GOLDEN_CASES
from test_energy_balance import random_request

from besscalc import timeseries_store
from besscalc.dispatch.optimal import NAME as OPTIMAL_NAME
from besscalc.economics import run_simulation
from besscalc.models import ScenarioConfig
from besscalc.optimal_lifetime import load_optimal_config, simulate_optimal_lifetime
from besscalc.reuse import clear_lifetime_cache
from besscalc.simulate import LifetimeInputs, simulate_lifetime
from besscalc.timeseries import (
    ENERGY_UNIT_KWH,
    PRICE_UNIT_DKK,
    STRATEGY_SERIES,
    decode,
    expand_trace,
    year1_timeseries,
)
from besscalc.wear import simulate_with_wear
from besscalc.wear_report import optimal_wear


@pytest.fixture(autouse=True)
def fresh_store():
    timeseries_store.clear(reset=True)
    clear_lifetime_cache()
    yield
    timeseries_store.clear(reset=True)


def _decoded_int(series: list[int]) -> np.ndarray:
    return np.cumsum(np.asarray(series, dtype=np.int64))


def _golden_b():
    return GOLDEN_CASES["b_pv_battery_dk1_n1"]()


def _check_payload_balance(payload: dict) -> None:
    n = payload["n"]
    eta = payload["battery"]["roundtrip_efficiency"] ** 0.5
    pv = _decoded_int(payload["series"]["pv_kwh"])
    load = _decoded_int(payload["series"]["load_kwh"])
    assert len(pv) == len(load) == n
    assert (pv >= 0).all() and (load >= 0).all()
    for name, strat in payload["strategies"].items():
        s = {k: _decoded_int(strat["series"][k]) for k in STRATEGY_SERIES}
        for key, arr in s.items():
            assert len(arr) == n, (name, key)
            if key != "soc_kwh":
                assert (arr >= 0).all(), (name, key)
        # Exact in the returned integers (Wh): pv + import + discharge = load + export + charge.
        lhs = pv + s["import_kwh"] + s["discharge_kwh"]
        rhs = load + s["export_kwh"] + s["charge_pv_kwh"] + s["charge_grid_kwh"]
        assert np.array_equal(lhs, rhs), name
        # Never charge and discharge in the same step; no battery export.
        assert not ((s["discharge_kwh"] > 0) & ((s["charge_pv_kwh"] + s["charge_grid_kwh"]) > 0)).any()
        # Losses: the SoC moves by charge*eta - discharge/eta (within rounding).
        soc = s["soc_kwh"] * ENERGY_UNIT_KWH
        charge = (s["charge_pv_kwh"] + s["charge_grid_kwh"]) * ENERGY_UNIT_KWH
        dis = s["discharge_kwh"] * ENERGY_UNIT_KWH
        soc0 = payload["battery"]["soc_min_kwh"]
        dsoc = np.diff(soc, prepend=soc0)
        assert np.abs(dsoc - (charge * eta - dis / eta)).max() <= 0.0021, name
        assert soc.min() >= payload["battery"]["soc_min_kwh"] - 0.001
        assert soc.max() <= payload["battery"]["soc_max_kwh"] + 0.001


def test_float_series_balance_per_step(request_pv):
    """Unquantized engine series: balance per step to float precision."""
    life = LifetimeInputs(request_pv)
    simulate_lifetime(request_pv)
    for name in ("self_consumption", "price_optimized"):
        trace = timeseries_store.lookup_year1(life, name)
        year = expand_trace(life, trace)
        lhs = life.pv + year.imp + year.discharge
        rhs = life.load + year.exp + year.charge_pv + year.charge_grid
        assert np.abs(lhs - rhs).max() < 1e-9
        battery = life.battery(1.0)
        eta = battery.efficiency
        losses = (year.charge_pv + year.charge_grid) * (1 - eta) + year.discharge * (1 / eta - 1)
        dsoc = np.diff(year.soc, prepend=battery.soc_min)
        # Bus-side in minus out equals stored change plus conversion losses.
        assert np.abs(year.charge_pv + year.charge_grid - year.discharge - dsoc - losses).max() < 1e-9
        assert (year.imp >= -1e-12).all() and (year.exp >= -1e-12).all()


@pytest.mark.parametrize("case", sorted(GOLDEN_CASES))
def test_payload_balance_golden(case):
    _check_payload_balance(year1_timeseries(GOLDEN_CASES[case]()))


def test_payload_balance_random():
    for i in range(3):
        _check_payload_balance(year1_timeseries(random_request(random.Random(4400 + i))))


def test_totals_match_lifetime_year1():
    request = _golden_b()
    raw = simulate_with_wear(request)  # B′ at its wear cost, as the economics book it
    opt = simulate_optimal_lifetime(
        request, wear=optimal_wear(load_optimal_config(), raw.wear)
    )
    timeseries_store.clear()  # the chart must not depend on the store
    payload = year1_timeseries(request)
    runs = {name: years[0] for name, years in raw.years.items()}
    runs[OPTIMAL_NAME] = opt.years[0]
    assert list(payload["strategies"]) == ["self_consumption", "price_optimized", OPTIMAL_NAME]
    for name, run in runs.items():
        summary = payload["strategies"][name]["summary"]
        assert summary["import_kwh"] == pytest.approx(run.import_kwh, abs=1e-3)
        assert summary["export_kwh"] == pytest.approx(run.export_kwh, abs=1e-3)
        assert summary["charge_kwh"] == pytest.approx(run.charge_kwh, abs=1e-3)
        assert summary["discharge_kwh"] == pytest.approx(run.discharge_kwh, abs=1e-3)
        assert summary["losses_kwh"] == pytest.approx(run.losses_kwh, abs=1e-3)
        series = payload["strategies"][name]["series"]
        # Quantized sums stay close to the engine's totals (Wh rounding).
        assert decode(series["import_kwh"], ENERGY_UNIT_KWH).sum() == pytest.approx(
            run.import_kwh, abs=5.0
        )
        assert decode(series["discharge_kwh"], ENERGY_UNIT_KWH).sum() == pytest.approx(
            run.discharge_kwh, abs=5.0
        )


def test_cycles_match_result_degradation():
    request = _golden_b()
    result = run_simulation(request)
    payload = year1_timeseries(request)
    for name, strat in result.strategies.items():
        assert payload["strategies"][name]["summary"]["equivalent_full_cycles"] == pytest.approx(
            strat.degradation.equivalent_full_cycles_year1, abs=0.01
        )


def test_prices_match_year1_prices():
    request = _golden_b()
    life = LifetimeInputs(request)
    payload = year1_timeseries(request)
    buy = decode(payload["series"]["buy_dkk_kwh"], PRICE_UNIT_DKK)
    sell = decode(payload["series"]["sell_dkk_kwh"], PRICE_UNIT_DKK)
    assert np.abs(buy - life.year1_prices.buy).max() <= PRICE_UNIT_DKK
    assert np.abs(sell - life.year1_prices.sell).max() <= PRICE_UNIT_DKK
    assert payload["start"] == "2025-01-01T00:00:00+01:00"
    assert payload["timezone"] == "Europe/Copenhagen"
    assert payload["n"] == len(life.pv)
    assert payload["day_starts"][0] == 0 and len(payload["day_starts"]) == 365


def test_store_reuses_lifetime_traces(monkeypatch):
    """After /simulate ran, the timeseries dispatch nothing again."""
    request = _golden_b()
    run_simulation(request)
    stored = timeseries_store.stats()["size"]
    assert stored == 1

    def boom(*a, **kw):
        raise AssertionError("year 1 dispatched again")

    monkeypatch.setattr("besscalc.timeseries.dispatch_year", boom)
    monkeypatch.setattr("besscalc.timeseries.OptimalSolver", boom)
    payload = year1_timeseries(request)
    assert set(payload["strategies"]) == {"self_consumption", "price_optimized", OPTIMAL_NAME}


def test_store_and_recompute_give_identical_payloads():
    request = _golden_b()
    cold = year1_timeseries(request)  # nothing stored: year 1 dispatched here
    run_simulation(request)
    warm = year1_timeseries(request)
    assert cold == warm


def test_store_off_by_env(monkeypatch):
    monkeypatch.setenv(timeseries_store.SIZE_ENV, "0")
    timeseries_store.clear(reset=True)
    request = _golden_b()
    simulate_lifetime(request)
    assert timeseries_store.stats()["size"] == 0
    assert year1_timeseries(request)["strategies"]["self_consumption"]["summary"]


def test_optimal_only_when_computed_and_filter():
    no_pv = GOLDEN_CASES["a_no_pv_dk2_radius"]()
    assert list(year1_timeseries(no_pv)["strategies"]) == ["self_consumption", "price_optimized"]
    forced = no_pv.model_copy(update={"scenario": ScenarioConfig(optimal_dispatch=True)})
    assert OPTIMAL_NAME in year1_timeseries(forced)["strategies"]
    only = year1_timeseries(_golden_b(), ["price_optimized", "nonsense"])
    assert list(only["strategies"]) == ["price_optimized"]


def test_advanced_request_uses_effective_battery():
    from besscalc.advanced import AdvancedOverrides

    request = _golden_b().model_copy(
        update={
            "advanced": AdvancedOverrides.model_validate(
                {"battery": {"roundtrip_efficiency_pct": 85}}
            )
        }
    )
    payload = year1_timeseries(request)
    assert payload["battery"]["roundtrip_efficiency"] == pytest.approx(0.85)
    _check_payload_balance(payload)


def test_simulate_results_unchanged_by_hooks(monkeypatch):
    """The store hooks do not change any simulation output."""
    request = _golden_b()
    with_store = run_simulation(request).model_dump()
    clear_lifetime_cache()
    monkeypatch.setenv(timeseries_store.SIZE_ENV, "0")
    timeseries_store.clear(reset=True)
    without = run_simulation(request).model_dump()
    assert timeseries_store.stats()["size"] == 0
    assert with_store == without


# ---- cross-feature: the chart shows the dispatch the economics book ----------------


def _cross_cases() -> dict:
    from parity_cases import synthetic_series

    from besscalc.models import ConsumptionSpec, SimulationRequest, SiteSpec

    golden_b = _golden_b()
    short = golden_b.model_copy(
        update={"battery": golden_b.battery.model_copy(update={"lifetime_years": 4})}
    )

    def anc(request, **spec):
        return SimulationRequest.model_validate(
            {**request.model_dump(mode="json"), "ancillary": spec}
        )

    return {
        "wear_default": short,
        "contract_fixed": short.model_copy(
            update={"site": SiteSpec(price_area="DK1", dso=golden_b.site.dso,
                                     contract="fixed", fixed_price_dkk_kwh=0.95)}
        ),
        "custom_series_dso_flat": short.model_copy(
            update={
                "consumption": ConsumptionSpec(series_kwh=synthetic_series()),
                "scenario": ScenarioConfig(dso_tariff_rule="first_year_flat"),
            }
        ),
        "ancillary": anc(short, market="fcr_dk1", start_hour=17, end_hour=21),
    }


@pytest.mark.parametrize("case", sorted(_cross_cases()))
def test_cross_feature_store_and_fallback_match_economics(case):
    """Stored traces (from /simulate) and the fallback dispatch (store
    evicted, lifetime cache warm) give the same payload, and its cycles are
    the economics' year 1, for B′ at the request's wear cost and with an
    ancillary reservation when requested."""
    request = _cross_cases()[case]
    result = run_simulation(request)
    if request.ancillary is not None:
        # The chart shows the reserved dispatch: compare with the reserved run.
        booked = run_simulation(request, ancillary_core=True)
        assert result.ancillary is not None
    else:
        booked = result
    assert booked.wear_cost is not None
    warm = year1_timeseries(request)
    timeseries_store.clear()
    cold = year1_timeseries(request)  # year 1 re-dispatched with the cached wear cost
    assert cold == warm
    _check_payload_balance(warm)
    assert set(warm["strategies"]) == set(booked.strategies)
    for name, strat in booked.strategies.items():
        assert warm["strategies"][name]["summary"]["equivalent_full_cycles"] == pytest.approx(
            strat.degradation.equivalent_full_cycles_year1, abs=0.01
        ), name
    if request.ancillary is not None:
        info = warm["ancillary"]
        assert info["reserved_kw"] > 0 and info["reserved_hours"] > 0
        assert info["activation_up_kwh"] >= 0 and info["activation_down_kwh"] >= 0
    else:
        assert "ancillary" not in warm


def test_wear_cost_changes_the_charted_b_prime():
    """B′ in the chart is the wear-aware dispatch, not the wear-blind pass 0."""
    request = _cross_cases()["wear_default"]
    result = run_simulation(request)
    assert result.wear_cost.wear_cost_dkk_kwh > 0
    payload = year1_timeseries(request)
    blind = simulate_lifetime(request, None, 0.0).years["price_optimized"][0]
    charted = payload["strategies"]["price_optimized"]["summary"]["discharge_kwh"]
    assert charted != pytest.approx(blind.discharge_kwh, abs=1e-3)
