"""Opt-in strategy C ("optimal") on top of the standard A/B pipeline.

``run_simulation_optimal`` returns the standard result (A/B figures identical
to ``economics.run_simulation``) plus

* ``strategies["optimal"]`` — C-realistic (daily MPC at 13:00 with forecast
  PV/load, settled on actuals). Headline = A + realism_C * (C_real - A),
  upper bound = C_real unscaled, mirroring how B is presented.
* ``optimal_dispatch`` — an ``OptimalDispatchReport`` with the
  perfect-foresight reference (year 1), the share of the perfect-foresight
  gain that C-realistic captures, cycles and runtime.

C runs on the engine's own inputs and physics: the same ``LifetimeContext``
(prices incl. escalation, PV, household load incl. meter data / advanced
overrides), the same ``Battery`` (SoC window, efficiencies, power caps), the
same booking (``simulate.account_year``) and the same calendar + cycle aging
(``degradation.AgingPath``, its own path like A and B).

Lifetime: C is solved exactly for the first and last year of each tax regime
(years whose buy prices differ only by a flat elafgift/Energinet shift) and linearly
interpolated in between; with one regime that is 2 exact years, with the
``low_2026_27`` scenario 4. Because aging is sequential, the far end of an
interpolated stretch is solved at a projected state of health (the near end's
cycles repeated); every year still advances the aging path with its own
(interpolated) throughput.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

from .advanced import advanced_requested, resolve
from .data import STEP_HOURS, _load_yaml
from .degradation import AgingPath
from .dispatch.optimal import (
    LABEL_DA,
    NAME,
    BatteryParams,
    OptimalConfig,
    load_forecast,
    pv_forecast,
    rolling_targets,
    settle_year,
)
from .components.battery import Battery
from .economics import _blend, _strategy_economics, build_result, run_simulation
from .models import OptimalDispatchReport, SimulationRequest, SimulationResult
from .simulate import LifetimeContext, LifetimeRaw, YearRun, retired_year, simulate_lifetime
from .texts import DEFAULT_LANGUAGE, format_number, normalize_language, text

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


@dataclass
class OptimalLifetime:
    real_years: list[YearRun]
    perfect_year1: YearRun
    grid_charge_year1: float
    exact_years: list[int]
    aging: AgingPath


def load_optimal_config(overrides: dict | None = None) -> OptimalConfig:
    cfg = dict(_load_yaml("optimal_dispatch.yaml") or {})
    cfg.update(overrides or {})
    return OptimalConfig.from_dict(cfg)


def _interp_run(a: YearRun, b: YearRun, w: float) -> YearRun:
    return YearRun(**{f: getattr(a, f) + w * (getattr(b, f) - getattr(a, f)) for f in _YEAR_FIELDS})


def _exact_years(life: LifetimeContext, years: int, sampling: bool) -> list[int]:
    """0-based years solved exactly: first and last of each elafgift/Energinet regime."""
    if not sampling:
        return list(range(years))
    deltas = [life.flat_rates(k) for k in range(years)]
    exact: set[int] = set()
    k = 0
    while k < years:
        j = k
        while j + 1 < years and deltas[j + 1] == deltas[k]:
            j += 1
        exact.update({k, j})
        k = j + 1
    return sorted(exact)


def simulate_optimal_lifetime(request: SimulationRequest, cfg: OptimalConfig) -> OptimalLifetime:
    life = LifetimeContext(request)
    index = life.spot.index
    pv, load = life.pv, life.load
    pv_fc = pv_forecast(pv, cfg)
    load_fc = load_forecast(load, cfg.load_forecast_days)
    years = request.battery.lifetime_years
    eol = request.battery.end_of_life_soh  # advanced-mode hook (None: never retired)

    def solve(k: int, soh: float, extra_days: int = 0, actual: bool = False):
        price_id = life.price_id(k)
        prices = life.prices(k)
        _, base_cost = life._costs(price_id, prices)
        if eol is not None and soh < eol:
            return retired_year(base_cost), 0.0
        battery = Battery(request.battery, soh, STEP_HOURS)
        targets = rolling_targets(
            index,
            prices.buy,
            prices.sell,
            pv if actual else pv_fc,
            load if actual else load_fc,
            BatteryParams.from_battery(battery),
            cfg,
            extra_days=extra_days,
        )
        return settle_year(pv, load, prices, targets, battery, life.tolerance, base_cost)

    exact = _exact_years(life, years, cfg.lifetime_sampling)
    aging = AgingPath.start()
    solved: dict[int, YearRun] = {}
    real_years: list[YearRun] = []
    grid_y1 = 0.0
    for k in range(years):
        soh = aging.soh[-1]
        if k in exact:
            if k not in solved:
                solved[k], grid = solve(k, soh)
                if k == 0:
                    grid_y1 = grid
            run = solved[k]
        else:
            lo = max(e for e in exact if e < k)
            hi = min(e for e in exact if e > k)
            if hi not in solved:
                # Project the state of health at `hi` with year `lo`'s cycles.
                projected = AgingPath(soh=list(aging.soh), efc=list(aging.efc))
                lo_efc = aging.efc[lo]
                for _ in range(k, hi):
                    projected.advance(lo_efc, life.calendar_rate, life.cycle_life)
                solved[hi], _ = solve(hi, projected.soh[-1])
            run = _interp_run(solved[lo], solved[hi], (k - lo) / (hi - lo))
        real_years.append(run)
        aging.advance(life.cycles(run, soh), life.calendar_rate, life.cycle_life)

    # Perfect-foresight reference (year 1): actual PV/load, longer look-ahead.
    perfect, _ = solve(0, 1.0, extra_days=cfg.perfect_extra_days, actual=True)
    return OptimalLifetime(real_years, perfect, grid_y1, [k + 1 for k in exact], aging)


def optimal_assumptions(
    cfg: OptimalConfig,
    report: OptimalDispatchReport,
    lifetime_years: int,
    language: str = DEFAULT_LANGUAGE,
) -> list[str]:
    """Assumption lines for strategy C (appended to assumptions[])."""
    lang = normalize_language(language)
    label = text(lang, "strategy_optimal")
    lines = [
        text(lang, "optimal_plan", label=label, hour=cfg.decision_hour),
        text(
            lang,
            "optimal_forecast",
            label=label,
            sigma_pct=format_number(lang, cfg.pv_forecast_sigma_day * 100),
            days=cfg.load_forecast_days,
        ),
        text(lang, "optimal_wear", label=label, wear=format_number(lang, cfg.wear_cost_dkk_kwh, 2)),
        text(
            lang,
            "optimal_realism",
            label_lower=label[0].lower() + label[1:],
            factor=format_number(lang, cfg.realism_factor, 2),
            perfect=format_number(lang, report.year1_savings_perfect_dkk),
        ),
    ]
    if len(report.exact_years) < lifetime_years:
        lines.append(
            text(
                lang,
                "optimal_sampled",
                label=label,
                years=", ".join(str(y) for y in report.exact_years),
            )
        )
    return lines


def _base_request(request: SimulationRequest) -> SimulationRequest:
    """The request A/B are simulated with: advanced overrides applied, grid
    services off (C runs on the household battery as quoted)."""
    effective = resolve(request) if advanced_requested(request) else request
    if effective.grid_services is not None:
        effective = effective.model_copy(update={"grid_services": None})
    return effective


def add_optimal(
    request: SimulationRequest,
    result: SimulationResult,
    language: str = DEFAULT_LANGUAGE,
    raw: LifetimeRaw | None = None,
    overrides: dict | None = None,
) -> SimulationResult:
    """`result` (the standard A/B result for `request`) plus strategy C and its
    report. `raw` is the A/B lifetime run of the effective request, if known."""
    t0 = time.perf_counter()
    cfg = load_optimal_config(overrides)
    base = _base_request(request)
    raw = raw if raw is not None else simulate_lifetime(base)
    a_years = raw.years["self_consumption"]
    b_years = raw.years["price_optimized"]
    opt = simulate_optimal_lifetime(base, cfg)
    headline = [_blend(c, a, cfg.realism_factor) for c, a in zip(opt.real_years, a_years)]
    c_econ = _strategy_economics(NAME, LABEL_DA, headline, opt.real_years, base, opt.aging)

    a1, b1, c1, p1 = a_years[0], b_years[0], opt.real_years[0], opt.perfect_year1
    gain_perfect = p1.savings_total_dkk - a1.savings_total_dkk
    capture = (
        (c1.savings_total_dkk - a1.savings_total_dkk) / gain_perfect if gain_perfect > 1.0 else None
    )
    life = LifetimeContext(base)
    report = OptimalDispatchReport(
        realism_factor=cfg.realism_factor,
        wear_cost_dkk_kwh=cfg.wear_cost_dkk_kwh,
        year1_savings_realistic_dkk=c1.savings_total_dkk,
        year1_savings_perfect_dkk=p1.savings_total_dkk,
        year1_savings_self_consumption_dkk=a1.savings_total_dkk,
        year1_savings_price_optimized_dkk=b1.savings_total_dkk,
        foresight_capture=capture,
        cycles_year1={
            "self_consumption": raw.aging["self_consumption"].efc[0],
            "price_optimized": raw.aging["price_optimized"].efc[0],
            "optimal": opt.aging.efc[0],
            "optimal_perfect": life.cycles(p1, 1.0),
        },
        grid_charge_kwh_year1=opt.grid_charge_year1,
        exact_years=opt.exact_years,
        runtime_ms=0.0,
    )
    lines = optimal_assumptions(cfg, report, base.battery.lifetime_years, language)
    report.runtime_ms = (time.perf_counter() - t0) * 1000.0
    return result.model_copy(
        update={
            "strategies": {**result.strategies, NAME: c_econ},
            "assumptions": [*result.assumptions, *lines],
            "optimal_dispatch": report,
        }
    )


def run_simulation_optimal(
    request: SimulationRequest,
    language: str = DEFAULT_LANGUAGE,
    overrides: dict | None = None,
) -> SimulationResult:
    """Standard result (A/B unchanged) plus strategy C and its report."""
    base = _base_request(request)
    raw = simulate_lifetime(base)
    if base is request:  # plain request: run_simulation == build_result(simulate_lifetime)
        result = build_result(request, raw, language)
    else:  # advanced / grid-services wrappers apply to A/B as on the default path
        result = run_simulation(request, language)
    return add_optimal(request, result, language, raw=raw, overrides=overrides)
