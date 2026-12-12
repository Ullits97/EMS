"""Reuse of identical work (besscalc/reuse.py) must not change any output.

Cached/reused results are compared with the plain computation byte for byte
(the JSON the API returns), for the golden/parity cases, the widget's
"Anbefal størrelse" sweeps and advanced-mode runs.
"""

from __future__ import annotations

import dataclasses
import threading

import pytest
from parity_cases import parity_cases, raw_fingerprint

from besscalc import reuse
from besscalc import simulate as sim
from besscalc.economics import run_simulation
from besscalc.wear import simulate_with_wear
from besscalc.models import (
    BatterySpec,
    ConsumptionSpec,
    PVSpec,
    SimulationRequest,
    SiteSpec,
)

# Like the demo tenant's catalog (api/tenants/demo.yaml).
_BATTERIES = [
    dict(name="Kompakt 5 kWh", capacity_kwh=5.0, power_kw=3.0, roundtrip_efficiency=0.93,
         depth_of_discharge=0.9, price_dkk_installed=32000),
    dict(name="Standard 10 kWh", capacity_kwh=10.0, power_kw=5.0, roundtrip_efficiency=0.92,
         depth_of_discharge=0.9, price_dkk_installed=52000),
    dict(name="Stor 15 kWh", capacity_kwh=15.0, power_kw=7.5, roundtrip_efficiency=0.92,
         depth_of_discharge=0.9, price_dkk_installed=72000),
]


def _widget_request(battery: dict, pv: dict | None, **site) -> SimulationRequest:
    return SimulationRequest(
        battery=BatterySpec(**battery),
        pv=None if pv is None else PVSpec(**pv),
        consumption=ConsumptionSpec(annual_kwh=4500.0, profile="base"),
        site=SiteSpec(**(site or {"price_area": "DK2", "dso": "radius"})),
    )


def _cases() -> dict[str, SimulationRequest]:
    cases = dict(parity_cases())
    for b in _BATTERIES:  # (a) recommend size without solar
        cases[f"widget_a_{b['name']}"] = _widget_request(b, None)
    for b in _BATTERIES[1:]:  # (b) "Jeg overvejer solceller": battery x PV sweep
        for kwp, price in ((4.0, 40000.0), (9.0, 78000.0)):
            pv = dict(kwp=kwp, orientation="S", price_dkk_installed=price)
            cases[f"widget_b_{b['name']}_{kwp}"] = _widget_request(b, pv, price_area="DK1", dso="n1")
    cases["existing_pv"] = _widget_request(
        _BATTERIES[1], dict(kwp=6.0, orientation="E_W", ownership="existing")
    )
    adv = SimulationRequest.model_validate(
        {
            **cases["widget_a_Standard 10 kWh"].model_dump(mode="json"),
            "advanced": {
                "battery": {"discharge_power_kw": 3, "cycle_life": 3000, "end_of_life_pct": 85},
                "economics": {"tariff_escalation_pct_yr": 2},
            },
        }
    )
    cases["advanced_escalation_cycle_life"] = adv
    return cases


CASES = _cases()


@pytest.fixture(autouse=True)
def _restore():
    yield
    reuse.set_enabled(True)
    reuse.clear_lifetime_cache(reset=True)


def _plain(request: SimulationRequest) -> str:
    reuse.set_enabled(False)
    try:
        return run_simulation(request).model_dump_json()
    finally:
        reuse.set_enabled(True)


@pytest.mark.parametrize("name", list(CASES))
def test_reused_output_is_byte_identical(name):
    request = CASES[name]
    plain = _plain(request)
    reuse.clear_lifetime_cache()
    miss = run_simulation(request).model_dump_json()  # within-call reuse (+ fills the cache)
    hit = run_simulation(request).model_dump_json()  # lifetime cache hit (plain requests)
    assert miss == plain
    assert hit == plain


def test_raw_lifetime_identical_with_and_without_year_reuse():
    for request in list(CASES.values())[:6]:
        reuse.set_enabled(False)
        plain = raw_fingerprint(sim.simulate_lifetime(request))
        reuse.set_enabled(True)
        assert raw_fingerprint(sim.simulate_lifetime(request)) == plain


def test_idle_years_are_accounted_once_per_price_shift(monkeypatch):
    """Self-consumption without PV never acts: one accounting per price shift."""
    calls = []
    real = sim.account_year

    def counted(*args, **kwargs):
        calls.append(args[4])  # ctx
        return real(*args, **kwargs)

    monkeypatch.setattr(sim, "account_year", counted)
    request = CASES["widget_a_Standard 10 kWh"]
    reuse.set_enabled(False)
    plain = raw_fingerprint(sim.simulate_lifetime(request))
    n_plain = len(calls)
    reuse.set_enabled(True)
    calls.clear()
    assert raw_fingerprint(sim.simulate_lifetime(request)) == plain
    assert n_plain == 2 * request.battery.lifetime_years
    assert len(calls) < n_plain - 10


def test_price_only_change_reuses_lifetime_simulation():
    base = CASES["widget_b_Standard 10 kWh_4.0"]
    data = base.model_dump(mode="json")
    data["battery"].update(name="Eget tilbud", price_dkk_installed=47000)
    data["pv"].update(price_dkk_installed=35000, ownership="considering")
    data["scenario"].update(realism_factor=0.8)  # discount_rate steers the wear cost
    edited = SimulationRequest.model_validate(data)

    reuse.clear_lifetime_cache()
    cache = reuse.get_lifetime_cache()
    run_simulation(base)
    assert cache.stats()["misses"] == 2  # A/B′ lifetime + strategy C (PV present)
    out = run_simulation(edited).model_dump_json()
    assert cache.stats()["hits"] == 2
    assert out == _plain(edited)


def test_optimal_flag_reuses_ab_lifetime_and_changes_result():
    """scenario.optimal_dispatch only decides whether C is computed: A/B′ and
    C lifetimes are reused across it, but results (and the API result cache
    key, which hashes the whole request) differ."""
    base = CASES["widget_b_Standard 10 kWh_4.0"]
    off = base.model_copy(
        update={"scenario": base.scenario.model_copy(update={"optimal_dispatch": False})}
    )
    reuse.clear_lifetime_cache()
    cache = reuse.get_lifetime_cache()
    with_c = run_simulation(base)
    without_c = run_simulation(off)
    assert (cache.stats()["misses"], cache.stats()["hits"]) == (2, 1)
    assert "optimal" in with_c.strategies and "optimal" not in without_c.strategies
    assert without_c.strategies["price_optimized"] == with_c.strategies["price_optimized"]
    assert without_c.model_dump_json() == _plain(off)


@pytest.mark.parametrize(
    "change",
    [
        ("battery", "capacity_kwh", 11.0),
        ("battery", "power_kw", 4.0),
        ("battery", "roundtrip_efficiency", 0.9),
        ("battery", "lifetime_years", 10),
        ("pv", "kwp", 5.0),
        ("pv", "orientation", "E_W"),
        ("consumption", "annual_kwh", 4600.0),
        ("site", "supplier_markup_dkk_kwh", 0.05),
        ("scenario", "tax_scenario", "normalized_post_2027"),
        ("scenario", "discount_rate", 0.03),  # discounts the value of capacity (wear.py)
    ],
)
def test_physics_change_misses(change):
    section, field, value = change
    base = CASES["widget_b_Standard 10 kWh_4.0"]
    data = base.model_dump(mode="json")
    data[section][field] = value
    other = SimulationRequest.model_validate(data)
    token = sim._reference_token("DK1")
    assert reuse.lifetime_key(base, token) != reuse.lifetime_key(other, token)


def test_concurrent_identical_requests_compute_once():
    request = CASES["widget_a_Stor 15 kWh"]
    plain = _plain(request)
    reuse.clear_lifetime_cache()
    cache = reuse.get_lifetime_cache()
    calls = []
    barrier = threading.Barrier(4)
    out: list[str] = []

    def compute(req, options):
        calls.append(1)
        return simulate_with_wear(req, options)  # the compute run_simulation caches

    def worker():
        barrier.wait()
        raw = reuse.cached_lifetime(request, None, compute)
        out.append(raw_fingerprint(raw))

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(calls) == 1
    assert cache.stats()["misses"] == 1
    assert all(o == out[0] for o in out)
    assert run_simulation(request).model_dump_json() == plain


def test_error_is_not_cached_and_waiters_recompute():
    request = CASES["widget_a_Kompakt 5 kWh"]
    reuse.clear_lifetime_cache()

    def boom(req, options):
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        reuse.cached_lifetime(request, None, boom)
    assert reuse.get_lifetime_cache().stats()["size"] == 0
    raw = reuse.cached_lifetime(request, None, sim.simulate_lifetime)
    assert raw.years["price_optimized"]


def test_callers_cannot_corrupt_cached_entry():
    request = CASES["widget_a_Kompakt 5 kWh"]
    reuse.clear_lifetime_cache()
    first = reuse.cached_lifetime(request, None, sim.simulate_lifetime)
    expected = raw_fingerprint(first)
    first.years["price_optimized"][0].cost_dkk = -1.0
    first.no_pv_years[0] = -1.0
    second = reuse.cached_lifetime(request, None, sim.simulate_lifetime)
    second.years["self_consumption"].clear()
    assert raw_fingerprint(reuse.cached_lifetime(request, None, sim.simulate_lifetime)) == expected


def test_cache_is_bounded_and_can_be_disabled(monkeypatch):
    monkeypatch.setenv(reuse.SIZE_ENV, "2")
    reuse.clear_lifetime_cache(reset=True)
    for b in _BATTERIES:
        run_simulation(_widget_request(b, None))
    assert reuse.get_lifetime_cache().stats()["size"] == 2

    monkeypatch.setenv(reuse.SIZE_ENV, "0")
    reuse.clear_lifetime_cache(reset=True)
    calls = []

    def compute(req, options):
        calls.append(1)
        return sim.simulate_lifetime(req, options)

    request = CASES["widget_a_Kompakt 5 kWh"]
    reuse.cached_lifetime(request, None, compute)
    reuse.cached_lifetime(request, None, compute)
    assert len(calls) == 2


def test_advanced_options_bypass_the_cache():
    calls = []

    def compute(req, options):
        calls.append(options)
        return sim.simulate_lifetime(req, options)

    request = CASES["widget_a_Kompakt 5 kWh"]
    options = sim.NO_OPTIONS
    reuse.cached_lifetime(request, options, compute)
    reuse.cached_lifetime(request, options, compute)
    assert calls == [options, options]


def test_clear_caches_also_clears_lifetime_cache():
    run_simulation(CASES["widget_a_Kompakt 5 kWh"])
    assert reuse.get_lifetime_cache().stats()["size"] >= 1
    sim.clear_caches()
    assert reuse.get_lifetime_cache().stats()["size"] == 0


def test_economic_only_fields_exist_on_the_models():
    """Guard: a renamed field must not silently fall out of the key filter."""
    fields = {
        "battery": BatterySpec.model_fields,
        "pv": PVSpec.model_fields,
        "scenario": SimulationRequest.model_fields["scenario"].annotation.model_fields,
    }
    for section, names in reuse.ECONOMIC_ONLY_FIELDS.items():
        for name in names:
            assert name in fields[section], (section, name)
    assert dataclasses.is_dataclass(sim.LifetimeRaw)


def _variant(base: SimulationRequest, section: str | None, patch: dict) -> SimulationRequest:
    data = base.model_dump(mode="json")
    if section is None:
        data.update(patch)
    else:
        data[section] = {**(data.get(section) or {}), **patch}
    return SimulationRequest.model_validate(data)


@pytest.mark.parametrize(
    ("section", "patch"),
    [
        ("scenario", {"dso_tariff_rule": "first_year_flat"}),  # DSO years
        ("site", {"contract": "fixed", "fixed_price_dkk_kwh": 0.9}),  # contract
        ("site", {"sell_fee_dkk_kwh": 0.02}),
        ("site", {"sell_price_fixed_dkk_kwh": 0.3}),
        ("consumption", {"series_kwh": [0.1] * 35040, "annual_kwh": None}),  # Eloverblik
        (None, {"ancillary": {"market": "fcr_dk1"}}),  # ancillary reservation
        ("scenario", {"discount_rate": 0.02}),  # values capacity in the wear cost
    ],
)
def test_cross_feature_inputs_change_every_cache_key(section, patch):
    """Lifetime/reuse cache, timeseries store and API result cache all key on
    each new input (only economic-only fields may share a lifetime run)."""
    from besscalc import timeseries_store

    base = CASES["widget_b_Standard 10 kWh_4.0"]
    other = _variant(base, section, patch)
    token = sim._reference_token("DK1")
    assert reuse.lifetime_key(base, token) != reuse.lifetime_key(other, token)
    life_a, life_b = sim.LifetimeInputs(base), sim.LifetimeInputs(other)
    assert timeseries_store.store_key(life_a) != timeseries_store.store_key(life_b)
    try:
        from api.simcache import cache_key
    except ImportError:  # engine-only checkout
        return
    assert cache_key("demo", base, "f") != cache_key("demo", other, "f")


def test_series_values_enter_the_keys_via_their_digest():
    base = CASES["widget_b_Standard 10 kWh_4.0"]
    one = _variant(base, "consumption", {"series_kwh": [0.1] * 35040, "annual_kwh": None})
    two = _variant(base, "consumption", {"series_kwh": [0.1] * 35039 + [0.2], "annual_kwh": None})
    token = sim._reference_token("DK1")
    assert reuse.lifetime_key(one, token) != reuse.lifetime_key(two, token)
    assert len(reuse.lifetime_key(one, token)) < 5000  # digest, not the values


def test_price_scenarios_flag_shares_the_lifetime_run():
    base = CASES["widget_b_Standard 10 kWh_4.0"]
    other = _variant(base, "scenario", {"price_scenarios": True})
    token = sim._reference_token("DK1")
    assert reuse.lifetime_key(base, token) == reuse.lifetime_key(other, token)
