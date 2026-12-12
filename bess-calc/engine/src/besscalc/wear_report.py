"""Result fields and Danish assumption lines for the wear cost (wear.py).

Mirrored in standalone/engine.js (wearInfo / wearAssumptions).
"""

from __future__ import annotations

from .format_da import fmt_number, fmt_percent
from .models import SimulationRequest, WearCostInfo, WearOutcome
from .simulate import YearRun
from .wear import WearResult


def optimal_wear(cfg, wear: WearResult | None) -> float:
    """C's DP wear penalty: the advanced override, else a fixed config value,
    else B′'s value-based wear cost."""
    if wear is None:
        return cfg.wear_cost_dkk_kwh or 0.0
    if wear.source == "override" or cfg.wear_cost_dkk_kwh is None:
        return wear.wear_dkk_kwh
    return float(cfg.wear_cost_dkk_kwh)


def _outcome(
    request: SimulationRequest, headline: list[YearRun], soh: list[float], efc: list[float]
) -> WearOutcome:
    from .economics import npv  # lazy: economics imports this module

    savings = [r.savings_total_dkk for r in headline]
    return WearOutcome(
        annual_savings_dkk=sum(savings) / len(savings),
        npv_dkk=npv(request.battery.price_dkk_installed, savings, request.scenario.discount_rate),
        equivalent_full_cycles_avg=sum(efc) / len(efc),
        soh_end_of_life_pct=soh[-1] * 100.0,
    )


def wear_info(
    request: SimulationRequest,
    wear: WearResult,
    b_headline: list[YearRun],
    b_aging,
    zero_headline: list[YearRun] | None,
) -> WearCostInfo:
    est = wear.estimate
    m = est.capacity_value if est is not None else None
    return WearCostInfo(
        wear_cost_dkk_kwh=wear.wear_dkk_kwh,
        source=wear.source,
        passes=wear.passes,
        history_dkk_kwh=list(wear.history),
        wear_cost_by_year_dkk_kwh=list(est.by_year) if est is not None else None,
        capacity_value_dkk_kwh_yr=sum(m) / len(m) if m else None,
        capacity_loss_kwh_per_kwh=est.loss_per_kwh[0] if est is not None else None,
        with_wear=_outcome(request, b_headline, b_aging.soh, b_aging.efc),
        without_wear=(
            None
            if zero_headline is None
            else _outcome(request, zero_headline, list(wear.zero_soh), list(wear.zero_efc))
        ),
    )


def wear_assumptions(request: SimulationRequest, info: WearCostInfo, with_c: bool) -> list[str]:
    """Danish lines: the wear cost, how it was found, and B′ without it."""
    who = "Prisoptimeret og optimal styring" if with_c else "Prisoptimeret styring"
    w = fmt_number(info.wear_cost_dkk_kwh, 2)
    if info.source == "override":
        head = f"Slid i styringen: slidomkostningen er sat til {w} kr. pr. afladet kWh. "
    else:
        head = (
            f"Slid i styringen: {who} regner med en slidomkostning på {w} kr. pr. afladet kWh. "
            "Den er beregnet for dette batteri: 1.000 afladede kWh koster ca. "
            f"{fmt_number(info.capacity_loss_kwh_per_kwh * 1000.0, 2)} kWh kapacitet, og 1 kWh "
            f"kapacitet er i snit værd ca. {fmt_number(info.capacity_value_dkk_kwh_yr)} kr. om "
            "året i besparelse resten af perioden (diskonteret). "
        )
    lines = [
        head
        + "Styringen lader kun fra nettet, når prisforskellen efter tab også dækker sliddet. "
        "Slidomkostningen trækkes ikke fra besparelsen – sliddet tæller allerede med som tabt "
        "kapacitet."
    ]
    zero, used = info.without_wear, info.with_wear
    if zero is not None and info.wear_cost_dkk_kwh > 0.0:
        horizon = request.battery.lifetime_years
        lines.append(
            "Prisoptimeret styring uden slidomkostning: "
            f"{fmt_number(zero.annual_savings_dkk)} kr./år i snit, nutidsværdi "
            f"{fmt_number(zero.npv_dkk)} kr., {fmt_number(zero.equivalent_full_cycles_avg)} "
            f"cyklusser/år og {fmt_percent(zero.soh_end_of_life_pct, 1)} restkapacitet efter "
            f"{horizon} år; med slidomkostning: {fmt_number(used.annual_savings_dkk)} kr./år, "
            f"nutidsværdi {fmt_number(used.npv_dkk)} kr., "
            f"{fmt_number(used.equivalent_full_cycles_avg)} cyklusser/år og "
            f"{fmt_percent(used.soh_end_of_life_pct, 1)} restkapacitet."
        )
    return lines
