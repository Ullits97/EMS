"""Optional tax effects on the investment: håndværkerfradrag + subsidy lines.

Opt-in: only active when `SimulationRequest.tax_deduction` is set (the API
sets it only for tenants with `tax_deduction: true`). Without it the
simulation result is untouched.

When active, the *net* investment (gross price - deduction value -
subsidies) replaces the gross price in the payback and NPV figures of the
strategies, the PV-only case and the PV+battery package. The gross figures
are kept in `result.tax_deduction.gross_*` for comparison. Savings are not
affected (simulation is independent of the price).

All håndværkerfradrag parameters are dated and unverified, see
config/tax_deduction.yaml.
"""

from __future__ import annotations

import functools
from datetime import date
from functools import lru_cache
from typing import Callable

from .data import _load_yaml, load_defaults
from .models import SimulationRequest, SimulationResult
from .tax_deduction_models import (
    AppliedSubsidy,
    DeductionParameters,
    GrossFigures,
    InvestmentAdjustment,
    TaxDeductionResult,
    TaxDeductionSpec,
)

DISCLAIMER_DA = (
    "Håndværkerfradrag og tilskud er medregnet som et skøn. Fradraget er et "
    "ligningsmæssigt fradrag i din skattepligtige indkomst — værdien afhænger af din "
    "personlige skatteprocent, af hvad husstanden i forvejen har brugt af årets "
    "fradrag, og af at fakturaen opgør arbejdsløn særskilt og betales digitalt. "
    "Det er ikke afklaret, om et batteri kan indgå i fradraget; offentlige kilder "
    "tyder på, at det kun gælder sammen med et solcelleanlæg. Satser og regler er "
    "ikke verificeret. Tjek altid de gældende regler på skat.dk eller hos din "
    "rådgiver. Beregningen er ikke skatterådgivning."
)


@lru_cache(maxsize=None)
def load_tax_deduction_config() -> dict:
    return _load_yaml("tax_deduction.yaml")


def parameters_for_year(year: int) -> DeductionParameters:
    """Latest period with valid_from <= Jan 1 of `year` (earliest if none)."""
    cfg = load_tax_deduction_config()["haandvaerkerfradrag"]
    periods = sorted(cfg["periods"], key=lambda p: str(p["valid_from"]))
    chosen = periods[0]
    for p in periods:
        if _as_date(p["valid_from"]) <= date(year, 12, 31):
            chosen = p
    elig = cfg.get("eligibility", {})
    return DeductionParameters(
        valid_from=str(chosen["valid_from"]),
        cap_per_person_dkk=float(chosen["cap_per_person_dkk"]),
        tax_value_rate=float(chosen["tax_value_rate"]),
        source=str(chosen.get("source", "ukendt kilde")),
        verified=bool(chosen.get("verified", False)),
        battery_requires_pv=bool(elig.get("battery_requires_pv", True)),
        eligibility_verified=bool(elig.get("verified", False)),
    )


def _as_date(value) -> date:
    return value if isinstance(value, date) else date.fromisoformat(str(value))


def _adjust(
    gross: float, labour: float, cap_total: float, rate: float, subsidy: float
) -> InvestmentAdjustment:
    deductible = min(labour, cap_total)
    value = deductible * rate
    subsidy = min(subsidy, gross)
    return InvestmentAdjustment(
        gross_dkk=gross,
        labour_dkk=labour,
        deductible_dkk=deductible,
        deduction_value_dkk=value,
        subsidy_dkk=subsidy,
        net_dkk=max(gross - value - subsidy, 0.0),
    )


def _fmt(v: float) -> str:
    return f"{v:,.0f}".replace(",", ".")


def apply_tax_deduction(request: SimulationRequest, result: SimulationResult) -> SimulationResult:
    """Return a copy of `result` with payback/NPV on the net investment."""
    from .economics import payback_years  # lazy: economics imports this module

    spec: TaxDeductionSpec | None = request.tax_deduction
    if spec is None:
        return result

    cfg = load_tax_deduction_config()["haandvaerkerfradrag"]
    shares = cfg.get("labour_share_default", {})
    share_bat = (
        spec.labour_share_battery
        if spec.labour_share_battery is not None
        else float(shares.get("battery", 0.0))
    )
    share_pv = (
        spec.labour_share_pv if spec.labour_share_pv is not None else float(shares.get("pv", 0.0))
    )
    year = spec.install_year or int(load_defaults()["start_year"])
    params = parameters_for_year(year)
    hf = spec.haandvaerkerfradrag
    rate = params.tax_value_rate if hf else 0.0
    cap_total = params.cap_per_person_dkk * spec.adults

    bat_price = request.battery.price_dkk_installed
    pv_price = request.pv.price_dkk_installed if request.pv is not None else None
    battery_eligible = hf and (not params.battery_requires_pv or request.pv is not None)

    applied = [
        AppliedSubsidy(
            label_da=s.label_da,
            amount_dkk=s.amount_dkk + s.pct_of_battery_price / 100.0 * bat_price,
        )
        for s in spec.subsidies
    ]
    subsidy_total = sum(s.amount_dkk for s in applied)

    labour_bat = bat_price * share_bat if battery_eligible else 0.0
    labour_pv = (pv_price or 0.0) * share_pv if hf else 0.0

    battery_adj = _adjust(bat_price, labour_bat, cap_total, rate, subsidy_total)
    pv_adj = _adjust(pv_price, labour_pv, cap_total, rate, 0.0) if pv_price else None
    package_adj = (
        _adjust(bat_price + pv_price, labour_bat + labour_pv, cap_total, rate, subsidy_total)
        if pv_price
        else None
    )

    horizon = request.battery.lifetime_years
    gross_strategies: dict[str, GrossFigures] = {}
    new_strategies = {}
    for name, s in result.strategies.items():
        gross_strategies[name] = GrossFigures(
            payback_years_low=s.payback_years_low,
            payback_years_high=s.payback_years_high,
            npv_dkk=s.npv_dkk,
            npv_dkk_high=s.npv_dkk_high,
        )
        reduction = battery_adj.gross_dkk - battery_adj.net_dkk
        new_strategies[name] = s.model_copy(
            update={
                "payback_years_low": payback_years(
                    battery_adj.net_dkk, s.annual_savings_dkk_high, horizon
                ),
                "payback_years_high": payback_years(
                    battery_adj.net_dkk, s.annual_savings_dkk_low, horizon
                ),
                "npv_dkk": s.npv_dkk + reduction,
                "npv_dkk_high": s.npv_dkk_high + reduction,
            }
        )

    update: dict = {"strategies": new_strategies}
    gross_pv = gross_package = None
    if result.pv_economics is not None and pv_adj is not None:
        pe = result.pv_economics
        gross_pv = GrossFigures(
            payback_years_low=pe.payback_years,
            payback_years_high=pe.payback_years,
            npv_dkk=pe.npv_dkk,
            npv_dkk_high=pe.npv_dkk,
        )
        update["pv_economics"] = pe.model_copy(
            update={
                "payback_years": payback_years(pv_adj.net_dkk, pe.savings_dkk_avg, horizon),
                "npv_dkk": pe.npv_dkk + (pv_adj.gross_dkk - pv_adj.net_dkk),
            }
        )
    if result.package_economics is not None and package_adj is not None:
        pk = result.package_economics
        gross_package = GrossFigures(
            payback_years_low=pk.payback_years_low,
            payback_years_high=pk.payback_years_high,
            npv_dkk=pk.npv_dkk,
            npv_dkk_high=pk.npv_dkk_high,
        )
        reduction = package_adj.gross_dkk - package_adj.net_dkk
        update["package_economics"] = pk.model_copy(
            update={
                "payback_years_low": payback_years(
                    package_adj.net_dkk, pk.annual_savings_dkk_high, horizon
                ),
                "payback_years_high": payback_years(
                    package_adj.net_dkk, pk.annual_savings_dkk_low, horizon
                ),
                "npv_dkk": pk.npv_dkk + reduction,
                "npv_dkk_high": pk.npv_dkk_high + reduction,
            }
        )

    notes = _notes_da(spec, params, year, battery_eligible, battery_adj, subsidy_total, request)
    update["assumptions"] = list(result.assumptions) + notes
    update["tax_deduction"] = TaxDeductionResult(
        haandvaerkerfradrag=hf,
        adults=spec.adults,
        install_year=year,
        parameters=params,
        labour_share_battery=share_bat,
        labour_share_pv=share_pv,
        battery_eligible=battery_eligible,
        subsidies=applied,
        battery=battery_adj,
        pv=pv_adj,
        package=package_adj,
        gross_strategies=gross_strategies,
        gross_package=gross_package,
        gross_pv=gross_pv,
        notes_da=notes,
        disclaimer_da=DISCLAIMER_DA,
    )
    return result.model_copy(update=update)


def _notes_da(
    spec: TaxDeductionSpec,
    params: DeductionParameters,
    year: int,
    battery_eligible: bool,
    battery_adj: InvestmentAdjustment,
    subsidy_total: float,
    request: SimulationRequest,
) -> list[str]:
    notes: list[str] = []
    if spec.haandvaerkerfradrag:
        verified = "" if params.verified else " (satser ikke verificeret)"
        notes.append(
            f"Håndværkerfradrag {year}: arbejdsløn op til {_fmt(params.cap_per_person_dkk)} kr. "
            f"pr. voksen × {spec.adults} voksne, skatteværdi ca. "
            f"{params.tax_value_rate * 100:.0f}%{verified}. Kilde: {params.source}."
        )
        if battery_eligible:
            notes.append(
                "Det er usikkert, om batteriet kan indgå i håndværkerfradraget "
                "(regler ikke verificeret); medregnet her, fordi der indgår solceller."
            )
        elif params.battery_requires_pv and request.pv is None:
            notes.append(
                "Batteriets arbejdsløn er ikke medregnet i håndværkerfradraget, da et "
                "batteri uden solcelleanlæg efter offentlige kilder ikke giver fradrag "
                "(regler ikke verificeret)."
            )
        notes.append(
            "Fradraget er modregnet i investeringen fra start; i praksis udbetales det via "
            "årsopgørelsen. Arbejdslønsandel er et skøn — fakturaen er afgørende."
        )
    if subsidy_total > 0:
        notes.append(
            f"Tilskud/rabat på i alt {_fmt(subsidy_total)} kr. er trukket fra batteriprisen."
        )
    if battery_adj.net_dkk < battery_adj.gross_dkk:
        notes.append(
            "Tilbagebetalingstid og nutidsværdi er beregnet på nettoinvesteringen "
            f"({_fmt(battery_adj.net_dkk)} kr. for batteriet)."
        )
    return notes


def with_tax_deduction(run: Callable[..., SimulationResult]) -> Callable[..., SimulationResult]:
    """Wrap `run_simulation`: post-process only when request.tax_deduction is set."""

    @functools.wraps(run)
    def wrapped(request: SimulationRequest, *args, **kwargs) -> SimulationResult:
        result = run(request, *args, **kwargs)
        if request.tax_deduction is None:
            return result
        return apply_tax_deduction(request, result)

    return wrapped
