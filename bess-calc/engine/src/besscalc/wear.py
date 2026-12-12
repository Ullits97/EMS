"""Value-based marginal wear cost for the dispatch decisions (docs/slid.md).

Ageing is already booked once in the economics: each year is simulated with
the capacity left after the previous years (degradation.py), and the battery
price is the investment. A wear cost therefore only *steers* dispatch: B′
skips a grid round trip and C's DP skips a discharge when the price spread
after losses does not cover it. It is never subtracted from savings.

Marginal wear cost of one delivered kWh in year k (0-based):

    w_k = L_k * V_k / eta

    L_k = (1 - EOL_SOH) / (cycle_life * SoH_k)
          usable capacity lost per storage-side kWh discharged, in kWh of
          nominal usable capacity (the linear cycle-aging model: 20 % of
          capacity per `cycle_life` full equivalent cycles, cycles counted on
          the current usable capacity); 0 once SoH sits at the floor.
    V_k = sum_{j > k} m_j / (1 + r)^(j - k)
          value of 1 kWh usable capacity over the rest of the horizon,
          discounted to year k. Capacity lost in year k is missing from year
          k + 1 on (aging is applied at the year end); nothing after the
          horizon (the economics has no residual value either).
    m_j = (S_j(SoH_j) - S_j(SoH_j - h)) / (h * usable_nominal)
          marginal value of capacity in year j: the simulated (unscaled) B′
          savings lost when that year's capacity is h lower, per kWh. Solved
          at the first and last year of each price regime (like strategy C's
          exact years), linear in between. B′'s plan does not depend on the
          state of health, so each point costs one dispatch + booking.

The dispatch uses one wear cost for the whole horizon: the discharge-weighted
mean of w_k (strategy B′ plans per price level, and a single number is what
an installer can read and override). It is the fixed point of
"simulate -> value of capacity -> wear cost": pass 0 simulates B′ with wear 0
(kept as the comparison "uden slidomkostning"), every further pass uses the
previous estimate, until the recomputed value is within tolerance of the one
used (config/wear.yaml). Strategy C uses the same value in its DP.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

from .data import _load_yaml
from .degradation import EOL_SOH, SOH_FLOOR, AgingPath
from .engine_options import EngineOptions
from .models import SimulationRequest
from .simulate import (
    LifetimeInputs,
    LifetimeRaw,
    YearRun,
    account_year,
    dispatch_year,
    request_strategies,
    simulate_lifetime,
)

B_NAME = "price_optimized"


@dataclass(frozen=True)
class WearConfig:
    fd_soh_step: float = 0.05
    max_passes: int = 3
    tol_dkk_kwh: float = 0.005
    tol_rel: float = 0.10


@lru_cache(maxsize=1)
def load_wear_config() -> WearConfig:
    cfg = _load_yaml("wear.yaml") or {}
    known = set(WearConfig.__dataclass_fields__)
    return WearConfig(**{k: v for k, v in cfg.items() if k in known})


@dataclass(frozen=True)
class WearEstimate:
    """Marginal wear cost recomputed from one B′ lifetime simulation."""

    wear_dkk_kwh: float  # discharge-weighted mean of by_year
    by_year: tuple[float, ...]  # w_k [DKK per delivered kWh]
    capacity_value: tuple[float, ...]  # m_j [DKK per kWh usable capacity and year]
    loss_per_kwh: tuple[float, ...]  # L_k / eta [kWh capacity lost per delivered kWh]


@dataclass(frozen=True)
class WearResult:
    """The wear cost used by B′ and C, how it was found, and B′ without it."""

    wear_dkk_kwh: float
    source: str  # "computed" (fixed point) | "override" (advanced mode)
    history: tuple[float, ...]  # estimate after each pass (pass 0 = wear 0)
    passes: int  # B′ lifetime simulations
    estimate: WearEstimate | None  # from the final pass (None for an override)
    zero_years: tuple[YearRun, ...] | None  # B′ with wear 0 (comparison)
    zero_soh: tuple[float, ...] | None
    zero_efc: tuple[float, ...] | None


def _usable(battery) -> float:
    return battery.soc_max - battery.soc_min


def _sample_years(life: LifetimeInputs, years: int) -> list[int]:
    from .optimal_lifetime import exact_years  # lazy: optimal_lifetime imports simulate

    return exact_years(life, years, True)


def capacity_values(
    life: LifetimeInputs,
    request: SimulationRequest,
    raw: LifetimeRaw,
    wear: float,
    step: float,
) -> list[float]:
    """m_j for every lifetime year of B′ in `raw` (simulated with `wear`)."""
    runs = raw.years[B_NAME]
    soh = raw.aging[B_NAME].soh
    n = len(runs)
    strategy = request_strategies(request, life.opts, life.defaults, wear)[1]
    usable_nom = _usable(life.battery(1.0))
    eol = life.opts.end_of_life
    sampled: dict[int, float] = {}
    for k in _sample_years(life, n):
        lo = soh[k] - step
        if usable_nom <= 0.0 or lo <= 0.0 or (eol is not None and soh[k] < eol):
            sampled[k] = 0.0  # no capacity, or retired (advanced mode): worth nothing
            continue
        delta, plan_id, prices, _, base_cost = life.year(k)
        _, ctx = life.plan_and_context(strategy, delta, plan_id)
        battery = life.battery(lo)
        # ancillary hook: a reserved battery dispatches with the reservation
        dispatch = dispatch_year if life.ancillary is None else life.ancillary.dispatch
        trace = dispatch(ctx, battery)
        run = account_year(
            life.pv, life.load, prices, ctx, trace, battery, life.tolerance, base_cost
        )
        gain = runs[k].savings_total_dkk - run.savings_total_dkk
        sampled[k] = max(gain / (step * usable_nom), 0.0)
    keys = sorted(sampled)
    out = []
    for k in range(n):
        if k in sampled:
            out.append(sampled[k])
            continue
        a = max(e for e in keys if e < k)
        b = min(e for e in keys if e > k)
        out.append(sampled[a] + (k - a) / (b - a) * (sampled[b] - sampled[a]))
    return out


def estimate_wear(
    life: LifetimeInputs,
    request: SimulationRequest,
    raw: LifetimeRaw,
    wear: float,
    cfg: WearConfig,
) -> WearEstimate:
    """Recompute the marginal wear cost from B′'s lifetime run with `wear`."""
    m = capacity_values(life, request, raw, wear, cfg.fd_soh_step)
    soh = raw.aging[B_NAME].soh
    runs = raw.years[B_NAME]
    n = len(runs)
    rate = request.scenario.discount_rate
    eta = life.battery(1.0).efficiency
    fade = (1.0 - EOL_SOH) / life.cycle_life
    by_year = []
    loss = []
    for k in range(n):
        lk = 0.0 if soh[k] <= SOH_FLOOR + 1e-12 else fade / soh[k]
        value = 0.0
        for j in range(k + 1, n):
            value += m[j] / (1.0 + rate) ** (j - k)
        loss.append(lk / eta)
        by_year.append(lk * value / eta)
    weights = [r.discharge_kwh for r in runs]
    total = sum(weights)
    if total > 0.0:
        mean = sum(w * x for w, x in zip(weights, by_year)) / total
    else:
        mean = sum(by_year) / n
    return WearEstimate(mean, tuple(by_year), tuple(m), tuple(loss))


def round_wear(value: float) -> float:
    """The wear cost the dispatch uses: 4 decimals (0.01 øre/kWh), formatted
    like the browser port's pyFixed so both engines plan with the same float."""
    return float(f"{value:.4f}")


def converged(estimate: float, used: float, cfg: WearConfig) -> bool:
    return abs(estimate - used) <= max(cfg.tol_dkk_kwh, cfg.tol_rel * used)


def simulate_with_wear(
    request: SimulationRequest, options: EngineOptions | None = None
) -> LifetimeRaw:
    """simulate_lifetime for A and B′ with B′ at its value-based wear cost
    (or the advanced-mode override); `raw.wear` says how it was found."""
    override = None if options is None else options.wear_cost_dkk_kwh
    if override is not None:
        raw = simulate_lifetime(request, options, override)
        raw.wear = WearResult(override, "override", (), 1, None, None, None, None)
        return raw

    cfg = load_wear_config()
    raw = simulate_lifetime(request, options, 0.0)  # pass 0: A and wear-blind B′
    zero_years = tuple(raw.years[B_NAME])
    zero_aging = raw.aging[B_NAME]
    life = LifetimeInputs(request, options)
    used = 0.0
    est = estimate_wear(life, request, raw, used, cfg)
    history = [est.wear_dkk_kwh]
    passes = 1
    while passes < cfg.max_passes and not converged(est.wear_dkk_kwh, used, cfg):
        used = round_wear(est.wear_dkk_kwh)
        nxt = simulate_lifetime(request, options, used, only=(B_NAME,))
        passes += 1
        raw.years[B_NAME] = nxt.years[B_NAME]
        raw.aging[B_NAME] = nxt.aging[B_NAME]
        est = estimate_wear(life, request, raw, used, cfg)
        history.append(est.wear_dkk_kwh)
    raw.wear = WearResult(
        wear_dkk_kwh=used,
        source="computed",
        history=tuple(history),
        passes=passes,
        estimate=est,
        zero_years=zero_years,
        zero_soh=tuple(zero_aging.soh),
        zero_efc=tuple(zero_aging.efc),
    )
    return raw


def aging_from(soh: tuple[float, ...], efc: tuple[float, ...]) -> AgingPath:
    """An AgingPath view of stored (soh, efc) (loss split not needed)."""
    return AgingPath(soh=list(soh), efc=list(efc))
