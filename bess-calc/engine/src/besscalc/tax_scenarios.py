"""Danish policy scenarios for elafgift and Energinet tariffs (opt-in).

Re-prices one lifetime simulation under the dated scenarios in
`config/tax_scenarios.yaml` ("Vedtaget", "Lav afgift fortsætter",
"Tilbage til tidligere niveau") and reports savings, payback and NPV per
scenario. Nothing here is called by `run_simulation`; the API exposes it on a
separate, tenant-gated endpoint, so default outputs are untouched.

Method (exact, no re-simulation). The dispatch plan and all energy flows are
independent of flat per-kWh adders: elafgift and the Energinet tariff shift the
whole year's buy price by a constant, which leaves every within-day price
ranking unchanged. For one year, with N = net grid import avoided by the
battery (kWh) and T = the DSO-tariff share of the tariff-avoidance savings:

    T          = tar_base - (E_base + EN_base) * vat * N
    tar_scen   = f * T + (E_scen + EN_scen) * vat * N
    saving_scen = saving_base - tar_base + tar_scen

where E/EN are elafgift/Energinet adders ex VAT and f is the DSO tariff factor.
This is exact for E and EN. For f != 1 the plan is held at the base prices
(same approximation the engine already makes across lifetime years); all
bundled scenarios use f = 1.
"""

from __future__ import annotations

from functools import cache

from pydantic import BaseModel, Field

from .components.consumption import consumption_series
from .components.pv import pv_generation
from .data import DataError, _load_yaml, load_spot
from .economics import _blend, npv, payback_years
from .models import SimulationRequest
from .prices import elafgift_for_year, energinet_flat, vat_factor
from .simulate import LifetimeRaw, YearRun, simulate_lifetime

CONFIG_FILE = "tax_scenarios.yaml"
TIMELINES = ("elafgift_dkk_kwh", "energinet_dkk_kwh", "dso_tariff_factor")


@cache
def load_tax_scenarios() -> dict:
    cfg = _load_yaml(CONFIG_FILE)
    validate_config(cfg)
    return cfg


def validate_config(cfg: dict) -> None:
    """Fail loudly on malformed timelines (unsorted steps, unknown sources)."""
    sources = cfg.get("sources", {})
    scenarios = cfg.get("scenarios") or {}
    if not scenarios:
        raise DataError(f"{CONFIG_FILE}: no scenarios defined")
    for sid, scen in scenarios.items():
        for key in TIMELINES:
            steps = scen.get(key)
            if not steps:
                raise DataError(f"{CONFIG_FILE}: {sid}.{key} is empty")
            years = [int(s["from"]) for s in steps]
            if years != sorted(set(years)):
                raise DataError(f"{CONFIG_FILE}: {sid}.{key} steps must be strictly ascending")
            for step in steps:
                if not isinstance(step.get("verified"), bool):
                    raise DataError(f"{CONFIG_FILE}: {sid}.{key} step lacks a verified flag")
                if float(step["value"]) < 0:
                    raise DataError(f"{CONFIG_FILE}: {sid}.{key} has a negative value")
                src = step.get("source")
                if src is not None and src not in sources:
                    raise DataError(f"{CONFIG_FILE}: {sid}.{key} unknown source {src!r}")


def _step_for_year(steps: list[dict], year: int) -> dict:
    current = steps[0]
    for step in steps:
        if int(step["from"]) <= year:
            current = step
        else:
            break
    return current


def rate_for_year(scenario_id: str, key: str, year: int) -> float:
    scen = load_tax_scenarios()["scenarios"][scenario_id]
    return float(_step_for_year(scen[key], year)["value"])


# --- Output models ---------------------------------------------------------


class TaxScenarioSource(BaseModel):
    id: str
    title: str
    url: str
    date: str | None = None


class TaxScenarioYear(BaseModel):
    year: int
    elafgift_dkk_kwh: float = Field(description="Ex VAT")
    energinet_dkk_kwh: float = Field(description="Ex VAT")
    dso_tariff_factor: float
    elafgift_verified: bool
    energinet_verified: bool
    verified: bool = Field(description="True only if every rate used this year is verified")
    savings_dkk: float = Field(description="Headline price-optimized savings this year")


class TaxScenarioStrategy(BaseModel):
    annual_savings_dkk_low: float
    annual_savings_dkk_high: float
    payback_years_low: float | None
    payback_years_high: float | None
    npv_dkk: float
    npv_dkk_high: float


class TaxScenarioResult(BaseModel):
    id: str
    label_da: str
    description_da: str
    hypothetical: bool
    strategies: dict[str, TaxScenarioStrategy]
    years: list[TaxScenarioYear]
    source_ids: list[str]


class TaxScenariosResult(BaseModel):
    version_date: str
    price_level: int
    lifetime_years: int
    battery_price_dkk: float
    scenarios: list[TaxScenarioResult]
    sources: list[TaxScenarioSource]
    note_da: str


NOTE_DA = (
    "Scenarierne genberegner batteriets besparelse med daterede satser for elafgift og "
    "Energinets tariffer (2026-priser, ekskl. moms; moms lægges på). Netselskabets tarif "
    "er uændret. Batteriets drift er den samme i alle scenarier — kun værdien af den "
    "undgåede netkøbte strøm ændres. Satser markeret som ikke verificerede er "
    "skøn eller politiske hypoteser."
)


# --- Computation -------------------------------------------------------------


def _residual_import_kwh(request: SimulationRequest, n: int) -> float:
    """Grid import without a battery (same PV), kWh per reference year."""
    pv = pv_generation(request.pv, n)
    load = consumption_series(request.consumption, n)
    diff = load - pv
    return float(diff[diff > 0].sum())


def reprice_year(
    run: YearRun,
    residual_import_kwh: float,
    base_flat_ex_vat: float,
    scen_flat_ex_vat: float,
    dso_factor: float,
    vat: float,
) -> float:
    """Savings of one simulated year re-priced under a scenario (DKK)."""
    avoided_kwh = residual_import_kwh - run.import_kwh
    tar_base = run.savings_tariff_avoidance_dkk
    dso_part = tar_base - base_flat_ex_vat * vat * avoided_kwh
    tar_scen = dso_factor * dso_part + scen_flat_ex_vat * vat * avoided_kwh
    return run.savings_total_dkk - tar_base + tar_scen


def compute_tax_scenarios(
    request: SimulationRequest, raw: LifetimeRaw | None = None
) -> TaxScenariosResult:
    cfg = load_tax_scenarios()
    raw = raw if raw is not None else simulate_lifetime(request)
    vat = vat_factor()
    en_base = energinet_flat()
    horizon = request.battery.lifetime_years
    rate = request.scenario.discount_rate
    price = request.battery.price_dkk_installed

    n = len(load_spot(request.site.price_area))
    residual = _residual_import_kwh(request, n)

    a_years = raw.years["self_consumption"]
    b_years = raw.years["price_optimized"]
    b_headline = [_blend(b, a, request.scenario.realism_factor) for b, a in zip(b_years, a_years)]
    series = {"self_consumption": (a_years, a_years), "price_optimized": (b_headline, b_years)}

    results: list[TaxScenarioResult] = []
    used_sources: set[str] = set()
    for sid, scen in cfg["scenarios"].items():
        per_year: list[TaxScenarioYear] = []
        repriced: dict[str, tuple[list[float], list[float]]] = {name: ([], []) for name in series}
        src_ids: list[str] = []
        for i in range(horizon):
            year = raw.start_year + i
            steps = {key: _step_for_year(scen[key], year) for key in TIMELINES}
            for step in steps.values():
                if step.get("source") and step["source"] not in src_ids:
                    src_ids.append(step["source"])
            el = float(steps["elafgift_dkk_kwh"]["value"])
            en = float(steps["energinet_dkk_kwh"]["value"])
            f = float(steps["dso_tariff_factor"]["value"])
            base_flat = elafgift_for_year(request.scenario.tax_scenario, year) + en_base
            for name, (headline, upper) in series.items():
                lo, hi = repriced[name]
                lo.append(reprice_year(headline[i], residual, base_flat, el + en, f, vat))
                hi.append(reprice_year(upper[i], residual, base_flat, el + en, f, vat))
            per_year.append(
                TaxScenarioYear(
                    year=year,
                    elafgift_dkk_kwh=el,
                    energinet_dkk_kwh=en,
                    dso_tariff_factor=f,
                    elafgift_verified=steps["elafgift_dkk_kwh"]["verified"],
                    energinet_verified=steps["energinet_dkk_kwh"]["verified"],
                    verified=all(s["verified"] for s in steps.values()),
                    savings_dkk=repriced["price_optimized"][0][-1],
                )
            )
        strategies = {}
        for name, (lo, hi) in repriced.items():
            avg_lo, avg_hi = sum(lo) / horizon, sum(hi) / horizon
            strategies[name] = TaxScenarioStrategy(
                annual_savings_dkk_low=avg_lo,
                annual_savings_dkk_high=avg_hi,
                payback_years_low=payback_years(price, avg_hi, horizon),
                payback_years_high=payback_years(price, avg_lo, horizon),
                npv_dkk=npv(price, lo, rate),
                npv_dkk_high=npv(price, hi, rate),
            )
        used_sources.update(src_ids)
        results.append(
            TaxScenarioResult(
                id=sid,
                label_da=scen["label_da"],
                description_da=" ".join(str(scen["description_da"]).split()),
                hypothetical=bool(scen.get("hypothetical", False)),
                strategies=strategies,
                years=per_year,
                source_ids=src_ids,
            )
        )

    sources = [
        TaxScenarioSource(id=sid, title=s["title"], url=s["url"], date=s.get("date"))
        for sid, s in cfg["sources"].items()
        if sid in used_sources
    ]
    return TaxScenariosResult(
        version_date=str(cfg["meta"]["version_date"]),
        price_level=int(cfg["meta"]["price_level"]),
        lifetime_years=horizon,
        battery_price_dkk=price,
        scenarios=results,
        sources=sources,
        note_da=NOTE_DA,
    )
