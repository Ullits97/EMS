"""Strategy C ("Optimal styring (beta)") over the battery lifetime.

C runs on the engine's own inputs and physics: the same `LifetimeInputs`
(per-year prices incl. the elafgift/Energinet timeline and advanced-mode
escalation, PV, household load), the same `Battery` (SoC window,
efficiencies, power caps), the same booking (`simulate.account_year`) and the
same calendar + cycle aging (`degradation.AgingPath`, its own path like A and
B′).

When C is computed (`wants_optimal`): with ``scenario.optimal_dispatch``
unset ("auto") only when the household has PV — without PV the improved
price rules B′ already reach the optimum (prices are known a day ahead), so C
would only add runtime; ``true`` always, ``false`` never.

Lifetime sampling: C is solved exactly for the first and last year of each
price regime (consecutive years with the same flat elafgift/Energinet shift)
and linearly interpolated in between; with the bundled timeline that is 4
exact years out of 15. Because aging is sequential, the far end of an
interpolated stretch is solved at a projected state of health (the near
end's cycles repeated); every year still advances the aging path with its
own (interpolated) throughput.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache, partial

from .data import _load_yaml
from .degradation import AgingPath
from .dispatch.optimal import (
    NAME,
    BatteryParams,
    OptimalConfig,
    decision_points,
    load_forecast,
    pv_forecast,
    rolling_targets,
    settle_year,
)
from .engine_options import EngineOptions
from .models import SimulationRequest
from .simulate import LifetimeInputs, YearRun, retired_year
from .timeseries_store import remember_year1  # operation-chart hook

_YEAR_FIELDS = (
    "cost_dkk",
    "baseline_cost_dkk",
    "savings_self_consumption_dkk",
    "savings_arbitrage_dkk",
    "savings_tariff_avoidance_dkk",
    "import_kwh",
    "export_kwh",
    "charge_kwh",
    "discharge_kwh",
    "losses_kwh",
)


@lru_cache(maxsize=1)
def load_optimal_config() -> OptimalConfig:
    return OptimalConfig.from_dict(_load_yaml("optimal_dispatch.yaml") or {})


def wants_optimal(request: SimulationRequest) -> tuple[bool, str]:
    """(compute C?, reason "pv" | "requested") for a request."""
    flag = request.scenario.optimal_dispatch
    if flag is None:
        return request.pv is not None, "pv"
    return bool(flag), "requested"


@dataclass
class OptimalLifetime:
    years: list[YearRun]
    exact_years: list[int]  # 1-based years solved exactly
    aging: AgingPath


def _interp_run(a: YearRun, b: YearRun, w: float) -> YearRun:
    return YearRun(**{f: getattr(a, f) + w * (getattr(b, f) - getattr(a, f)) for f in _YEAR_FIELDS})


def _regime_key(life: LifetimeInputs, k: int) -> object:
    """Flat elafgift/Energinet shift of year k, plus its DSO tariff sheet when
    that differs from year 1's (escalation is ignored: an escalated stretch
    is interpolated between its exact ends)."""
    return life.regime_key(k)  # dso-years hook


def exact_years(life: LifetimeInputs, years: int, sampling: bool) -> list[int]:
    """0-based years solved exactly: first and last of each price regime."""
    if not sampling:
        return list(range(years))
    keys = [_regime_key(life, k) for k in range(years)]
    exact: set[int] = set()
    k = 0
    while k < years:
        j = k
        while j + 1 < years and keys[j + 1] == keys[k]:
            j += 1
        exact.update({k, j})
        k = j + 1
    return sorted(exact)


class OptimalSolver:
    """Solves single C years for one request (forecasts computed once)."""

    def __init__(self, life: LifetimeInputs, cfg: OptimalConfig, wear: float | None = None):
        self.life = life
        self.cfg = cfg
        self.wear = wear  # wear-cost hook: DP wear penalty (None = cfg value)
        self.pv_fc = pv_forecast(life.pv, cfg)
        self.load_fc = load_forecast(life.load, cfg.load_forecast_days)
        self.day_starts, self.decisions = decision_points(life.index, cfg.decision_hour)

    def solve(self, k: int, soh: float, perfect: bool = False, on_trace=None) -> YearRun:
        """Year k (0-based) at state of health `soh`. `perfect` uses actual
        PV/load as forecasts and a longer look-ahead (reference only).
        `on_trace` receives the year's dispatch trace (operation chart)."""
        life = self.life
        _, _, prices, _, base_cost = life.year(k)
        eol = life.opts.end_of_life
        if eol is not None and soh < eol:  # advanced-mode hook: retired battery
            return retired_year(base_cost)
        battery = life.battery(soh)
        # ancillary hook: reserved slots cap power and narrow the SoC window
        limits = None if life.ancillary is None else life.ancillary.limits(battery)
        targets = rolling_targets(
            self.day_starts,
            self.decisions,
            prices.buy,
            prices.sell,
            life.pv if perfect else self.pv_fc,
            life.load if perfect else self.load_fc,
            BatteryParams.from_battery(battery),
            self.cfg,
            extra_days=self.cfg.perfect_extra_days if perfect else 0,
            wear=self.wear,
            limits=limits,
        )
        if on_trace is None and k == 0 and soh == 1.0 and not perfect:  # operation-chart hook
            on_trace = partial(remember_year1, life, NAME)
        return settle_year(
            life.pv, life.load, prices, targets, battery, life.tolerance, base_cost,
            co2_g_per_kwh=life.co2,  # co2 hook
            limits=limits,  # ancillary hook
            on_trace=on_trace,  # operation-chart hook
        )

    def cycles(self, run: YearRun, soh: float) -> float:
        return self.life.cycles(run.discharge_kwh, self.life.battery(soh))


def simulate_optimal_lifetime(
    request: SimulationRequest,
    options: EngineOptions | None = None,
    cfg: OptimalConfig | None = None,
    wear: float | None = None,  # wear-cost hook: B′'s fixed-point wear cost (wear.py)
) -> OptimalLifetime:
    cfg = cfg or load_optimal_config()
    life = LifetimeInputs(request, options)
    solver = OptimalSolver(life, cfg, wear)
    years = request.battery.lifetime_years
    exact = exact_years(life, years, cfg.lifetime_sampling)
    aging = AgingPath.start()
    solved: dict[int, YearRun] = {}
    out: list[YearRun] = []
    for k in range(years):
        soh = aging.soh[-1]
        if k in exact:
            if k not in solved:
                solved[k] = solver.solve(k, soh)
            run = solved[k]
        else:
            lo = max(e for e in exact if e < k)
            hi = min(e for e in exact if e > k)
            if hi not in solved:
                # Project the state of health at `hi` with year `lo`'s cycles.
                projected = AgingPath(soh=list(aging.soh), efc=list(aging.efc))
                for _ in range(k, hi):
                    projected.advance(aging.efc[lo], life.calendar_rate, life.cycle_life)
                solved[hi] = solver.solve(hi, projected.soh[-1])
            run = _interp_run(solved[lo], solved[hi], (k - lo) / (hi - lo))
        out.append(run)
        aging.advance(solver.cycles(run, soh), life.calendar_rate, life.cycle_life)
    return OptimalLifetime(out, [k + 1 for k in exact], aging)
