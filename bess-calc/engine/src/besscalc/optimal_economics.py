"""Opt-in strategy C ("optimal") on top of the standard A/B pipeline.

``run_simulation_optimal`` runs the unchanged ``economics.run_simulation`` (so
A/B figures are bit-identical to the default path) and adds:

* ``strategies["optimal"]`` — C-realistic (daily MPC at 13:00 with forecast
  PV/load, settled on actuals). Headline = A + realism_C * (C_real - A),
  upper bound = C_real unscaled, mirroring how B is presented.
* an ``OptimalDispatchReport`` with the perfect-foresight reference (year 1),
  the share of the perfect-foresight gain that C-realistic captures, cycles
  and runtime.

Lifetime: C is solved exactly for the first and last year of each tax regime
(years whose buy prices differ only by capacity fade) and linearly
interpolated in between; with one regime that is 2 exact years, with the
`low_2026_27` scenario 4.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

from pydantic import BaseModel, Field

from .components.battery import Battery
from .components.consumption import consumption_series
from .components.pv import pv_generation
from . import economics
from .data import STEP_HOURS, _load_yaml, load_defaults, load_spot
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
from .economics import _blend, _strategy_economics, run_simulation
from .models import SimulationRequest, SimulationResult
from .prices import PriceSet, build_prices, elafgift_for_year, vat_factor
from .simulate import YearRun, baseline_cost, simulate_lifetime


class OptimalDispatchReport(BaseModel):
    """Diagnostics for strategy C (returned next to the result when requested)."""

    label_da: str = LABEL_DA
    realism_factor: float
    wear_cost_dkk_kwh: float
    year1_savings_realistic_dkk: float = Field(description="C-realistic, unscaled, year 1")
    year1_savings_perfect_dkk: float = Field(description="Perfect-foresight reference, year 1")
    year1_savings_self_consumption_dkk: float = Field(description="Strategy A, year 1")
    year1_savings_price_optimized_dkk: float = Field(description="Strategy B unscaled, year 1")
    foresight_capture: float | None = Field(
        description="(C_real - A) / (C_perfect - A), year 1; None if no gain is possible"
    )
    cycles_year1: dict[str, float] = Field(description="Full equivalent cycles in year 1")
    grid_charge_kwh_year1: float
    exact_years: list[int] = Field(description="Lifetime years (1-based) solved exactly")
    runtime_ms: float


@dataclass
class OptimalLifetime:
    real_years: list[YearRun]
    perfect_year1: YearRun
    grid_charge_year1: float
    exact_years: list[int]


def load_optimal_config(overrides: dict | None = None) -> OptimalConfig:
    cfg = dict(_load_yaml("optimal_dispatch.yaml") or {})
    cfg.update(overrides or {})
    return OptimalConfig.from_dict(cfg)


def _interp_run(a: YearRun, b: YearRun, w: float) -> YearRun:
    def mix(x: float, y: float) -> float:
        return x + w * (y - x)

    return YearRun(
        **{
            f: mix(getattr(a, f), getattr(b, f))
            for f in (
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
        }
    )


def simulate_optimal_lifetime(request: SimulationRequest, cfg: OptimalConfig) -> OptimalLifetime:
    defaults = load_defaults()
    tolerance = float(defaults["energy_balance_tolerance_kwh"])
    start_year = int(defaults["start_year"])

    spot = load_spot(request.site.price_area)
    index = spot.index
    n = len(index)
    pv = pv_generation(request.pv, n)
    load = consumption_series(request.consumption, n)
    pv_fc = pv_forecast(pv, cfg)
    load_fc = load_forecast(load, cfg.load_forecast_days)

    vat = vat_factor()
    y1 = build_prices(spot, request.site, request.scenario.tax_scenario, start_year)
    el_y1 = elafgift_for_year(request.scenario.tax_scenario, start_year)
    deg_rate = request.battery.calendar_degradation_pct_yr / 100.0
    N = request.battery.lifetime_years

    deltas = [
        (elafgift_for_year(request.scenario.tax_scenario, start_year + k) - el_y1) * vat
        for k in range(N)
    ]
    if cfg.lifetime_sampling:
        exact: set[int] = set()
        k = 0
        while k < N:
            j = k
            while j + 1 < N and deltas[j + 1] == deltas[k]:
                j += 1
            exact.update({k, j})
            k = j + 1
    else:
        exact = set(range(N))

    def prices_for(k: int) -> PriceSet:
        d = deltas[k]
        if d == 0.0:
            return y1
        return PriceSet(
            buy=y1.buy + d,
            sell=y1.sell,
            spot_component=y1.spot_component,
            tariff_tax_component=y1.tariff_tax_component + d,
        )

    def battery_for(k: int) -> Battery:
        return Battery(request.battery, max(1.0 - deg_rate * k, 0.05), STEP_HOURS)

    runs: dict[int, YearRun] = {}
    grid_y1 = 0.0
    for k in sorted(exact):
        prices = prices_for(k)
        bat = battery_for(k)
        tg = rolling_targets(
            index, prices.buy, prices.sell, pv_fc, load_fc, BatteryParams.from_battery(bat), cfg
        )
        run, grid = settle_year(
            pv, load, prices, tg, bat, tolerance, baseline_cost(pv, load, prices)
        )
        runs[k] = run
        if k == 0:
            grid_y1 = grid

    # Perfect-foresight reference (year 1): actual PV/load, longer look-ahead.
    bat = battery_for(0)
    tg = rolling_targets(
        index,
        y1.buy,
        y1.sell,
        pv,
        load,
        BatteryParams.from_battery(bat),
        cfg,
        extra_days=cfg.perfect_extra_days,
    )
    perfect, _ = settle_year(pv, load, y1, tg, bat, tolerance, baseline_cost(pv, load, y1))

    real_years: list[YearRun] = []
    ks = sorted(exact)
    for k in range(N):
        if k in runs:
            real_years.append(runs[k])
            continue
        lo = max(e for e in ks if e < k)
        hi = min(e for e in ks if e > k)
        real_years.append(_interp_run(runs[lo], runs[hi], (k - lo) / (hi - lo)))
    return OptimalLifetime(real_years, perfect, grid_y1, [k + 1 for k in ks])


def optimal_assumptions(
    cfg: OptimalConfig, report: OptimalDispatchReport, lifetime_years: int
) -> list[str]:
    """Danish assumption lines for strategy C (appended to assumptions[])."""

    def kr(x: float) -> str:
        return f"{x:,.0f}".replace(",", ".")

    lines = [
        f"{LABEL_DA}: batteriet planlægges med matematisk optimering (dynamisk programmering) "
        f"hver dag kl. {cfg.decision_hour}, når næste døgns spotpriser offentliggøres "
        "(planlægningshorisont 11–35 timer). Kendte tariffer, afgifter og moms indgår; "
        "batteriet eksporterer fortsat ikke til nettet.",
        f"{LABEL_DA} bygger på prognoser: solcelleproduktion med vejrprognosefejl "
        f"(ca. ±{cfg.pv_forecast_sigma_day * 100:.0f} % pr. døgn) og forbrug ud fra de seneste "
        f"{cfg.load_forecast_days} dages mønster. I drift følger batteriet det faktiske forbrug.",
        f"{LABEL_DA} medregner en slidomkostning på {cfg.wear_cost_dkk_kwh:.2f} kr. pr. kWh "
        "afladet, så batteriet ikke cykles for ubetydelige prisforskelle.",
        f"Gevinsten ved {LABEL_DA.lower()} er skaleret med realismefaktor "
        f"{cfg.realism_factor:.2f} (styringsudfald, større prognosefejl m.m.); intervallet viser "
        "både skaleret og uskaleret værdi. Med perfekt forudsigelse ville besparelsen i år 1 "
        f"teoretisk være {kr(report.year1_savings_perfect_dkk)} kr.",
    ]
    if len(report.exact_years) < lifetime_years:
        lines.append(
            f"{LABEL_DA} er beregnet præcist for år "
            + ", ".join(str(y) for y in report.exact_years)
            + "; øvrige år er interpoleret lineært."
        )
    return lines


def run_simulation_optimal(
    request: SimulationRequest, overrides: dict | None = None
) -> tuple[SimulationResult, OptimalDispatchReport]:
    """A/B result (unchanged) plus strategy C and its diagnostics report."""
    t0 = time.perf_counter()
    cfg = load_optimal_config(overrides)
    raw = simulate_lifetime(request)
    # Reuse the A/B lifetime run: `build_result(request, raw)` where the
    # pipeline offers it (combined branches), else the run_simulation hook.
    build = getattr(economics, "build_result", None)
    result = build(request, raw) if build else run_simulation(request, raw)
    a_years = raw.years["self_consumption"]
    b_years = raw.years["price_optimized"]
    opt = simulate_optimal_lifetime(request, cfg)
    headline = [_blend(c, a, cfg.realism_factor) for c, a in zip(opt.real_years, a_years)]
    result.strategies[NAME] = _strategy_economics(NAME, LABEL_DA, headline, opt.real_years, request)

    usable = request.battery.capacity_kwh * request.battery.depth_of_discharge
    a1, b1, c1, p1 = a_years[0], b_years[0], opt.real_years[0], opt.perfect_year1
    gain_perfect = p1.savings_total_dkk - a1.savings_total_dkk
    capture = (
        (c1.savings_total_dkk - a1.savings_total_dkk) / gain_perfect if gain_perfect > 1.0 else None
    )
    report = OptimalDispatchReport(
        realism_factor=cfg.realism_factor,
        wear_cost_dkk_kwh=cfg.wear_cost_dkk_kwh,
        year1_savings_realistic_dkk=c1.savings_total_dkk,
        year1_savings_perfect_dkk=p1.savings_total_dkk,
        year1_savings_self_consumption_dkk=a1.savings_total_dkk,
        year1_savings_price_optimized_dkk=b1.savings_total_dkk,
        foresight_capture=capture,
        cycles_year1={
            "self_consumption": a1.discharge_kwh / usable,
            "price_optimized": b1.discharge_kwh / usable,
            "optimal": c1.discharge_kwh / usable,
            "optimal_perfect": p1.discharge_kwh / usable,
        },
        grid_charge_kwh_year1=opt.grid_charge_year1,
        exact_years=opt.exact_years,
        runtime_ms=0.0,
    )
    result.assumptions.extend(optimal_assumptions(cfg, report, request.battery.lifetime_years))
    report.runtime_ms = (time.perf_counter() - t0) * 1000.0
    return result, report
