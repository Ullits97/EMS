"""Optional own meter data (consumption_series) replacing the synthetic profile."""

from __future__ import annotations

import math

import numpy as np
import pytest
from pydantic import ValidationError

from besscalc.components.consumption import consumption_series
from besscalc.economics import run_simulation
from besscalc.meter_data import meter_series_to_steps
from besscalc.models import ConsumptionSpec, PVSpec, SimulationRequest

from golden_cases import case_a_no_pv, result_fingerprint


def _flat(n: int, kwh_per_slot: float) -> list[float]:
    return [kwh_per_slot] * n


# --- request validation -------------------------------------------------------


@pytest.mark.parametrize("n", [8760, 35040])
def test_valid_lengths_accepted_and_annual_derived(n):
    spec = ConsumptionSpec(annual_kwh=1.0, consumption_series=_flat(n, 4000.0 / n))
    assert spec.annual_kwh == pytest.approx(4000.0)


@pytest.mark.parametrize("n", [0, 24, 8759, 8784, 35039, 35136])
def test_wrong_length_rejected(n):
    with pytest.raises(ValidationError, match="8760 hourly or 35040"):
        ConsumptionSpec(annual_kwh=1.0, consumption_series=_flat(n, 0.5))


def test_negative_rejected():
    values = _flat(8760, 0.5)
    values[100] = -0.1
    with pytest.raises(ValidationError, match="negative"):
        ConsumptionSpec(annual_kwh=1.0, consumption_series=values)


def test_non_finite_rejected():
    values = _flat(8760, 0.5)
    values[5] = math.nan
    with pytest.raises(ValidationError, match="finite"):
        ConsumptionSpec(annual_kwh=1.0, consumption_series=values)


def test_implausible_max_rejected():
    hourly = _flat(8760, 0.5)
    hourly[10] = 60.0  # 60 kW average for an hour
    with pytest.raises(ValidationError, match="plausible maximum"):
        ConsumptionSpec(annual_kwh=1.0, consumption_series=hourly)
    quarter = _flat(35040, 0.1)
    quarter[10] = 13.0  # 52 kW over 15 min
    with pytest.raises(ValidationError, match="plausible maximum"):
        ConsumptionSpec(annual_kwh=1.0, consumption_series=quarter)
    quarter[10] = 12.0  # 48 kW: fine
    ConsumptionSpec(annual_kwh=1.0, consumption_series=quarter)


def test_all_zero_and_too_large_rejected():
    with pytest.raises(ValidationError, match="zero"):
        ConsumptionSpec(annual_kwh=1.0, consumption_series=_flat(8760, 0.0))
    with pytest.raises(ValidationError, match="limit"):
        ConsumptionSpec(annual_kwh=1.0, consumption_series=_flat(8760, 12.0))


def test_absent_series_not_serialized():
    """Opt-in: without a series the echo JSON is byte-identical to before."""
    spec = ConsumptionSpec(annual_kwh=4500.0, profile="base")
    assert "consumption_series" not in spec.model_dump_json()
    assert spec.model_dump() == {
        "annual_kwh": 4500.0,
        "profile": "base",
        "ev_charging": "evening",
        "ev_km_per_year": 15000.0,
    }


def test_hourly_expansion_splits_evenly():
    hourly = np.arange(8760, dtype=float) / 1000.0
    steps = meter_series_to_steps(hourly.tolist(), 35040)
    assert len(steps) == 35040
    assert steps[:4].tolist() == [0.0] * 4
    assert steps[4:8] == pytest.approx([0.00025] * 4)
    assert steps.sum() == pytest.approx(hourly.sum())


# --- engine behavior ----------------------------------------------------------


def test_series_equal_to_synthetic_profile_reproduces_result():
    base = case_a_no_pv()
    synthetic = consumption_series(base.consumption, 35040)
    with_series = base.model_copy(
        update={
            "consumption": ConsumptionSpec(
                annual_kwh=1.0, profile="base", consumption_series=synthetic.tolist()
            )
        }
    )
    assert with_series.consumption.annual_kwh == pytest.approx(4500.0)

    ref = result_fingerprint(run_simulation(base))
    own_result = run_simulation(with_series)
    own = result_fingerprint(own_result)
    assert own.keys() == ref.keys()
    for key, value in ref.items():
        assert own[key] == pytest.approx(value, abs=0.02), key

    assert any(a.startswith("Forbrug: husstandens egne måledata") for a in own_result.assumptions)
    assert not any(a.startswith("Forbrugsprofil:") for a in own_result.assumptions)
    assert not any("Eloverblik kun køb fra nettet" in a for a in own_result.assumptions)


def test_pv_caveat_when_series_and_pv():
    base = case_a_no_pv()
    req = SimulationRequest(
        battery=base.battery,
        pv=PVSpec(kwp=6.0, orientation="S"),
        consumption=ConsumptionSpec(annual_kwh=1.0, consumption_series=_flat(8760, 0.5)),
        site=base.site,
    )
    result = run_simulation(req)
    assert any("Eloverblik kun køb fra nettet" in a for a in result.assumptions)
    assert "consumption_series" in result.model_dump_json()


def test_cache_keys_include_series_digest():
    """Two uploads with the same annual kWh and profile must never share the
    household-load caches (simulate._pv_load / _plan_and_context)."""
    from besscalc.simulate import LifetimeContext, _cons_key

    base = case_a_no_pv()
    flat = _flat(8760, 4500.0 / 8760)
    evening = [0.2] * 8760
    for i in range(17, 8760, 24):
        evening[i] += 4500.0 / 365 - 0.2 * 24  # same annual total, all extra at 17-18
    a = base.model_copy(
        update={"consumption": ConsumptionSpec(annual_kwh=1.0, consumption_series=flat)}
    )
    b = base.model_copy(
        update={"consumption": ConsumptionSpec(annual_kwh=1.0, consumption_series=evening)}
    )
    assert a.consumption.annual_kwh == pytest.approx(b.consumption.annual_kwh)
    ka, kb = _cons_key(a.consumption), _cons_key(b.consumption)
    assert len(ka) == 5 and len(kb) == 5
    assert ka[4] != kb[4]  # distinct series digests
    # the synthetic-profile key is unchanged (no digest) when no series is given
    assert len(_cons_key(base.consumption)) == 4

    la = LifetimeContext(a).load
    lb = LifetimeContext(b).load
    assert not np.array_equal(la, lb)
    assert la.sum() == pytest.approx(lb.sum())
    ra, rb = run_simulation(a), run_simulation(b)
    assert (
        ra.strategies["price_optimized"].year1.savings_total_dkk
        != rb.strategies["price_optimized"].year1.savings_total_dkk
    )


def test_english_assumption_lines():
    base = case_a_no_pv()
    req = SimulationRequest(
        battery=base.battery,
        pv=PVSpec(kwp=6.0, orientation="S"),
        consumption=ConsumptionSpec(annual_kwh=1.0, consumption_series=_flat(8760, 0.5)),
        site=base.site,
    )
    result = run_simulation(req, "en")
    assert any(a.startswith("Consumption: the household's own meter data") for a in result.assumptions)
    assert any("Eloverblik only shows purchases" in a for a in result.assumptions)
