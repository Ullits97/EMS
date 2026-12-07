"""Price sensitivity analysis: named what-if cases, tornado ranking and a
price-uncertainty envelope around the main result.

Re-running the full lifetime for every case would multiply runtime (SPEC §8),
so price cases are approximated from *sampled* years:

* Lifetime years are split into segments where the elafgift of the base and
  the case are both constant (e.g. 2026-27 and 2028+ for `low_2026_27`).
  Smaller year-to-year steps of the Energinet tariff (11.5 -> 10.5 øre in
  2027) do not start a segment: they are already in the base savings that
  the sampled case/base ratio scales.
* The first year of each segment is simulated in full for the case; a year
  whose case prices equal the base prices is not simulated (ratio 1).
* Every other year scales the base result of that year by the case/base
  savings ratio of its segment's sample year, so degradation and escalation
  follow the base run's trajectory.

Discount-rate cases only re-discount the base cash flows and are exact.
`approximate=False` runs every case as a full lifetime simulation; the
measured gap between both modes on the golden cases is pinned in tests and
reported in `MAX_APPROXIMATION_ERROR_PCT`.
"""

from __future__ import annotations

from dataclasses import dataclass

from .economics import build_result, npv, payback_years, run_simulation
from .advanced import with_advanced_mode  # advanced-mode hook
from .grid_services import with_grid_services
from .models import (
    CaseEconomics,
    PriceUncertaintyInterval,
    SensitivityAnalysis,
    SensitivityCase,
    SensitivityDriver,
    SimulationRequest,
    SimulationResult,
    StrategyName,
    TaxScenario,
    TornadoBar,
)
from .simulate import LifetimeContext, LifetimeRaw, PriceAdjustment, simulate_lifetime
from .texts import DEFAULT_LANGUAGE, text

SPOT_LOW, SPOT_HIGH = 0.7, 1.3
TARIFF_LOW, TARIFF_HIGH = 0.8, 1.2
DISCOUNT_DELTA = 0.02

# Max |NPV(approx) - NPV(full)| over all price cases, strategies and golden
# cases, as % of battery price (pinned by test_sensitivity.py).
MAX_APPROXIMATION_ERROR_PCT = 1.0

DRIVERS: tuple[str, ...] = ("spot", "tariffs", "tax", "discount_rate")


def tax_label(scenario: TaxScenario, language: str = DEFAULT_LANGUAGE) -> str:
    return text(language, f"tax_label_{scenario}")


def driver_label(driver: str, language: str = DEFAULT_LANGUAGE) -> str:
    return text(language, f"sens_driver_{driver}")


PRICE_DRIVERS = ("spot", "tariffs", "tax")
_STRATEGIES: tuple[StrategyName, ...] = ("self_consumption", "price_optimized")
_TINY_DKK = 1.0


@dataclass(frozen=True)
class CaseDef:
    key: str
    driver: SensitivityDriver
    adjust: PriceAdjustment | None = None
    discount_rate: float | None = None

    def label(self, language: str = DEFAULT_LANGUAGE) -> str:
        """Display label; `label_da` in the API is always `label("da")`."""
        if self.key == "tax_other":
            assert self.adjust is not None and self.adjust.tax_scenario is not None
            return text(language, "sens_case_tax_other", tax=tax_label(self.adjust.tax_scenario, language))
        if self.discount_rate is not None:
            return text(language, "sens_case_discount", rate_pct=self.discount_rate * 100)
        return text(language, f"sens_case_{self.key}")

    @property
    def label_da(self) -> str:
        return self.label("da")


def other_tax_scenario(scenario: TaxScenario) -> TaxScenario:
    return "normalized_post_2027" if scenario == "low_2026_27" else "low_2026_27"


def case_definitions(request: SimulationRequest) -> list[CaseDef]:
    other_tax = other_tax_scenario(request.scenario.tax_scenario)
    rate = request.scenario.discount_rate
    return [
        CaseDef("spot_low", "spot", PriceAdjustment(spot_factor=SPOT_LOW)),
        CaseDef("spot_high", "spot", PriceAdjustment(spot_factor=SPOT_HIGH)),
        CaseDef("tariffs_low", "tariffs", PriceAdjustment(tariff_factor=TARIFF_LOW)),
        CaseDef("tariffs_high", "tariffs", PriceAdjustment(tariff_factor=TARIFF_HIGH)),
        CaseDef("tax_other", "tax", PriceAdjustment(tax_scenario=other_tax)),
        CaseDef("discount_low", "discount_rate", discount_rate=max(rate - DISCOUNT_DELTA, 0.0)),
        CaseDef("discount_high", "discount_rate", discount_rate=rate + DISCOUNT_DELTA),
    ]


def _yearly_savings(raw: LifetimeRaw) -> dict[str, list[float]]:
    return {name: [y.savings_total_dkk for y in raw.years[name]] for name in _STRATEGIES}


def approximate_case_savings(
    request: SimulationRequest,
    base_ctx: LifetimeContext,
    base_savings: dict[str, list[float]],
    adjust: PriceAdjustment,
    base_soh: dict[str, list[float]],
) -> dict[str, list[float]]:
    """Per-year unscaled savings per strategy under `adjust`, from sampled years.

    Sampled years run at the base run's state of health for that year
    (`base_soh`: strategy -> SoH at the start of each year), i.e. the case
    is assumed not to change the aging path."""
    ctx = LifetimeContext(request, adjust)
    horizon = request.battery.lifetime_years
    out: dict[str, list[float]] = {name: [0.0] * horizon for name in _STRATEGIES}

    segment_key = None
    ratio: dict[str, tuple[float, float]] = {}
    for y in range(horizon):
        key = (base_ctx.elafgift(y), ctx.elafgift(y))
        if key != segment_key:
            segment_key = key
            same_prices = (
                ctx.multipliers(y) == base_ctx.multipliers(y) and key[0] == key[1]
            )
            if same_prices:
                ratio = {name: (1.0, 0.0) for name in _STRATEGIES}
            else:
                runs, _ = ctx.run_year(y, {name: base_soh[name][y] for name in _STRATEGIES})
                ratio = {}
                for name in _STRATEGIES:
                    base_s = base_savings[name][y]
                    case_s = runs[name].savings_total_dkk
                    if abs(base_s) < _TINY_DKK:
                        ratio[name] = (1.0, case_s - base_s)
                    else:
                        ratio[name] = (case_s / base_s, 0.0)
        for name in _STRATEGIES:
            factor, offset = ratio[name]
            out[name][y] = base_savings[name][y] * factor + offset
    return out


def _case_economics(
    request: SimulationRequest,
    savings: dict[str, list[float]],
    discount_rate: float,
) -> dict[StrategyName, CaseEconomics]:
    price = request.battery.price_dkk_installed
    horizon = request.battery.lifetime_years
    realism = request.scenario.realism_factor
    a = savings["self_consumption"]
    b = savings["price_optimized"]
    b_headline = [ai + realism * (bi - ai) for ai, bi in zip(a, b)]

    def econ(low: list[float], high: list[float]) -> CaseEconomics:
        # Ends are sorted as in the main result: with cycle aging the
        # unscaled upper bound cycles (and ages) more, so it is not always
        # the higher one.
        y1_low, y1_high = sorted((low[0], high[0]))
        avg_low, avg_high = sorted((sum(low) / horizon, sum(high) / horizon))
        npv_low, npv_high = sorted(
            (npv(price, low, discount_rate), npv(price, high, discount_rate))
        )
        return CaseEconomics(
            savings_year1_dkk_low=y1_low,
            savings_year1_dkk_high=y1_high,
            annual_savings_dkk_low=avg_low,
            annual_savings_dkk_high=avg_high,
            payback_years_low=payback_years(price, avg_high, horizon),
            payback_years_high=payback_years(price, avg_low, horizon),
            npv_dkk=npv_low,
            npv_dkk_high=npv_high,
        )

    return {"self_consumption": econ(a, a), "price_optimized": econ(b_headline, b)}


def _tornado(
    cases: list[SensitivityCase], base_npv: float, language: str = DEFAULT_LANGUAGE
) -> list[TornadoBar]:
    bars = []
    for driver in DRIVERS:
        group = [c for c in cases if c.driver == driver]
        if not group:
            continue
        npvs = [(c.strategies["price_optimized"].npv_dkk, c.key) for c in group]
        npvs.append((base_npv, None))
        low = min(npvs, key=lambda t: t[0])
        high = max(npvs, key=lambda t: t[0])
        bars.append(
            TornadoBar(
                driver=driver,
                label_da=driver_label(driver, "da"),
                label=driver_label(driver, language),
                low_case=low[1],
                high_case=high[1],
                npv_low_dkk=low[0],
                npv_high_dkk=high[0],
                swing_dkk=high[0] - low[0],
            )
        )
    return sorted(bars, key=lambda b: b.swing_dkk, reverse=True)


def _envelope(cases: list[SensitivityCase]) -> PriceUncertaintyInterval:
    econs = [
        c.strategies["price_optimized"]
        for c in cases
        if c.driver == "base" or c.driver in PRICE_DRIVERS
    ]
    never = any(e.payback_years_high is None for e in econs)
    paybacks_low = [e.payback_years_low for e in econs if e.payback_years_low is not None]
    return PriceUncertaintyInterval(
        annual_savings_dkk_low=min(e.annual_savings_dkk_low for e in econs),
        annual_savings_dkk_high=max(e.annual_savings_dkk_high for e in econs),
        payback_years_low=min(paybacks_low) if paybacks_low else None,
        payback_years_high=None if never else max(e.payback_years_high for e in econs),
        npv_dkk_low=min(e.npv_dkk for e in econs),
        npv_dkk_high=max(e.npv_dkk_high for e in econs),
    )


def sensitivity_assumptions(
    request: SimulationRequest, language: str = DEFAULT_LANGUAGE
) -> list[str]:
    tax = request.scenario.tax_scenario
    return [
        text(language, "sens_intro"),
        text(language, "sens_spot"),
        text(language, "sens_tariffs"),
        text(
            language,
            "sens_tax",
            other=tax_label(other_tax_scenario(tax), language),
            base=tax_label(tax, language),
        ),
        text(language, "sens_discount"),
        text(language, "sens_approximation", max_error_pct=MAX_APPROXIMATION_ERROR_PCT),
        text(language, "sens_envelope"),
    ]


def analyse_sensitivity(
    request: SimulationRequest,
    raw: LifetimeRaw | None = None,
    approximate: bool = True,
    language: str = DEFAULT_LANGUAGE,
) -> SensitivityAnalysis:
    """Sensitivity block for a request. `raw` is the base lifetime run (reused
    if the caller already has it); `approximate=False` runs every price case
    as a full lifetime simulation (reference mode for error measurement)."""
    if raw is None:
        raw = simulate_lifetime(request)
    base_rate = request.scenario.discount_rate
    base_savings = _yearly_savings(raw)
    base_ctx = LifetimeContext(request) if approximate else None
    base_soh = {name: raw.aging[name].soh for name in _STRATEGIES}

    cases = [
        SensitivityCase(
            key="base",
            driver="base",
            label_da=text("da", "sens_case_base"),
            label=text(language, "sens_case_base"),
            strategies=_case_economics(request, base_savings, base_rate),
            exact=True,
        )
    ]
    for case in case_definitions(request):
        if case.adjust is None:
            savings, rate, exact = base_savings, case.discount_rate, True
        elif approximate:
            savings = approximate_case_savings(
                request, base_ctx, base_savings, case.adjust, base_soh
            )
            rate, exact = base_rate, False
        else:
            savings = _yearly_savings(simulate_lifetime(request, case.adjust))
            rate, exact = base_rate, True
        cases.append(
            SensitivityCase(
                key=case.key,
                driver=case.driver,
                label_da=case.label_da,
                label=case.label(language),
                strategies=_case_economics(request, savings, rate),
                exact=exact,
            )
        )

    base_npv = cases[0].strategies["price_optimized"].npv_dkk
    return SensitivityAnalysis(
        base_npv_dkk=base_npv,
        cases=cases,
        tornado=_tornado(cases, base_npv, language),
        price_uncertainty=_envelope(cases),
        max_approximation_error_pct=MAX_APPROXIMATION_ERROR_PCT,
        assumptions=sensitivity_assumptions(request, language),
    )


# grid-services hook: the reduced-battery comparison is a plain run.
@with_advanced_mode  # advanced-mode hook: overrides resolved before everything else
@with_grid_services(reduced_run=run_simulation)
def run_simulation_with_sensitivity(
    request: SimulationRequest, language: str = DEFAULT_LANGUAGE
) -> SimulationResult:
    """Main result plus the sensitivity block, sharing one base lifetime run."""
    raw = simulate_lifetime(request)
    result = build_result(request, raw, language)
    result.sensitivity = analyse_sensitivity(request, raw, language=language)
    return result
