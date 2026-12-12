"""Low / middle / high price scenarios: savings under calmer or more volatile
future day-ahead prices (docs/prisscenarier.md).

A home battery earns from price *differences* within the day, so the
uncertainty that matters most is how volatile future prices will be. The
scenarios transform the reference-year spot series (2025) per local day:

    spot'[t] = mean_day + factor * (spot[t] - mean_day)

i.e. every price's deviation from its own day's mean is scaled by
`volatility_factor`, which scales every intraday spread measure (daily
max - min, top-4 minus bottom-4 hours, intraday standard deviation) by
exactly that factor and leaves each day's mean price (the level) unchanged.
The factors come from the 2021-2025 history (config/price_scenarios.yaml).

`middle` is the regular calculation (factor 1, the untouched reference
series): its figures are copied from the main result, so headline numbers
and goldens are unchanged. `low` and `high` re-run strategies A and B′ on the
transformed prices with the request's own PV, load, battery, tariffs, taxes
and aging (each strategy and scenario along its own aging path). Strategy C
is not re-run (it would add about a second per scenario; the headline is B′).

Efficiency: everything that does not depend on prices is reused from the
main calculation's caches - PV/load series, strategy A's plan and dispatch
context (A ignores prices, so its dispatch traces are also shared by both
scenarios), the per-year tax shifts. Per scenario only B′'s plan (once per
price level), the dispatch and the vectorised accounting are recomputed. With
`lifetime_sampling` (default) only the first and last year of each tax regime
plus the midpoint of long regimes are simulated (5 of 15 years with the
bundled timeline) and the years in between are interpolated, like strategy C
does; `tests/test_price_scenarios.py` bounds the interpolation error.

Opt-in with `scenario.price_scenarios: true`; without it the result is
byte-identical to before. The widget renders the regular result first and
then asks for the scenarios with a second request, which reuses the lifetime
simulations of A, B′ and C from the lifetime cache (the flag is an
economic-only field in reuse.py), so only the scenario runs are new work.
Advanced-mode runs (EngineOptions: installer price knobs) skip them.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

import numpy as np
import pandas as pd

from .data import _load_yaml
from .degradation import AgingPath
from .engine_options import EngineOptions
from .format_da import fmt_number
from .contract import site_from_key  # electricity-contract: markup or contract terms
from .models import SimulationRequest
from .optimal_lifetime import _interp_run, _regime_key, exact_years
from .price_scenario_models import PriceScenario, PriceScenarios, ScenarioFigures
from .prices import PriceSet, build_prices
from .reuse import YearReuse, get_lifetime_cache, is_enabled, lifetime_key
from .simulate import (
    LifetimeInputs,
    LifetimeRaw,
    YearRun,
    _frozen,
    _pv_load,
    _reference_inputs,
    _strategy_from_key,
    _strategy_key,
    account_year,
    baseline_cost,
    build_dispatch_context,
    build_year_plan,
    dispatch_year,
    request_strategies,
)

STRATEGIES = ("self_consumption", "price_optimized")


@dataclass(frozen=True)
class ScenarioDef:
    key: str
    label_da: str
    volatility_factor: float
    description_da: str


@dataclass(frozen=True)
class PriceScenarioConfig:
    scenarios: tuple[ScenarioDef, ...]  # low, middle, high
    lifetime_sampling: bool
    note_da: str

    @classmethod
    def from_dict(cls, raw: dict) -> PriceScenarioConfig:
        defs = tuple(
            ScenarioDef(
                key=str(s["key"]),
                label_da=str(s["label_da"]),
                volatility_factor=float(s["volatility_factor"]),
                description_da=str(s["description_da"]),
            )
            for s in raw["scenarios"]
        )
        if [d.key for d in defs] != ["low", "middle", "high"]:
            raise ValueError("price_scenarios.yaml must list low, middle, high in that order")
        if defs[1].volatility_factor != 1.0:
            raise ValueError("the middle price scenario is the reference year (factor 1.0)")
        return cls(
            scenarios=defs,
            lifetime_sampling=bool(raw.get("lifetime_sampling", True)),
            note_da=str(raw.get("note_da", "")),
        )


@lru_cache(maxsize=1)
def load_price_scenario_config() -> PriceScenarioConfig:
    return PriceScenarioConfig.from_dict(_load_yaml("price_scenarios.yaml"))


def wants_price_scenarios(request: SimulationRequest, options: EngineOptions | None) -> bool:
    """Opt-in: computed for plain requests with `scenario.price_scenarios: true`."""
    if options is not None:  # advanced mode: installer price knobs, no scenarios
        return False
    return request.scenario.price_scenarios is True


def scale_intraday(spot: np.ndarray, day_starts: np.ndarray, factor: float) -> np.ndarray:
    """Scale each price's deviation from its local day's mean by `factor`.

    The day mean is a left-to-right sum divided by the day's slot count, so the
    browser port reproduces it bit for bit."""
    n = len(spot)
    out = np.empty(n)
    bounds = [int(s) for s in day_starts] + [n]
    for lo, hi in zip(bounds[:-1], bounds[1:]):
        day = spot[lo:hi]
        mean = float(np.cumsum(day)[-1]) / (hi - lo)
        out[lo:hi] = mean + factor * (day - mean)
    return out


@lru_cache(maxsize=16)
def _scenario_year1_prices(
    price_key: tuple, factor: float, dso_year: int | None = None
) -> PriceSet:
    """Year-1 prices of a plain request on the volatility-scaled spot series
    (`dso_year`: the DSO tariff sheet, None = the year's own; dso_years.py)."""
    area, token, dso, markup, tax_scenario, year = price_key
    spot, day_starts, _ = _reference_inputs(area, token)
    scaled = scale_intraday(spot.to_numpy(dtype=float), day_starts, factor)
    site = site_from_key(area, dso, markup)  # contract terms (contract.py) or plain markup
    p = build_prices(
        pd.Series(scaled, index=spot.index), site, tax_scenario, year, dso_year=dso_year
    )
    for arr in (p.buy, p.sell, p.spot_component, p.tariff_tax_component):
        _frozen(arr)
    return p


@lru_cache(maxsize=8)
def _scenario_plan_and_context(
    price_key: tuple, factor: float, pv_key, cons_key, strategy_key: tuple, shift: float,
    dso_year: int | None = None,
):
    """B′ plan + dispatch context on the scenario prices shifted by `shift`."""
    prices = _scenario_year1_prices(price_key, factor, dso_year)
    _, day_starts, _ = _reference_inputs(price_key[0], price_key[1])
    pv, load = _pv_load(price_key[1], len(prices.buy), pv_key, cons_key)
    buy = prices.buy if shift == 0.0 else prices.buy + shift
    plan = build_year_plan(buy, pv, load, day_starts, _strategy_from_key(strategy_key))
    return plan, build_dispatch_context(pv, load, plan)


class _ScenarioYears:
    """Per-year prices (and with-PV no-battery cost) of one scenario."""

    def __init__(self, life: LifetimeInputs, factor: float):
        self.life = life
        self.factor = factor
        self.y1 = _scenario_year1_prices(life.price_key, factor)
        self._by_delta: dict[object, tuple[PriceSet, float]] = {}

    def year(self, k: int) -> tuple[object, PriceSet, float]:
        # Flat elafgift/Energinet shift vs year 1, the same expression as
        # LifetimeInputs.year (without computing the middle run's baselines).
        life = self.life
        regime = _regime_key(life, k)
        if isinstance(regime, tuple):
            # dso-years: a later DSO tariff sheet, built for the sheet's year and
            # shifted by the flat change since then (LifetimeInputs._dso_year_delta).
            sheet = regime[0]
            shift = (life._flat(life.start_year + k) - life._flat(sheet)) * life.vat
            delta: object = ("dso", sheet, shift)
            base_prices = _scenario_year1_prices(life._dso_key(sheet), self.factor, sheet)
        else:
            delta = shift = regime * life.vat
            base_prices = self.y1
        if delta not in self._by_delta:
            y1 = base_prices
            prices = y1 if shift == 0.0 else PriceSet(
                buy=y1.buy + shift,
                sell=y1.sell,
                spot_component=y1.spot_component,
                tariff_tax_component=y1.tariff_tax_component + shift,
            )
            self._by_delta[delta] = (prices, baseline_cost(self.life.pv, self.life.load, prices))
        prices, base = self._by_delta[delta]
        return delta, prices, base


MAX_GAP = 4  # longest stretch of interpolated years between two exact ones


def scenario_exact_years(life: LifetimeInputs, years: int, sampling: bool) -> list[int]:
    """0-based exact years: strategy C's (first and last year of each tax
    regime) plus the midpoint of every gap longer than MAX_GAP years, which
    keeps the interpolation error of the lifetime savings well below 0.5 %."""
    exact = exact_years(life, years, sampling)
    out = set(exact)
    for lo, hi in zip(exact[:-1], exact[1:]):
        if hi - lo > MAX_GAP:
            out.add((lo + hi) // 2)
    return sorted(out)


def sampled_lifetime(years: int, exact: list[int], solve, cycles, calendar_rate, cycle_life):
    """Lifetime loop with exact years and linear interpolation in between
    (the scheme of optimal_lifetime.simulate_optimal_lifetime)."""
    aging = AgingPath.start()
    solved: dict[int, YearRun] = {}
    out: list[YearRun] = []
    for k in range(years):
        soh = aging.soh[-1]
        if k in exact:
            if k not in solved:
                solved[k] = solve(k, soh)
            run = solved[k]
        else:
            lo = max(e for e in exact if e < k)
            hi = min(e for e in exact if e > k)
            if hi not in solved:
                # Project the state of health at `hi` with year `lo`'s cycles.
                projected = AgingPath(soh=list(aging.soh), efc=list(aging.efc))
                for _ in range(k, hi):
                    projected.advance(aging.efc[lo], calendar_rate, cycle_life)
                solved[hi] = solve(hi, projected.soh[-1])
            run = _interp_run(solved[lo], solved[hi], (k - lo) / (hi - lo))
        out.append(run)
        aging.advance(cycles(run, soh), calendar_rate, cycle_life)
    return out, aging


def simulate_scenarios(
    request: SimulationRequest, cfg: PriceScenarioConfig, wear_dkk_kwh: float = 0.0
) -> dict[str, LifetimeRaw]:
    """Lifetime runs of A and B′ for the low and high scenarios. B′ plans with
    the main result's wear cost (wear.py), so its rules match the headline."""
    life = LifetimeInputs(request)
    strategies = {
        s.name: s for s in request_strategies(request, None, life.defaults, wear_dkk_kwh)
    }
    horizon = request.battery.lifetime_years
    exact = scenario_exact_years(life, horizon, cfg.lifetime_sampling)
    year_reuse = YearReuse()
    shared_traces: dict[tuple, tuple] = {}  # strategy A: price-independent dispatch
    out: dict[str, LifetimeRaw] = {}
    for sc in (cfg.scenarios[0], cfg.scenarios[2]):
        sy = _ScenarioYears(life, sc.volatility_factor)
        years: dict[str, list[YearRun]] = {}
        aging: dict[str, AgingPath] = {}
        for name in STRATEGIES:
            strategy = strategies[name]

            def solve(k: int, soh: float, name=name, strategy=strategy) -> YearRun:
                delta, prices, base = sy.year(k)
                if name == "self_consumption":
                    _, ctx = life.plan_and_context(strategy, delta, None)
                    key = (name, soh)
                    if key not in shared_traces:
                        battery = life.battery(soh)
                        clipped = year_reuse.clipped(ctx, battery)
                        shared_traces[key] = (dispatch_year(ctx, battery, clipped), battery)
                    trace, battery = shared_traces[key]
                else:
                    if isinstance(delta, tuple):  # dso-years: later DSO tariff sheet
                        _, sheet, shift = delta
                        price_key, dso_year = life._dso_key(sheet), sheet
                    else:
                        price_key, dso_year, shift = life.price_key, None, delta
                    _, ctx = _scenario_plan_and_context(
                        price_key, sc.volatility_factor, life.pv_key, life.cons_key,
                        _strategy_key(strategy), float(shift), dso_year,
                    )
                    battery = life.battery(soh)
                    trace = dispatch_year(ctx, battery, year_reuse.clipped(ctx, battery))
                return account_year(
                    life.pv, life.load, prices, ctx, trace, battery, life.tolerance,
                    baseline_cost_dkk=base,
                )

            years[name], aging[name] = sampled_lifetime(
                horizon,
                exact,
                solve,
                lambda run, soh: life.cycles(run.discharge_kwh, life.battery(soh)),
                life.calendar_rate,
                life.cycle_life,
            )
        out[sc.key] = LifetimeRaw(
            years=years,
            reference_year=life.reference_year,
            start_year=life.start_year,
            no_pv_years=[],
            aging=aging,
        )
    return out


def cached_scenarios(
    request: SimulationRequest, cfg: PriceScenarioConfig, wear_dkk_kwh: float = 0.0
) -> dict[str, LifetimeRaw]:
    """simulate_scenarios, reused across requests with equal physics through
    the lifetime cache (own namespace; low and high as separate entries)."""
    cache = get_lifetime_cache()
    if not is_enabled() or cache.maxsize <= 0:
        return simulate_scenarios(request, cfg, wear_dkk_kwh)
    from .simulate import _reference_token

    base_key = lifetime_key(request, _reference_token(request.site.price_area))
    factors = tuple(s.volatility_factor for s in cfg.scenarios)
    key = f"price_scenarios:{factors}:{cfg.lifetime_sampling}:{wear_dkk_kwh!r}:" + base_key
    computed: dict = {}

    def compute(which: str) -> LifetimeRaw:
        if not computed:
            computed.update(simulate_scenarios(request, cfg, wear_dkk_kwh))
        return computed[which]

    return {
        which: cache.get_or_compute(f"{key}:{which}", lambda which=which: compute(which))
        for which in ("low", "high")
    }


def _figures(years: list[YearRun], request: SimulationRequest) -> ScenarioFigures:
    from .economics import _aggregate, npv, payback_years

    price = request.battery.price_dkk_installed
    horizon = request.battery.lifetime_years
    avg = _aggregate(years).savings_total_dkk / horizon
    return ScenarioFigures(
        year1_savings_dkk=years[0].savings_total_dkk,
        annual_savings_dkk_avg=avg,
        npv_dkk=npv(price, [r.savings_total_dkk for r in years], request.scenario.discount_rate),
        payback_years=payback_years(price, avg, horizon),
    )


def build_price_scenarios(
    request: SimulationRequest,
    a_years: list[YearRun],
    b_headline: list[YearRun],
    wear_dkk_kwh: float = 0.0,
) -> PriceScenarios:
    """The result block: middle from the main run, low/high re-simulated with
    B′ at the main run's wear cost (`wear_dkk_kwh`, wear.py)."""
    from .economics import _blend

    cfg = load_price_scenario_config()
    runs = cached_scenarios(request, cfg, wear_dkk_kwh)
    realism = request.scenario.realism_factor
    scenarios = []
    for sc in cfg.scenarios:
        if sc.key == "middle":
            a, b = a_years, b_headline
        else:
            raw = runs[sc.key]
            a = raw.years["self_consumption"]
            b = [_blend(y, x, realism) for y, x in zip(raw.years["price_optimized"], a)]
        scenarios.append(
            PriceScenario(
                key=sc.key,
                label_da=sc.label_da,
                volatility_factor=sc.volatility_factor,
                description_da=sc.description_da,
                strategies={
                    "self_consumption": _figures(a, request),
                    "price_optimized": _figures(b, request),
                },
            )
        )
    exact = scenario_exact_years(LifetimeInputs(request), request.battery.lifetime_years,
                                 cfg.lifetime_sampling)
    return PriceScenarios(
        scenarios=scenarios, exact_years=[k + 1 for k in exact], note_da=cfg.note_da
    )


def price_scenario_assumption(cfg: PriceScenarioConfig | None = None) -> str:
    """Danish assumption line (appended when the scenarios were computed)."""
    cfg = cfg or load_price_scenario_config()
    low, _, high = cfg.scenarios
    return (
        "Prisscenarier (lav/middel/høj): middel er referenceårets priser. Lav og høj ganger "
        "hver kvarters afvigelse fra døgnets gennemsnitspris med "
        f"{fmt_number(low.volatility_factor, 2)} og {fmt_number(high.volatility_factor, 2)} "
        "(døgnets gennemsnitspris er uændret). Faktorerne bygger på prisudsvingene i "
        "2021–2025; det er forudsætninger, ikke prognoser. Optimal styring (beta) "
        "indgår ikke i scenarierne."
    )
