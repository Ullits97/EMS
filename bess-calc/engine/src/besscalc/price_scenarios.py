"""Price-year scenarios: savings if future day-ahead prices behave like a real
historical year (docs/prisscenarier.md).

A home battery earns from price *differences* within the day, so the
uncertainty that matters most is how future prices will vary. Each scenario
re-runs the request on the day-ahead prices of one historical year (2021-2025,
config/price_scenarios.yaml), mapped onto the reference calendar by weekday and
normalised to the reference year's annual mean price (historic_prices.py): same
price level, the year's own pattern and volatility.

The reference year (2025) is the regular calculation: its figures are copied
from the main result, so headline numbers and goldens are unchanged. Every
other year re-runs strategies A and B′ with the request's own PV, load,
battery, tariffs, taxes and aging (each strategy and year along its own aging
path), B′ planning with the main result's wear cost. Strategy C is not re-run
(it would add about a second per year; the headline is B′). Years marked
`in_range: false` (the 2022 energy crisis) are shown for comparison only and
left out of the low-high range.

Efficiency: everything that does not depend on prices is reused from the
main calculation's caches - PV/load series, strategy A's plan and dispatch
context (A ignores prices, so its dispatch traces are shared by all years),
the per-year tax shifts. Per year only B′'s plan (once per price level), the
dispatch and the vectorised accounting are recomputed. With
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

from .data import _load_yaml
from .historic_prices import history_token, scenario_spot, year_stats
from .degradation import AgingPath
from .engine_options import EngineOptions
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
    year: int
    note_da: str
    in_range: bool  # counts for the low-high range (False: comparison only)


@dataclass(frozen=True)
class PriceScenarioConfig:
    scenarios: tuple[ScenarioDef, ...]  # in display order (ascending years)
    lifetime_sampling: bool
    note_da: str
    method_da: str

    @classmethod
    def from_dict(cls, raw: dict) -> PriceScenarioConfig:
        defs = tuple(
            ScenarioDef(
                year=int(s["year"]),
                note_da=str(s["note_da"]),
                in_range=bool(s.get("in_range", True)),
            )
            for s in raw["scenarios"]
        )
        years = [d.year for d in defs]
        if years != sorted(set(years)):
            raise ValueError("price_scenarios.yaml must list distinct years in ascending order")
        if not any(d.in_range for d in defs):
            raise ValueError("price_scenarios.yaml needs at least one year in the range")
        return cls(
            scenarios=defs,
            lifetime_sampling=bool(raw.get("lifetime_sampling", True)),
            note_da=str(raw.get("note_da", "")),
            method_da=str(raw.get("method_da", "")),
        )


@lru_cache(maxsize=1)
def load_price_scenario_config() -> PriceScenarioConfig:
    return PriceScenarioConfig.from_dict(_load_yaml("price_scenarios.yaml"))


def wants_price_scenarios(request: SimulationRequest, options: EngineOptions | None) -> bool:
    """Opt-in: computed for plain requests with `scenario.price_scenarios: true`."""
    if options is not None:  # advanced mode: installer price knobs, no scenarios
        return False
    return request.scenario.price_scenarios is True


@lru_cache(maxsize=16)
def _scenario_year1_prices(
    price_key: tuple, year: int, hist_token: tuple, dso_year: int | None = None
) -> PriceSet:
    """Year-1 prices of a plain request on the spot prices of price year
    `year` (`dso_year`: the DSO tariff sheet, None = the year's own; dso_years.py)."""
    area, _token, dso, markup, tax_scenario, sim_year = price_key
    spot, _ = scenario_spot(area, year, hist_token)
    site = site_from_key(area, dso, markup)  # contract terms (contract.py) or plain markup
    p = build_prices(spot, site, tax_scenario, sim_year, dso_year=dso_year)
    for arr in (p.buy, p.sell, p.spot_component, p.tariff_tax_component):
        _frozen(arr)
    return p


@lru_cache(maxsize=8)
def _scenario_plan_and_context(
    price_key: tuple, year: int, hist_token: tuple, pv_key, cons_key, strategy_key: tuple,
    shift: float, dso_year: int | None = None,
):
    """B′ plan + dispatch context on the scenario prices shifted by `shift`."""
    prices = _scenario_year1_prices(price_key, year, hist_token, dso_year)
    _, day_starts, _ = _reference_inputs(price_key[0], price_key[1])
    pv, load = _pv_load(price_key[1], len(prices.buy), pv_key, cons_key)
    buy = prices.buy if shift == 0.0 else prices.buy + shift
    plan = build_year_plan(buy, pv, load, day_starts, _strategy_from_key(strategy_key))
    return plan, build_dispatch_context(pv, load, plan)


class _ScenarioYears:
    """Per-year prices (and with-PV no-battery cost) of one scenario."""

    def __init__(self, life: LifetimeInputs, year: int, hist_token: tuple):
        self.life = life
        self.price_year = year
        self.hist_token = hist_token
        self.y1 = _scenario_year1_prices(life.price_key, year, hist_token)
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
            base_prices = _scenario_year1_prices(
                life._dso_key(sheet), self.price_year, self.hist_token, sheet
            )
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


def simulated_years(request: SimulationRequest, cfg: PriceScenarioConfig) -> list[int]:
    """Price years that are re-simulated (all but the reference year)."""
    from .simulate import _reference_token

    area = request.site.price_area
    ref = _reference_inputs(area, _reference_token(area))[2]
    return [d.year for d in cfg.scenarios if d.year != ref]


def simulate_scenarios(
    request: SimulationRequest,
    cfg: PriceScenarioConfig,
    wear_dkk_kwh: float = 0.0,
    years: list[int] | None = None,
) -> dict[int, LifetimeRaw]:
    """Lifetime runs of A and B′ per price year (default: every configured
    year except the reference year). B′ plans with the main result's wear cost
    (wear.py), so its rules match the headline."""
    life = LifetimeInputs(request)
    hist_token = history_token()
    strategies = {
        s.name: s for s in request_strategies(request, None, life.defaults, wear_dkk_kwh)
    }
    horizon = request.battery.lifetime_years
    exact = scenario_exact_years(life, horizon, cfg.lifetime_sampling)
    year_reuse = YearReuse()
    shared_traces: dict[tuple, tuple] = {}  # strategy A: price-independent dispatch
    out: dict[int, LifetimeRaw] = {}
    for price_year in simulated_years(request, cfg) if years is None else years:
        sy = _ScenarioYears(life, price_year, hist_token)
        runs: dict[str, list[YearRun]] = {}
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
                        price_key, price_year, hist_token, life.pv_key, life.cons_key,
                        _strategy_key(strategy), float(shift), dso_year,
                    )
                    battery = life.battery(soh)
                    trace = dispatch_year(ctx, battery, year_reuse.clipped(ctx, battery))
                return account_year(
                    life.pv, life.load, prices, ctx, trace, battery, life.tolerance,
                    baseline_cost_dkk=base,
                )

            runs[name], aging[name] = sampled_lifetime(
                horizon,
                exact,
                solve,
                lambda run, soh: life.cycles(run.discharge_kwh, life.battery(soh)),
                life.calendar_rate,
                life.cycle_life,
            )
        out[price_year] = LifetimeRaw(
            years=runs,
            reference_year=life.reference_year,
            start_year=life.start_year,
            no_pv_years=[],
            aging=aging,
        )
    return out


def cached_scenarios(
    request: SimulationRequest, cfg: PriceScenarioConfig, wear_dkk_kwh: float = 0.0
) -> dict[int, LifetimeRaw]:
    """simulate_scenarios, reused across requests with equal physics through
    the lifetime cache (own namespace; one entry per price year, keyed on the
    history file's identity as well)."""
    cache = get_lifetime_cache()
    if not is_enabled() or cache.maxsize <= 0:
        return simulate_scenarios(request, cfg, wear_dkk_kwh)
    from .simulate import _reference_token

    base_key = lifetime_key(request, _reference_token(request.site.price_area))
    key = (
        f"price_years:{history_token()}:{cfg.lifetime_sampling}:{wear_dkk_kwh!r}:" + base_key
    )
    computed: dict = {}

    def compute(year: int) -> LifetimeRaw:
        if not computed:
            computed.update(simulate_scenarios(request, cfg, wear_dkk_kwh))
        return computed[year]

    return {
        year: cache.get_or_compute(f"{key}:{year}", lambda year=year: compute(year))
        for year in simulated_years(request, cfg)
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
    """The result block: the reference year from the main run, every other
    price year re-simulated with B′ at the main run's wear cost
    (`wear_dkk_kwh`, wear.py)."""
    from .economics import _blend

    cfg = load_price_scenario_config()
    runs = cached_scenarios(request, cfg, wear_dkk_kwh)
    realism = request.scenario.realism_factor
    life = LifetimeInputs(request)
    area, hist_token = request.site.price_area, history_token()
    scenarios = []
    for sc in cfg.scenarios:
        if sc.year == life.reference_year:
            a, b = a_years, b_headline
        else:
            raw = runs[sc.year]
            a = raw.years["self_consumption"]
            b = [_blend(y, x, realism) for y, x in zip(raw.years["price_optimized"], a)]
        stats = scenario_stats(area, sc.year, hist_token)
        scenarios.append(
            PriceScenario(
                key=str(sc.year),
                year=sc.year,
                label_da=str(sc.year),
                description_da=sc.note_da,
                in_range=sc.in_range,
                reference=sc.year == life.reference_year,
                normalisation_factor=stats["normalisation_factor"],
                daily_spread_dkk_kwh=stats["daily_spread"],
                strategies={
                    "self_consumption": _figures(a, request),
                    "price_optimized": _figures(b, request),
                },
            )
        )
    exact = scenario_exact_years(life, request.battery.lifetime_years, cfg.lifetime_sampling)
    return PriceScenarios(
        reference_year=life.reference_year,
        range_years=[d.year for d in cfg.scenarios if d.in_range],
        scenarios=scenarios,
        exact_years=[k + 1 for k in exact],
        note_da=cfg.note_da,
        method_da=cfg.method_da,
    )


@lru_cache(maxsize=32)
def scenario_stats(area: str, year: int, hist_token: tuple) -> dict:
    """historic_prices.year_stats, memoised per data identity."""
    return year_stats(area, year, hist_token)


def price_scenario_assumption(cfg: PriceScenarioConfig | None = None) -> str:
    """Danish assumption line (appended when the scenarios were computed)."""
    cfg = cfg or load_price_scenario_config()
    in_range = [str(d.year) for d in cfg.scenarios if d.in_range]
    outside = [str(d.year) for d in cfg.scenarios if not d.in_range]
    line = (
        "Prisscenarier: besparelsen er også regnet med de faktiske day-ahead-priser fra "
        f"{', '.join(in_range[:-1])} og {in_range[-1]} (spændet lav–høj)"
    )
    if outside:
        line += f" og {', '.join(outside)} (kun til sammenligning)"
    return line + (
        ". Hvert år er lagt på referenceårets kalender (ugedag mod ugedag) og ganget op eller "
        "ned til referenceårets gennemsnitspris, så kun prismønstret er forskelligt; det er "
        "forudsætninger, ikke prognoser. Optimal styring (beta) indgår ikke i scenarierne."
    )
