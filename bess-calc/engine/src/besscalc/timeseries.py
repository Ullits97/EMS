"""Year-1 operation time series ("Drift over året"), opt-in.

For every computed strategy (A, B′ and C when `wants_optimal`) this returns
the 15-min series of year 1 at full capacity: PV production, household load,
battery charge split by origin (PV surplus / grid), discharge, stored energy
(SoC), grid import/export and the buy/sell prices. It is a separate,
on-demand product (`POST /api/v1/simulate/timeseries`); `/simulate` is
unchanged.

No re-simulation: year 1's dispatch traces come from the lifetime run
(`timeseries_store`); on a miss only year 1 is dispatched again, from the
cached plans/dispatch contexts (A/B′) or one optimal solve (C).

Units and the per-step energy balance (bus side, as the engine books it):

    pv + import + discharge == load + export + charge_pv + charge_grid
    soc[t] - soc[t-1]       == (charge_pv + charge_grid) * eta - discharge / eta

eta = sqrt(roundtrip efficiency); the difference between bus-side charge and
discharge is the battery's conversion loss.

Compact encoding ("delta-int"): every series is quantized to integers in
`units` (energy in Wh, prices in 1/10 000 kr./kWh) and sent as its first
value followed by step-to-step differences. Quantization keeps the balance
exact in integers: PV and load are rounded first, the PV surplus / residual
load are derived from the rounded values, charge from PV and discharge are
clipped to them, and import/export are derived. SoC is rounded on its own
(the SoC identity then holds to within rounding, < 2 Wh).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .dispatch.optimal import LABEL_DA as OPTIMAL_LABEL_DA
from .dispatch.optimal import NAME as OPTIMAL_NAME
from .engine_options import EngineOptions
from .models import SimulationRequest
from .optimal_lifetime import OptimalSolver, load_optimal_config, wants_optimal
from .simulate import DispatchTrace, LifetimeInputs, dispatch_year, request_strategies
from .reuse import cached_lifetime
from .timeseries_store import lookup_year1
from .wear import simulate_with_wear
from .wear_report import optimal_wear

FORMAT_VERSION = 1
ENERGY_UNIT_KWH = 0.001  # 1 Wh
PRICE_UNIT_DKK = 0.0001  # 0.01 øre
STRATEGY_ORDER = ("self_consumption", "price_optimized", OPTIMAL_NAME)
SHARED_SERIES = ("pv_kwh", "load_kwh", "buy_dkk_kwh", "sell_dkk_kwh")
STRATEGY_SERIES = (
    "charge_pv_kwh",
    "charge_grid_kwh",
    "discharge_kwh",
    "import_kwh",
    "export_kwh",
    "soc_kwh",
)


@dataclass
class StrategyYear:
    """Full-year float series of one strategy (length n)."""

    charge_pv: np.ndarray
    charge_grid: np.ndarray
    discharge: np.ndarray
    imp: np.ndarray
    exp: np.ndarray
    soc: np.ndarray  # stored energy after each step [kWh, incl. the bottom reserve]


def resolve(request: SimulationRequest) -> tuple[SimulationRequest, EngineOptions | None]:
    """(effective request, engine options) exactly as `run_simulation` runs it."""
    if request.advanced is None:
        return request, None
    from .advanced import engine_options, resolve as resolve_advanced

    effective, ctx = resolve_advanced(request)
    options = engine_options(effective, ctx)
    return effective, None if options.is_neutral() else options


def expand_trace(life: LifetimeInputs, trace: DispatchTrace) -> StrategyYear:
    """Per-step series from a dispatch trace (idle steps: battery = 0)."""
    n = life.n
    diff = life.pv - life.load
    pos = diff > 0.0
    pvs = np.where(pos, diff, 0.0)  # as simulate.build_dispatch_context
    res = np.where(pos, 0.0, -diff)
    c_pv = np.zeros(n)
    c_g = np.zeros(n)
    d = np.zeros(n)
    t = trace.t
    c_pv[t] = trace.c_pv
    c_g[t] = trace.c_g
    d[t] = trace.d
    # SoC: the value after the last active step, carried forward.
    last = np.full(n, -1, dtype=np.int64)
    last[t] = np.arange(len(t))
    last = np.maximum.accumulate(last)
    soc_after = np.concatenate([[trace.soc_start], trace.soc_after])
    soc = soc_after[last + 1]
    return StrategyYear(
        charge_pv=c_pv,
        charge_grid=c_g,
        discharge=d,
        imp=res + c_g - d,
        exp=pvs - c_pv,
        soc=soc,
    )


def year1_traces(
    life: LifetimeInputs, names: list[str], options: EngineOptions | None = None
) -> dict[str, DispatchTrace]:
    """Year-1 traces from the store; missing ones are dispatched again (year 1 only).

    The fallback runs exactly what the economics book: B′ at the request's
    wear cost (from the cached lifetime run), C at its DP wear penalty, the
    ancillary reservation when the request has one."""
    out: dict[str, DispatchTrace] = {}
    missing = []
    for name in names:
        trace = lookup_year1(life, name)
        if trace is None:
            missing.append(name)
        else:
            out[name] = trace
    if not missing:
        return out
    # wear-cost hook: B′ dispatches at the wear cost the economics found.
    # A lifetime-cache miss computes the run here, which also fills the store.
    raw = cached_lifetime(life.request, options, simulate_with_wear)
    for name in list(missing):
        trace = lookup_year1(life, name)
        if trace is not None:
            out[name] = trace
            missing.remove(name)
    if not missing:
        return out
    wear = 0.0 if raw.wear is None else raw.wear.wear_dkk_kwh
    delta, plan_id, *_ = life.year(0)
    dispatch = dispatch_year if life.ancillary is None else life.ancillary.dispatch
    for strategy in request_strategies(life.request, life.opts, life.defaults, wear):
        if strategy.name in missing:
            _, ctx = life.plan_and_context(strategy, delta, plan_id)  # cached plans
            out[strategy.name] = dispatch(ctx, life.battery(1.0))
    if OPTIMAL_NAME in missing:
        cfg = load_optimal_config()
        captured: list[DispatchTrace] = []
        OptimalSolver(life, cfg, optimal_wear(cfg, raw.wear)).solve(
            0, 1.0, on_trace=captured.append
        )
        out[OPTIMAL_NAME] = captured[0]
    return out


def computed_strategies(request: SimulationRequest) -> list[str]:
    """Strategies `run_simulation` computes for this (effective) request."""
    names = ["self_consumption", "price_optimized"]
    if wants_optimal(request)[0]:
        names.append(OPTIMAL_NAME)
    return names


def _quantize(x: np.ndarray, unit: float) -> np.ndarray:
    return np.rint(np.asarray(x, dtype=float) / unit).astype(np.int64)


def _delta(q: np.ndarray) -> list[int]:
    return np.diff(q, prepend=0).tolist()


def quantize_balanced(pv: np.ndarray, load: np.ndarray, year: StrategyYear) -> dict[str, np.ndarray]:
    """Integer Wh series whose per-step balance is exact (see module doc)."""
    pv_q = _quantize(pv, ENERGY_UNIT_KWH)
    load_q = _quantize(load, ENERGY_UNIT_KWH)
    pvs_q = np.maximum(pv_q - load_q, 0)
    res_q = np.maximum(load_q - pv_q, 0)
    cpv_q = np.minimum(_quantize(year.charge_pv, ENERGY_UNIT_KWH), pvs_q)
    cg_q = _quantize(year.charge_grid, ENERGY_UNIT_KWH)
    d_q = np.minimum(_quantize(year.discharge, ENERGY_UNIT_KWH), res_q)
    return {
        "charge_pv_kwh": cpv_q,
        "charge_grid_kwh": cg_q,
        "discharge_kwh": d_q,
        "import_kwh": res_q + cg_q - d_q,
        "export_kwh": pvs_q - cpv_q,
        "soc_kwh": _quantize(year.soc, ENERGY_UNIT_KWH),
    }


def decode(series: list[int], unit: float) -> np.ndarray:
    """Inverse of the delta-int encoding (float values)."""
    return np.cumsum(np.asarray(series, dtype=np.int64)) * unit


def _r(x: float, digits: int = 3) -> float:
    return round(float(x), digits)


def year1_timeseries(
    request: SimulationRequest, strategies: list[str] | None = None
) -> dict:
    """The operation-chart payload for a request (see module docstring).

    `strategies` limits the strategies returned (unknown or not computed
    names are ignored); None returns every computed strategy."""
    effective, options = resolve(request)
    life = LifetimeInputs(effective, options)
    names = computed_strategies(effective)
    if strategies is not None:
        names = [s for s in names if s in strategies]
    traces = year1_traces(life, names, options)
    battery = life.battery(1.0)
    _, _, prices, _, _ = life.year(0)
    labels = {
        s.name: s.label_da for s in request_strategies(effective, options, life.defaults)
    }
    labels[OPTIMAL_NAME] = OPTIMAL_LABEL_DA

    pv_q = _quantize(life.pv, ENERGY_UNIT_KWH)
    load_q = _quantize(life.load, ENERGY_UNIT_KWH)
    out_strategies = {}
    for name in STRATEGY_ORDER:
        if name not in traces:
            continue
        year = expand_trace(life, traces[name])
        q = quantize_balanced(life.pv, life.load, year)
        charge = year.charge_pv + year.charge_grid
        losses = charge * (1.0 - battery.efficiency) + year.discharge * (1.0 / battery.efficiency - 1.0)
        discharge_kwh = float(year.discharge.sum())
        out_strategies[name] = {
            "label_da": labels[name],
            "summary": {
                "charge_kwh": _r(charge.sum()),
                "charge_pv_kwh": _r(year.charge_pv.sum()),
                "charge_grid_kwh": _r(year.charge_grid.sum()),
                "discharge_kwh": _r(discharge_kwh),
                "import_kwh": _r(year.imp.sum()),
                "export_kwh": _r(year.exp.sum()),
                "losses_kwh": _r(losses.sum()),
                "equivalent_full_cycles": _r(life.cycles(discharge_kwh, battery), 2),
                "soc_end_kwh": _r(year.soc[-1]),
            },
            "series": {key: _delta(q[key]) for key in STRATEGY_SERIES},
        }
    index = life.index
    payload = {
        "format": FORMAT_VERSION,
        "encoding": "delta-int",
        "units": {"energy_kwh": ENERGY_UNIT_KWH, "price_dkk_kwh": PRICE_UNIT_DKK},
        "start": index[0].isoformat(),
        "timezone": str(index.tz),
        "step_minutes": 15,
        "n": life.n,
        "day_starts": [int(s) for s in life.day_starts],
        "reference_year": life.reference_year,
        "year": life.start_year,
        "battery": {
            "capacity_kwh": _r(battery.capacity_kwh, 6),
            "soc_min_kwh": _r(battery.soc_min, 6),
            "soc_max_kwh": _r(battery.soc_max, 6),
            "charge_power_kw": _r(battery.power_step_kwh * 4.0, 6),
            "discharge_power_kw": _r(battery.discharge_step_kwh * 4.0, 6),
            "roundtrip_efficiency": _r(battery.efficiency**2, 6),
        },
        "totals": {"pv_kwh": _r(life.pv.sum()), "load_kwh": _r(life.load.sum())},
        "series": {
            "pv_kwh": _delta(pv_q),
            "load_kwh": _delta(load_q),
            "buy_dkk_kwh": _delta(_quantize(prices.buy, PRICE_UNIT_DKK)),
            "sell_dkk_kwh": _delta(_quantize(prices.sell, PRICE_UNIT_DKK)),
        },
        "strategies": out_strategies,
    }
    if life.ancillary is not None:  # ancillary hook: the series show the reserved dispatch
        payload["ancillary"] = ancillary_info(life.ancillary)
    return payload


def ancillary_info(plan) -> dict:
    """What the chart needs to say about an ancillary reservation. Activated
    energy is an expected value per reserved slot (booked as cost and wear in
    `ancillary_sim`), not part of the per-step series."""
    return {
        "reserved_kw": _r(plan.reservation.reserved_kw, 6),
        "reserved_hours": _r(plan.count * 0.25, 2),
        "activation_up_kwh": _r(plan.activation_up_kwh * plan.count),
        "activation_down_kwh": _r(plan.activation_down_kwh * plan.count),
    }
