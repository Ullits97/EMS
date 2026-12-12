"""Savings decomposition, realism scaling, payback interval and NPV (SPEC §7.3).

The decomposition (self-consumption / arbitrage / tariff avoidance) is
accumulated exactly in the simulation loop and sums to the total savings by
construction; a dedicated test pins this to within 1 DKK/yr.

Strategy-B′ gains *relative to A* are scaled by the realism factor to produce
the headline figure; the unscaled run is the other end of the interval (the
optimal strategy C likewise, with its own factor from optimal_dispatch.yaml).
With cycle aging the unscaled (more cycling) run can lose more capacity than
it gains, so interval endpoints are ordered (low = smaller of the two) rather
than assuming the unscaled run is always the upper bound.
"""

from __future__ import annotations

import logging

from .data import load_reference_meta, load_tariffs, load_taxes
from .degradation import EOL_SOH, SOH_FLOOR, AgingPath, end_of_life_year
from .engine_options import EngineOptions  # advanced-mode hook
from .dso_years import assumption_da as dso_assumption_da  # dso-years hook
from .dso_years import year_table as dso_year_table
from .contract import contract_assumptions  # electricity-contract hook
from .prices import elafgift_for_year, vat_factor
from .models import (
    DegradationSummary,
    OptimalDispatchInfo,
    PackageEconomics,
    PVEconomics,
    SavingsBreakdown,
    SimulationRequest,
    SimulationResult,
    StrategyEconomics,
)
from .format_da import (
    CONSUMPTION_PROFILE_DA,
    ORIENTATION_DA,
    TAX_SCENARIO_DA,
    consumption_profile_note_da,
    fmt_number,
    fmt_percent,
    label_da,
    spot_source_da,
)
from .pv_ownership import EXISTING_PV_ASSUMPTION_DA, pv_is_existing
from .custom_load import echo_request, patch_assumptions  # eloverblik hook
from .reuse import cached_lifetime, cached_optimal  # faster-sizing hook
from .simulate import LifetimeRaw, YearRun, make_strategies
from .wear import simulate_with_wear  # wear-cost hook
from .wear_report import optimal_wear, wear_assumptions, wear_info  # wear-cost hook
from .dispatch.optimal import LABEL_DA as OPTIMAL_LABEL_DA  # optimal-dispatch hook
from .dispatch.optimal import NAME as OPTIMAL_NAME
from .optimal_lifetime import load_optimal_config, simulate_optimal_lifetime, wants_optimal
from .co2 import co2_summary  # co2 hook
from .price_scenarios import (  # price-scenarios hook
    build_price_scenarios,
    price_scenario_assumption,
    wants_price_scenarios,
)


def _breakdown(run: YearRun) -> SavingsBreakdown:
    return SavingsBreakdown(
        savings_self_consumption_dkk=run.savings_self_consumption_dkk,
        savings_arbitrage_dkk=run.savings_arbitrage_dkk,
        savings_tariff_avoidance_dkk=run.savings_tariff_avoidance_dkk,
        savings_total_dkk=run.savings_total_dkk,
        baseline_cost_dkk=run.baseline_cost_dkk,
        cost_with_battery_dkk=run.cost_dkk,
    )


def _blend(b_run: YearRun, a_run: YearRun, realism: float) -> YearRun:
    """Headline strategy-B year: A + realism * (B - A), component-wise.

    Linear blending preserves the sum-to-total property exactly.
    """

    def mix(b: float, a: float) -> float:
        return a + realism * (b - a)

    return YearRun(
        cost_dkk=mix(b_run.cost_dkk, a_run.cost_dkk),
        baseline_cost_dkk=b_run.baseline_cost_dkk,  # baseline has no battery: identical
        savings_self_consumption_dkk=mix(
            b_run.savings_self_consumption_dkk, a_run.savings_self_consumption_dkk
        ),
        savings_arbitrage_dkk=mix(b_run.savings_arbitrage_dkk, a_run.savings_arbitrage_dkk),
        savings_tariff_avoidance_dkk=mix(
            b_run.savings_tariff_avoidance_dkk, a_run.savings_tariff_avoidance_dkk
        ),
        import_kwh=mix(b_run.import_kwh, a_run.import_kwh),
        export_kwh=mix(b_run.export_kwh, a_run.export_kwh),
        charge_kwh=mix(b_run.charge_kwh, a_run.charge_kwh),
        discharge_kwh=mix(b_run.discharge_kwh, a_run.discharge_kwh),
        losses_kwh=mix(b_run.losses_kwh, a_run.losses_kwh),
    )


def _aggregate(runs: list[YearRun]) -> YearRun:
    return YearRun(
        cost_dkk=sum(r.cost_dkk for r in runs),
        baseline_cost_dkk=sum(r.baseline_cost_dkk for r in runs),
        savings_self_consumption_dkk=sum(r.savings_self_consumption_dkk for r in runs),
        savings_arbitrage_dkk=sum(r.savings_arbitrage_dkk for r in runs),
        savings_tariff_avoidance_dkk=sum(r.savings_tariff_avoidance_dkk for r in runs),
        import_kwh=sum(r.import_kwh for r in runs),
        export_kwh=sum(r.export_kwh for r in runs),
        charge_kwh=sum(r.charge_kwh for r in runs),
        discharge_kwh=sum(r.discharge_kwh for r in runs),
        losses_kwh=sum(r.losses_kwh for r in runs),
    )


def payback_years(price_dkk: float, avg_annual_savings: float, horizon: int) -> float | None:
    """Simple payback from lifetime-average savings; None if not reached in horizon."""
    if avg_annual_savings <= 0:
        return None
    years = price_dkk / avg_annual_savings
    return round(years, 1) if years <= horizon else None


def npv(price_dkk: float, annual_savings: list[float], rate: float) -> float:
    return -price_dkk + sum(s / (1.0 + rate) ** (y + 1) for y, s in enumerate(annual_savings))


def degradation_summary(path: AgingPath, cycle_life: int) -> DegradationSummary:
    eol_year = end_of_life_year(path.soh, EOL_SOH)
    total_efc = sum(path.efc)
    return DegradationSummary(
        soh_by_year_pct=[round(v * 100.0, 3) for v in path.soh[:-1]],
        soh_end_of_life_pct=path.soh[-1] * 100.0,
        equivalent_full_cycles_year1=path.efc[0],
        equivalent_full_cycles_avg=total_efc / len(path.efc),
        equivalent_full_cycles_total=total_efc,
        cycle_life_used_pct=total_efc / cycle_life * 100.0,
        capacity_loss_calendar_pct=path.calendar_loss * 100.0,
        capacity_loss_cycle_pct=path.cycle_loss * 100.0,
        end_of_life_threshold_pct=EOL_SOH * 100.0,
        end_of_life_year=eol_year,
        reaches_end_of_life=eol_year is not None,
    )


def _strategy_economics(
    name: str,
    label_da: str,
    headline_years: list[YearRun],
    upper_years: list[YearRun],
    request: SimulationRequest,
    aging: AgingPath,
) -> StrategyEconomics:
    price = request.battery.price_dkk_installed
    horizon = request.battery.lifetime_years
    rate = request.scenario.discount_rate

    lifetime_headline = _aggregate(headline_years)
    lifetime_upper = _aggregate(upper_years)
    avg_low, avg_high = sorted(
        (lifetime_headline.savings_total_dkk / horizon, lifetime_upper.savings_total_dkk / horizon)
    )
    npv_low, npv_high = sorted(
        (
            npv(price, [r.savings_total_dkk for r in headline_years], rate),
            npv(price, [r.savings_total_dkk for r in upper_years], rate),
        )
    )

    return StrategyEconomics(
        strategy=name,
        label_da=label_da,
        year1=_breakdown(headline_years[0]),
        year1_upper=_breakdown(upper_years[0]),
        lifetime=_breakdown(lifetime_headline),
        lifetime_upper=_breakdown(lifetime_upper),
        annual_savings_dkk_low=avg_low,
        annual_savings_dkk_high=avg_high,
        payback_years_low=payback_years(price, avg_high, horizon),
        payback_years_high=payback_years(price, avg_low, horizon),
        npv_dkk=npv_low,
        npv_dkk_high=npv_high,
        degradation=degradation_summary(aging, request.battery.cycle_life),
    )


def _pv_economics(request: SimulationRequest, raw: LifetimeRaw) -> PVEconomics | None:
    """Standalone PV-only business case vs. no system at all (no battery)."""
    if request.pv is None or request.pv.price_dkk_installed is None:
        return None
    if pv_is_existing(request):  # existing-solar: PV cost is sunk
        return None
    horizon = request.battery.lifetime_years
    rate = request.scenario.discount_rate
    price = request.pv.price_dkk_installed

    any_strategy_years = next(iter(raw.years.values()))
    cost_with_pv = [y.baseline_cost_dkk for y in any_strategy_years]
    cost_without_pv = raw.no_pv_years
    annual_savings = [wo - w for wo, w in zip(cost_without_pv, cost_with_pv)]
    avg_savings = sum(annual_savings) / horizon

    return PVEconomics(
        price_dkk_installed=price,
        cost_without_pv_dkk_year1=cost_without_pv[0],
        cost_with_pv_only_dkk_year1=cost_with_pv[0],
        savings_dkk_year1=annual_savings[0],
        savings_dkk_avg=avg_savings,
        payback_years=payback_years(price, avg_savings, horizon),
        npv_dkk=npv(price, annual_savings, rate),
    )


def _package_economics(
    request: SimulationRequest,
    raw: LifetimeRaw,
    b_headline: list[YearRun],
    b_years: list[YearRun],
) -> PackageEconomics | None:
    """Combined PV+battery investment vs. no system at all. Interval, because
    it includes the battery's dispatch strategy (price_optimized)."""
    if request.pv is None or request.pv.price_dkk_installed is None:
        return None
    if pv_is_existing(request):  # existing-solar: no PV+battery package
        return None
    horizon = request.battery.lifetime_years
    rate = request.scenario.discount_rate
    total_price = request.battery.price_dkk_installed + request.pv.price_dkk_installed

    savings_headline = [no - b.cost_dkk for no, b in zip(raw.no_pv_years, b_headline)]
    savings_upper = [no - b.cost_dkk for no, b in zip(raw.no_pv_years, b_years)]
    avg_low, avg_high = sorted((sum(savings_headline) / horizon, sum(savings_upper) / horizon))
    npv_low, npv_high = sorted(
        (npv(total_price, savings_headline, rate), npv(total_price, savings_upper, rate))
    )

    return PackageEconomics(
        price_dkk_installed=total_price,
        annual_savings_dkk_low=avg_low,
        annual_savings_dkk_high=avg_high,
        payback_years_low=payback_years(total_price, avg_high, horizon),
        payback_years_high=payback_years(total_price, avg_low, horizon),
        npv_dkk=npv_low,
        npv_dkk_high=npv_high,
    )


_STRATEGY_SHORT_DA = {
    "self_consumption": "Standardstyring",
    "price_optimized": "Prisoptimeret styring",
    "optimal": "Optimal styring (beta)",
}


def degradation_assumptions(request: SimulationRequest, aging: dict[str, AgingPath]) -> list[str]:
    """Danish lines on the aging model and each strategy's cycles/remaining capacity."""
    bat = request.battery
    horizon = bat.lifetime_years
    per_100 = (1.0 - EOL_SOH) / bat.cycle_life * 100.0 * 100.0
    lines = [
        f"Batteridegradering: kalenderaldring {fmt_percent(bat.calendar_degradation_pct_yr, 1)}"
        f"/år plus cyklusaldring, hvor {fmt_number(bat.cycle_life)} fulde ækvivalente cyklusser "
        f"koster 20 % af kapaciteten ({fmt_number(per_100, 2)} %-point pr. 100 cyklusser). "
        "Hvert år simuleres med kapaciteten efter forrige års aldring, og hver styring ældes "
        "efter sit eget antal cyklusser (afladet energi / brugbar kapacitet). Lineær model "
        f"uden knæk; kapaciteten holdes på mindst {fmt_percent(SOH_FLOOR * 100)}, og batteriet "
        "antages ikke udskiftet i perioden."
    ]
    for name, label in _STRATEGY_SHORT_DA.items():
        path = aging.get(name)
        if path is None or not path.efc:
            continue
        avg = sum(path.efc) / len(path.efc)
        eol = end_of_life_year(path.soh, EOL_SOH)
        eol_txt = (
            f"når {fmt_percent(EOL_SOH * 100)} i år {eol}"
            if eol is not None
            else f"når ikke {fmt_percent(EOL_SOH * 100)} inden for {horizon} år"
        )
        lines.append(
            f"{label}: ca. {fmt_number(path.efc[0])} cyklusser i år 1 og {fmt_number(avg)} i snit "
            f"pr. år; restkapacitet efter {horizon} år {fmt_percent(path.soh[-1] * 100, 1)} "
            f"({eol_txt})."
        )
    return lines


def optimal_assumptions(cfg, reason: str, wear: float) -> list[str]:
    """Danish lines describing strategy C (appended when it was computed)."""
    why = (
        "beregnes automatisk, fordi der er solceller"
        if reason == "pv"
        else "er beregnet efter ønske"
    )
    return [
        f"Optimal styring (beta) {why}: hver dag kl. {cfg.decision_hour} – når næste døgns "
        "elpriser kendes – planlægges batteriet optimalt frem til midnat næste døgn ud fra "
        "prognoser, og planen følges mod det faktiske forbrug og den faktiske solcelleproduktion.",
        "Optimal styring (beta): solcelleprognosen har tilfældige fejl (ca. "
        f"{fmt_percent(cfg.pv_forecast_sigma_day * 100)} pr. dag og "
        f"{fmt_percent(cfg.pv_forecast_sigma_hour * 100)} pr. time), forbrugsprognosen er "
        f"gennemsnittet af samme tidspunkt 2–{1 + cfg.load_forecast_days} dage før; slid "
        f"prissættes med {fmt_number(wear, 2)} kr./kWh i planlægningen (se slid); "
        f"gevinsten er skaleret med realismefaktor {fmt_number(cfg.realism_factor, 2)}.",
    ]


_SYNTHETIC_LOGGED = False


def build_assumptions(
    request: SimulationRequest, raw: LifetimeRaw, aging: dict[str, AgingPath] | None = None
) -> list[str]:
    """Machine-generated assumption list (Danish), SPEC §10 item 3."""
    meta = load_reference_meta()
    tariff_meta = load_tariffs().get("meta", {})
    taxes = load_taxes()
    dso_name = load_tariffs()["dsos"][request.site.dso].get("display_name", request.site.dso)

    source = spot_source_da(meta)
    if meta.get("synthetic"):
        # Operator hint goes to the log (once); homeowners get a plain Danish note.
        global _SYNTHETIC_LOGGED
        if not _SYNTHETIC_LOGGED:
            _SYNTHETIC_LOGGED = True
            logging.getLogger("besscalc").warning(
                "Synthetic reference data in use (%s) — run the ingestion scripts with real "
                "data before showing results externally.",
                source,
            )
        source = "syntetiske testdata"
    assumptions = [
        f"Referenceår for priser og profiler: {raw.reference_year} ({source}).",
    ]
    if meta.get("synthetic"):
        assumptions.append(
            "ADVARSEL: Beregningen bruger syntetiske testdata i stedet for rigtige elpriser "
            "og solcelledata. Tallene er kun til test."
        )
    assumptions += [
        f"Netselskab: {dso_name}, tarifversion {tariff_meta.get('version_date', 'ukendt')}"
        + (" (satser ikke verificeret)." if not tariff_meta.get("verified") else "."),
        dso_assumption_da(  # dso-years hook
            request.site.dso, dso_name, raw.start_year, request.battery.lifetime_years,
            request.scenario.dso_tariff_rule,
        ),
        f"Afgiftsscenarie: {label_da(TAX_SCENARIO_DA, request.scenario.tax_scenario)} "
        f"(årsindekseret elafgift); moms {fmt_percent((vat_factor() - 1) * 100)} på hele "
        "købsprisen.",
        f"Elaftale: spotpris + {fmt_number(request.site.supplier_markup_dkk_kwh * 100, 1)} "
        "øre/kWh leverandørtillæg.",
        f"Forbrugsprofil: {label_da(CONSUMPTION_PROFILE_DA, request.consumption.profile)} "
        f"({fmt_number(request.consumption.annual_kwh)} kWh/år), "
        + consumption_profile_note_da(meta, request.consumption.profile),
        (
            f"Solceller: {fmt_number(request.pv.kwp, 1)} kWp, orientering "
            f"{label_da(ORIENTATION_DA, request.pv.orientation)}, hældning {request.pv.tilt_deg}°."
            if request.pv
            else "Ingen solceller medregnet."
        ),
        *degradation_assumptions(request, raw.aging if aging is None else aging),
        "Prisoptimeret styring planlægger med kendte day-ahead-priser (op til 12 timer ind i "
        "næste døgn): den holder strøm tilbage til de dyreste timer og lader kun fra nettet, når "
        "det kan betale sig efter tab; den antager kendt solcelleproduktion og forbrug, så "
        "gevinsten er skaleret med realismefaktor "
        f"{fmt_number(request.scenario.realism_factor, 2)} (interval viser begge).",
        "Batteriet eksporterer ikke til nettet (kun solcelleoverskud sælges) — det holder "
        "afgiftsbehandlingen simpel.",
        "Salg afregnes som spot minus Energinets og netselskabets indfødningstarif; ingen "
        "elafgift eller moms på salg for private under momsgrænsen (50.000 kr./år); "
        "elhandlerens eventuelle gebyr for at købe overskudsstrøm er ikke medregnet. "
        + taxes.get("sell_side_note_da", ""),
        f"Nutidsværdi (NPV) beregnet med {fmt_percent(request.scenario.discount_rate * 100, 1)} "
        "diskonteringsrente.",
    ]
    assumptions = contract_assumptions(  # electricity-contract hook (contract.py)
        assumptions, request.site, vat_factor(), taxes.get("sell_side_note_da", "")
    )
    if pv_is_existing(request):  # existing-solar hook
        assumptions.append(EXISTING_PV_ASSUMPTION_DA)
    elif request.pv and request.pv.price_dkk_installed:
        assumptions.append(
            "Solceller alene og den samlede pakke (solceller + batteri): tilbagebetalingstid "
            f"og nutidsværdi beregnes over samme horisont ({request.battery.lifetime_years} år) "
            "og diskonteringsrente som batteriet, uden separat levetid for solcelleanlægget."
        )
    return assumptions


def run_simulation(
    request: SimulationRequest,
    options: EngineOptions | None = None,
    *,
    ancillary_core: bool = False,
) -> SimulationResult:
    """Full pipeline: simulate lifetime, apply realism scaling, build result.

    `options`: internal advanced-mode knobs (engine_options.py), set only by
    advanced.run_advanced_simulation for the resolved request.
    `ancillary_core`: internal, set by ancillary_sim for the reserved run."""
    if request.advanced is not None:  # advanced-mode hook (advanced.py)
        from .advanced import run_advanced_simulation

        return run_advanced_simulation(request)
    if request.ancillary is not None and not ancillary_core:  # ancillary hook (ancillary_sim.py)
        from .ancillary_sim import run_ancillary_simulation

        return run_ancillary_simulation(request, options)
    raw = cached_lifetime(request, options, simulate_with_wear)  # faster-sizing + wear-cost hooks
    realism = request.scenario.realism_factor
    strategies = {s.name: s for s in make_strategies()}

    a_years = raw.years["self_consumption"]
    b_years = raw.years["price_optimized"]
    b_headline = [_blend(b, a, realism) for b, a in zip(b_years, a_years)]

    result_strategies = {
        "self_consumption": _strategy_economics(
            "self_consumption",
            strategies["self_consumption"].label_da,
            a_years,
            a_years,  # rule mirrors reality closely: interval collapses
            request,
            raw.aging["self_consumption"],
        ),
        "price_optimized": _strategy_economics(
            "price_optimized",
            strategies["price_optimized"].label_da,
            b_headline,
            b_years,
            request,
            raw.aging["price_optimized"],
        ),
    }
    # optimal-dispatch hook: strategy C next to A/B′ (optimal_lifetime.py)
    aging = dict(raw.aging)
    extra_assumptions: list[str] = []
    optimal_info = None
    co2_runs = {name: runs[0] for name, runs in raw.years.items()}  # co2 hook
    want, reason = wants_optimal(request)
    if want:
        cfg = load_optimal_config()
        c_wear = optimal_wear(cfg, raw.wear)  # wear-cost hook
        opt = cached_optimal(
            request, options, lambda r, o: simulate_optimal_lifetime(r, o, wear=c_wear)
        )
        c_headline = [_blend(c, a, cfg.realism_factor) for c, a in zip(opt.years, a_years)]
        result_strategies[OPTIMAL_NAME] = _strategy_economics(
            OPTIMAL_NAME, OPTIMAL_LABEL_DA, c_headline, opt.years, request, opt.aging
        )
        aging[OPTIMAL_NAME] = opt.aging
        co2_runs[OPTIMAL_NAME] = opt.years[0]  # co2 hook
        extra_assumptions = optimal_assumptions(cfg, reason, c_wear)
        optimal_info = OptimalDispatchInfo(
            computed_because=reason,
            realism_factor=cfg.realism_factor,
            wear_cost_dkk_kwh=c_wear,
            decision_hour=cfg.decision_hour,
            exact_years=opt.exact_years,
        )
    # wear-cost hook: the wear cost steering B′ and C, and B′ without it (wear_report.py)
    wear_cost = None
    if raw.wear is not None:
        zero = raw.wear.zero_years
        wear_cost = wear_info(
            request,
            raw.wear,
            b_headline,
            raw.aging["price_optimized"],
            None if zero is None else [_blend(b, a, realism) for b, a in zip(zero, a_years)],
        )
        extra_assumptions = wear_assumptions(request, wear_cost, want) + extra_assumptions
    # price-scenarios hook: low/middle/high volatility (price_scenarios.py)
    price_scenarios = None
    # (not in the ancillary reserved run: its result block only compares A/B′/C)
    if wants_price_scenarios(request, options) and not ancillary_core:
        price_scenarios = build_price_scenarios(
            request, a_years, b_headline, 0.0 if raw.wear is None else raw.wear.wear_dkk_kwh
        )
        extra_assumptions = extra_assumptions + [price_scenario_assumption()]
    return SimulationResult(
        strategies=result_strategies,
        reference_year=raw.reference_year,
        assumptions=patch_assumptions(request, build_assumptions(request, raw, aging))  # eloverblik hook
        + extra_assumptions,
        input_echo=echo_request(request),  # eloverblik hook: series values not echoed
        cost_without_pv_dkk_year1=raw.no_pv_years[0],
        pv_economics=_pv_economics(request, raw),
        package_economics=_package_economics(request, raw, b_headline, b_years),
        cost_without_pv_dkk_avg=sum(raw.no_pv_years) / request.battery.lifetime_years,
        start_year=raw.start_year,
        elafgift_dkk_kwh_by_year=[
            elafgift_for_year(request.scenario.tax_scenario, raw.start_year + i)
            for i in range(request.battery.lifetime_years)
        ],
        optimal_dispatch=optimal_info,
        dso_tariff_years=dso_year_table(  # dso-years hook
            request.site.dso, raw.start_year, request.battery.lifetime_years,
            request.scenario.dso_tariff_rule,
        ),
        co2=co2_summary(request, options, co2_runs),  # co2 hook
        price_scenarios=price_scenarios,  # price-scenarios hook
        wear_cost=wear_cost,  # wear-cost hook
    )
