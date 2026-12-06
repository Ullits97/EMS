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

from .components.consumption import has_ev, load_split
from .data import load_defaults, load_reference_meta, load_tariffs, load_taxes
from .degradation import EOL_SOH, SOH_FLOOR, AgingPath, end_of_life_year
from .models import (
    DegradationSummary,
    PackageEconomics,
    PVEconomics,
    SavingsBreakdown,
    SimulationRequest,
    SimulationResult,
    StrategyEconomics,
)
from .simulate import LifetimeRaw, YearRun, make_strategies, simulate_lifetime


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


def _fmt_da(value: float, decimals: int = 0) -> str:
    return f"{value:,.{decimals}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _degradation_assumptions(request: SimulationRequest, raw: LifetimeRaw) -> list[str]:
    bat = request.battery
    horizon = bat.lifetime_years
    per_100 = (1.0 - EOL_SOH) / bat.cycle_life * 100.0 * 100.0
    model = (
        f"Batteridegradering: kalenderaldring {_fmt_da(bat.calendar_degradation_pct_yr, 1)} "
        f"%/år plus cyklusaldring, hvor {_fmt_da(bat.cycle_life)} fulde ækvivalente cyklusser "
        f"koster 20 % af kapaciteten ({_fmt_da(per_100, 2)} %-point pr. 100 cyklusser). "
        "Hvert år simuleres med kapaciteten efter forrige års aldring, og hver styring ældes "
        "efter sit eget antal cyklusser (afladet energi / brugbar kapacitet). Lineær model "
        f"uden knæk; kapaciteten holdes på mindst {SOH_FLOOR * 100:.0f} %, og batteriet "
        "antages ikke udskiftet i perioden."
    )
    lines = [model]
    labels = {"self_consumption": "Standardstyring", "price_optimized": "Prisoptimeret styring"}
    for name, label in labels.items():
        path = raw.aging.get(name)
        if path is None or not path.efc:
            continue
        avg = sum(path.efc) / len(path.efc)
        eol = end_of_life_year(path.soh, EOL_SOH)
        eol_txt = (
            f"når {EOL_SOH * 100:.0f} % i år {eol}"
            if eol is not None
            else f"når ikke {EOL_SOH * 100:.0f} % inden for {horizon} år"
        )
        lines.append(
            f"{label}: ca. {_fmt_da(path.efc[0])} cyklusser i år 1 og {_fmt_da(avg)} i snit "
            f"pr. år; restkapacitet efter {horizon} år {_fmt_da(path.soh[-1] * 100, 1)} % "
            f"({eol_txt})."
        )
    return lines
EV_CHARGING_LABELS_DA = {
    "evening": "opladning om aftenen ved hjemkomst, ca. kl. 17–22",
    "night": "smart natladning i billige nattetimer, ca. kl. 00–06",
}


def _kwh_da(value: float) -> str:
    """Danish thousands separator, rounded to 10 kWh: 12345 -> '12.350'."""
    return f"{round(value, -1):,.0f}".replace(",", ".")


def _kw_da(value: float) -> str:
    """One decimal with Danish decimal comma: 7.25 -> '7,3'."""
    return f"{value:.1f}".replace(".", ",")


def consumption_assumption(request: SimulationRequest) -> str:
    """Danish description of the consumption profile and its kWh split."""
    spec = request.consumption
    split = load_split(spec)
    parts = [f"ca. {_kwh_da(split.base_kwh)} kWh husholdning"]
    if split.ev_kwh > 0:
        per_km = str(load_defaults()["consumption"]["ev_kwh_per_km"]).replace(".", ",")
        parts.append(
            f"{_kwh_da(split.ev_kwh)} kWh elbil ({_kwh_da(split.ev_km_per_year)} km/år × "
            f"{per_km} kWh/km, {EV_CHARGING_LABELS_DA[spec.ev_charging]})"
        )
    if split.hp_kwh > 0:
        parts.append(
            f"{_kwh_da(split.hp_kwh)} kWh varmepumpe (luft/vand, styret af en syntetisk dansk "
            "udetemperatur med lavere COP i frostvejr; ca. 20% varmt brugsvand)"
        )
    text = (
        f"Forbrugsprofil: '{spec.profile}' ({_kwh_da(spec.annual_kwh)} kWh/år), standardiseret "
        f"syntetisk profil fordelt som {', '.join(parts)}."
    )
    if split.scaled_down:
        text += (
            " Elbil/varmepumpe er nedskaleret, så husholdningen udgør mindst 30% af "
            "årsforbruget — angiv et højere årsforbrug, hvis det ikke passer."
        )
    return text


def sizing_hints(request: SimulationRequest, raw: LifetimeRaw) -> list[str]:
    """Danish sizing sanity hints computed from the simulated household load."""
    hints: list[str] = []
    peak = raw.evening_peak_kw
    power = request.battery.power_kw
    if peak > 0 and power < peak:
        hint = (
            f"Batteriets effekt ({_kw_da(power)} kW) er lav i forhold til husstandens "
            f"aftenspids (ca. {_kw_da(peak)} kW på en travl aften kl. 17–22 i den simulerede "
            "profil). Batteriet kan derfor kun dække en del af spidsforbruget, når elprisen "
            "er højest"
        )
        if has_ev(request.consumption) and request.consumption.ev_charging == "evening":
            hint += " — overvej et batteri med højere effekt eller smart natladning af elbilen."
        else:
            hint += " — overvej et batteri med højere effekt."
        hints.append(hint)
    return hints


def build_assumptions(request: SimulationRequest, raw: LifetimeRaw) -> list[str]:
    """Machine-generated assumption list (Danish), SPEC §10 item 3."""
    meta = load_reference_meta()
    tariff_meta = load_tariffs().get("meta", {})
    taxes = load_taxes()
    dso_name = load_tariffs()["dsos"][request.site.dso].get("display_name", request.site.dso)

    source = meta.get("spot_source", "ukendt kilde")
    assumptions = [
        f"Referenceår for priser og profiler: {raw.reference_year} ({source}).",
    ]
    if meta.get("synthetic"):
        assumptions.append(
            "ADVARSEL: Referencedata er syntetiske pladsholdere — kør ingestion-scripts "
            "med rigtige data, før resultater vises eksternt."
        )
    tariff_version = f"tarifversion {tariff_meta.get('version_date', 'ukendt')}" + (
        " (satser ikke verificeret)." if not tariff_meta.get("verified") else "."
    )
    actual_dso = request.site.dso_display_name
    if actual_dso and actual_dso.strip().casefold() != dso_name.casefold():
        dso_line = (
            f"Netselskab: {actual_dso.strip()} er ikke med i beregneren endnu — tarifferne er "
            f"tilnærmet med satserne for {dso_name}, {tariff_version}"
        )
    else:
        dso_line = f"Netselskab: {dso_name}, {tariff_version}"
    assumptions += [
        dso_line,
        f"Afgiftsscenarie: {request.scenario.tax_scenario} med årsindekseret elafgift; "
        f"moms {taxes['vat_rate'] * 100:.0f}% på hele købsprisen (satser ikke verificeret).",
        f"Elaftale: spotpris + {request.site.supplier_markup_dkk_kwh * 100:.1f} øre/kWh "
        "leverandørtillæg.",
        consumption_assumption(request),
        (
            f"Solceller: {request.pv.kwp:.1f} kWp, orientering {request.pv.orientation}, "
            f"hældning {request.pv.tilt_deg}°."
            if request.pv
            else "Ingen solceller medregnet."
        ),
        *_degradation_assumptions(request, raw),
        f"Prisoptimeret styring antager kendte day-ahead-priser; gevinsten er skaleret med "
        f"realismefaktor {request.scenario.realism_factor:.2f} (interval viser begge).",
        "Batteriet eksporterer ikke til nettet (kun solcelleoverskud sælges) — det holder "
        "afgiftsbehandlingen simpel.",
        "Salg afregnes som spot minus indfødningsgebyr; ingen elafgift eller moms på salg for "
        "private (regler ikke verificeret). " + taxes.get("sell_side_note_da", ""),
        f"Nutidsværdi (NPV) beregnet med {request.scenario.discount_rate * 100:.1f}% "
        "diskonteringsrente.",
    ]
    sc = request.scenario
    if sc.spot_escalation_rate or sc.tariff_escalation_rate:
        assumptions.append(
            "Prisfremskrivning: referenceårets spotpriser ændres med "
            f"{sc.spot_escalation_rate * 100:+.1f}%/år og net- og systemtariffer med "
            f"{sc.tariff_escalation_rate * 100:+.1f}%/år fra år 2 (elafgift følger "
            "afgiftsscenariet). Fremskrivningen er nominel og bør ses sammen med "
            "diskonteringsrenten."
        )
    if request.pv and request.pv.price_dkk_installed:
        assumptions.append(
            "Solceller alene og den samlede pakke (solceller + batteri): tilbagebetalingstid "
            f"og nutidsværdi beregnes over samme horisont ({request.battery.lifetime_years} år) "
            "og diskonteringsrente som batteriet, uden separat levetid for solcelleanlægget."
        )
    return assumptions


def run_simulation(request: SimulationRequest) -> SimulationResult:
    """Full pipeline: simulate lifetime, apply realism scaling, build result."""
    return build_result(request, simulate_lifetime(request))


def build_result(request: SimulationRequest, raw: LifetimeRaw) -> SimulationResult:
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
    return SimulationResult(
        strategies=result_strategies,
        reference_year=raw.reference_year,
        assumptions=build_assumptions(request, raw),
        input_echo=request,
        cost_without_pv_dkk_year1=raw.no_pv_years[0],
        pv_economics=_pv_economics(request, raw),
        package_economics=_package_economics(request, raw, b_headline, b_years),
        evening_peak_kw=raw.evening_peak_kw,
        sizing_hints=sizing_hints(request, raw),
    )
