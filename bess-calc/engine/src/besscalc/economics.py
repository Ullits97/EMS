"""Savings decomposition, realism scaling, payback interval and NPV (SPEC §7.3).

The decomposition (self-consumption / arbitrage / tariff avoidance) is
accumulated exactly in the simulation loop and sums to the total savings by
construction; a dedicated test pins this to within 1 DKK/yr.

Strategy-B gains *relative to A* are scaled by the realism factor to produce
the headline figure; the unscaled run is the other end of the interval. With
cycle aging the unscaled (more cycling) run can lose more capacity than it
gains, so interval endpoints are ordered (low = smaller of the two) rather
than assuming the unscaled run is always the upper bound.
"""

from __future__ import annotations

from .advanced import with_advanced_mode  # advanced-mode hook
from .components.consumption import ev_kwh_per_km, has_ev, load_split
from .data import load_reference_meta, load_tariffs, load_taxes
from .degradation import EOL_SOH, SOH_FLOOR, AgingPath, end_of_life_year
from .financing import compute_financing  # financing hook
from .flex_alternatives import compute_flex_alternatives  # flex-alternatives hook
from .grid_services import with_grid_services  # grid-services hook
from .meter_data import meter_consumption_line, meter_data_assumptions  # meter-data hook
from .models import (
    DegradationSummary,
    PackageEconomics,
    PVEconomics,
    SavingsBreakdown,
    SimulationRequest,
    SimulationResult,
    StrategyEconomics,
)
from .capacity_tariff import apply_capacity_tariff  # capacity-tariff hook
from .provenance import data_quality_note
from .simulate import LifetimeRaw, YearRun, make_strategies, simulate_lifetime
from .simulate import year1_day_samples  # day-view hook
from .texts import DEFAULT_LANGUAGE, format_decimal, format_number, normalize_language, text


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

    Linear blending preserves the sum-to-total property exactly. The realism
    factor only haircuts *gains*: in a year where B does worse than A (the
    rule-based dispatch can, e.g. when grid charging crowds out PV surplus),
    the headline is B itself, so headline <= upper bound always holds.
    """
    if b_run.savings_total_dkk < a_run.savings_total_dkk:
        realism = 1.0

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


def degradation_summary(
    path: AgingPath, cycle_life: int, eol_soh: float | None = None
) -> DegradationSummary:
    eol = EOL_SOH if eol_soh is None else eol_soh  # advanced-mode hook: own threshold
    eol_year = end_of_life_year(path.soh, eol)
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
        end_of_life_threshold_pct=eol * 100.0,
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
        degradation=degradation_summary(
            aging, request.battery.cycle_life, request.battery.end_of_life_soh
        ),
    )


def _pv_economics(request: SimulationRequest, raw: LifetimeRaw) -> PVEconomics | None:
    """Standalone PV-only business case vs. no system at all (no battery)."""
    if request.pv is None or request.pv.price_dkk_installed is None:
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


def _degradation_assumptions(
    request: SimulationRequest, raw: LifetimeRaw, language: str = DEFAULT_LANGUAGE
) -> list[str]:
    bat = request.battery
    horizon = bat.lifetime_years
    per_100 = (1.0 - EOL_SOH) / bat.cycle_life * 100.0 * 100.0
    lines = [
        text(
            language,
            "degradation",
            calendar_pct=format_number(language, bat.calendar_degradation_pct_yr, 1),
            cycle_life=format_number(language, bat.cycle_life),
            per_100=format_number(language, per_100, 2),
            floor_pct=SOH_FLOOR * 100,
        )
    ]
    for name in ("self_consumption", "price_optimized"):
        path = raw.aging.get(name)
        if path is None or not path.efc:
            continue
        avg = sum(path.efc) / len(path.efc)
        eol = end_of_life_year(path.soh, EOL_SOH)
        eol_txt = (
            text(language, "degradation_eol_reached", eol_pct=EOL_SOH * 100, year=eol)
            if eol is not None
            else text(language, "degradation_eol_not_reached", eol_pct=EOL_SOH * 100, years=horizon)
        )
        lines.append(
            text(
                language,
                "degradation_strategy",
                label=text(language, f"strategy_{name}"),
                efc_year1=format_number(language, path.efc[0]),
                efc_avg=format_number(language, avg),
                years=horizon,
                soh_pct=format_number(language, path.soh[-1] * 100, 1),
                eol=eol_txt,
            )
        )
    return lines


def _kwh(language: str, value: float) -> str:
    """Grouped, rounded to 10 kWh: 12345 -> '12.350' (da) / '12,350' (en)."""
    return format_number(language, round(value, -1))


def consumption_assumption(
    request: SimulationRequest, language: str = DEFAULT_LANGUAGE
) -> str:
    """Description of the consumption profile and its kWh split."""
    spec = request.consumption
    if spec.consumption_series is not None:  # meter-data hook: own meter data
        return meter_consumption_line(request, language)
    split = load_split(spec)
    parts = [text(language, "consumption_part_base", kwh=_kwh(language, split.base_kwh))]
    if split.ev_kwh > 0:
        parts.append(
            text(
                language,
                "consumption_part_ev",
                kwh=_kwh(language, split.ev_kwh),
                km=_kwh(language, split.ev_km_per_year),
                per_km=format_decimal(language, ev_kwh_per_km(spec)),  # advanced-mode hook
                charging=text(language, f"ev_charging_{spec.ev_charging}"),
            )
        )
    if split.hp_kwh > 0:
        parts.append(text(language, "consumption_part_hp", kwh=_kwh(language, split.hp_kwh)))
    line = text(
        language,
        "consumption",
        profile=spec.profile,
        annual_kwh=_kwh(language, spec.annual_kwh),
        parts=", ".join(parts),
    )
    if split.scaled_down:
        line += text(language, "consumption_scaled_down")
    return line


def sizing_hints(
    request: SimulationRequest, raw: LifetimeRaw, language: str = DEFAULT_LANGUAGE
) -> list[str]:
    """Sizing sanity hints computed from the simulated household load."""
    hints: list[str] = []
    peak = raw.evening_peak_kw
    power = request.battery.power_kw
    if peak > 0 and power < peak:
        hint = text(
            language,
            "sizing_power_low",
            power=format_number(language, power, 1),
            peak=format_number(language, peak, 1),
        )
        if has_ev(request.consumption) and request.consumption.ev_charging == "evening":
            hint += text(language, "sizing_power_low_ev_evening")
        else:
            hint += text(language, "sizing_power_low_default")
        hints.append(hint)
    return hints


def build_assumptions(
    request: SimulationRequest, raw: LifetimeRaw, language: str = DEFAULT_LANGUAGE
) -> list[str]:
    """Machine-generated assumption list, SPEC §10 item 3. Texts come from the
    `texts` catalogue (Danish by default; `language="en"` for English)."""
    meta = load_reference_meta()
    tariff_meta = load_tariffs().get("meta", {})
    taxes = load_taxes()
    dso_name = load_tariffs()["dsos"][request.site.dso].get("display_name", request.site.dso)
    lang = normalize_language(language)

    def t(key: str, **values: object) -> str:
        return text(lang, key, **values)

    source = meta.get("spot_source", t("unknown_source"))
    assumptions = [t("reference_year", year=raw.reference_year, source=source)]
    # One consolidated line on synthetic data / unverified rates / rates
    # extrapolated beyond their validity period (None when all is clean).
    sim_years = range(raw.start_year, raw.start_year + request.battery.lifetime_years)
    quality = data_quality_note(
        request.site.dso, request.scenario.tax_scenario, sim_years, meta=meta, language=lang
    )
    if quality:
        assumptions.append(quality)
    tariff = {
        "dso_name": dso_name,
        "version": tariff_meta.get("version_date", t("unknown_version")),
    }
    actual_dso = (request.site.dso_display_name or "").strip()
    if actual_dso and actual_dso.casefold() != dso_name.casefold():
        dso_line = t("dso_approximated", actual_dso=actual_dso, **tariff)
    else:
        dso_line = t("dso", **tariff)
    assumptions += [
        dso_line,
        t(
            "tax_scenario",
            scenario=request.scenario.tax_scenario,
            vat_pct=taxes["vat_rate"] * 100,
        ),
        t("contract", markup_ore=request.site.supplier_markup_dkk_kwh * 100),
        consumption_assumption(request, lang),
        (
            t(
                "pv",
                kwp=request.pv.kwp,
                orientation=request.pv.orientation,
                tilt=request.pv.tilt_deg,
            )
            if request.pv
            else t("no_pv")
        ),
        *_degradation_assumptions(request, raw, lang),
        t("realism", factor=request.scenario.realism_factor),
        t("no_export"),
        t("sell_side", note=taxes.get(f"sell_side_note_{lang}", "")),
        t("npv", rate_pct=request.scenario.discount_rate * 100),
    ]
    sc = request.scenario
    if sc.spot_escalation_rate or sc.tariff_escalation_rate:
        assumptions.append(
            t(
                "escalation",
                spot_pct=sc.spot_escalation_rate * 100,
                tariff_pct=sc.tariff_escalation_rate * 100,
            )
        )
    if request.pv and request.pv.price_dkk_installed:
        assumptions.append(t("pv_package_horizon", years=request.battery.lifetime_years))
    return meter_data_assumptions(request, assumptions, lang)  # meter-data hook (PV caveat)


@with_advanced_mode  # advanced-mode hook: no-op unless request.advanced is set
@with_grid_services  # grid-services hook: no-op unless request.grid_services is enabled
def run_simulation(
    request: SimulationRequest, language: str = DEFAULT_LANGUAGE
) -> SimulationResult:
    """Full pipeline: simulate lifetime, apply realism scaling, build result.

    `language` only affects the end-user texts (assumptions, disclaimer, sizing
    hints); numbers, labels and `input_echo` are identical for every language."""
    return build_result(request, simulate_lifetime(request), language)


def build_result(
    request: SimulationRequest, raw: LifetimeRaw, language: str = DEFAULT_LANGUAGE
) -> SimulationResult:
    """Apply realism scaling and economics to a lifetime run."""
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
    result = SimulationResult(
        strategies=result_strategies,
        reference_year=raw.reference_year,
        assumptions=build_assumptions(request, raw, language),
        disclaimer=text(language, "disclaimer"),
        input_echo=request,
        cost_without_pv_dkk_year1=raw.no_pv_years[0],
        pv_economics=_pv_economics(request, raw),
        package_economics=_package_economics(request, raw, b_headline, b_years),
        evening_peak_kw=raw.evening_peak_kw,
        sizing_hints=sizing_hints(request, raw, language),
        financing=compute_financing(request, raw, b_headline, b_years, language),  # financing hook
        day_samples=(  # day-view hook: only when request.include_day_samples
            year1_day_samples(request, language) if request.include_day_samples else None
        ),
        flex_alternatives=(  # flex-alternatives hook: only when requested
            compute_flex_alternatives(request, result_strategies["price_optimized"], language)
            if request.include_flex_alternatives
            else None
        ),
    )
    # capacity-tariff hook: no-op unless request.capacity_tariff is enabled
    return apply_capacity_tariff(request, result, language)
