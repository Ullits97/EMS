"""Ancillary services via an aggregator: reservation in the dispatch,
capacity revenue, activation energy and the result block (opt-in).

Pipeline (economics.run_simulation hook -> run_ancillary_simulation):

1. the regular result *without* reservation (unchanged code path, cached);
2. the same request *with* the reservation: strategies A, B′ and C run with
   reduced power caps and a narrowed SoC window in the reserved slots
   (`ReservationPlan.dispatch`, `ReservationPlan.limits`), and the expected
   activated energy adds wear (`LifetimeInputs.cycles`);
3. capacity revenue from the reference year's hourly prices (Energi Data
   Service) x reserved MW x (1 - aggregator share) - fixed fee, scaled per year
   by an explicit, labelled price assumption; activation energy valued at the
   household's own prices;
4. per strategy: lost household value (1 - 2) and net gain (3 - lost value).

The result returned is run 1 (headline figures for the battery alone, so they
stay comparable with every other result) plus the `ancillary` block, which
holds run 2 per strategy (with reservation) and the combined figures.
"""

# Explicit compare-and-assign in the hot loop is faster than min()/max() calls.
# ruff: noqa: PLR1730

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from functools import lru_cache

import numpy as np

from .ancillary import (
    AncillaryEffect,
    AncillaryResult,
    Reservation,
    load_ancillary_config,
    resolve_reservation,
)
from .data import STEP_HOURS, _load_series, data_dir
from .format_da import fmt_number, fmt_percent

# Penalty [DKK per storage-side kWh] on SoC outside the reserved window in
# strategy C's dynamic programme (soft constraint; settlement enforces it).
WINDOW_PENALTY_DKK_KWH = 100.0

_DATASETS = {
    "fcr_dk1": "FcrDK1",
    "fcr_d_up_dk2": "FcrNdDK2",
    "fcr_d_down_dk2": "FcrNdDK2",
    "fcr_n_dk2": "FcrNdDK2",
}


def load_capacity_prices(column: str) -> np.ndarray:
    """Capacity price [DKK/MW/h] per 15-min reference slot."""
    cfg = load_ancillary_config()
    return _load_series(cfg.data_file, "fetch_ancillary.py", column).to_numpy()


@lru_cache(maxsize=4)
def _meta_cached(path: str, mtime_ns: int) -> dict:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def load_ancillary_meta() -> dict:
    path = data_dir() / load_ancillary_config().meta_file
    if not path.exists():
        return {}
    return _meta_cached(str(path), path.stat().st_mtime_ns)


def year1_price_scale(column: str, reference_year: int, start_year: int) -> float:
    """Price level of the start year (to date) relative to the reference year
    (yearly averages in ancillary_meta.json); 1.0 when either is missing."""
    avg = load_ancillary_meta().get("yearly_average_dkk_mw_h", {}).get(column, {})
    ref = avg.get(str(reference_year))
    cur = avg.get(str(start_year))
    if not ref or cur is None or ref <= 0:
        return 1.0
    return float(cur) / float(ref)


def price_factors(scale: float, years: int, decline: float, floor: float) -> list[float]:
    """Capacity price vs. the reference year per lifetime year: `scale` in
    year 1, then the excess over `floor` shrinks by `decline` per year."""
    out = []
    g = 1.0
    for _ in range(years):
        out.append(scale * (floor + (1.0 - floor) * g))
        g = g * (1.0 - decline)
    return out


def reserved_mask(index, start_hour: int, end_hour: int, days: str) -> np.ndarray:
    """Reserved slots: local hour in [start, end) (wrapping past midnight) on the chosen days."""
    hours = np.asarray(index.hour)
    if start_hour < end_hour:
        in_hours = (hours >= start_hour) & (hours < end_hour)
    else:
        in_hours = (hours >= start_hour) | (hours < end_hour)
    weekday = np.asarray(index.weekday)
    if days == "weekdays":
        return in_hours & (weekday < 5)
    if days == "weekends":
        return in_hours & (weekday >= 5)
    return in_hours


@dataclass
class SlotLimits:
    """Per-slot dispatch limits of a reserved battery (storage-side SoC levels
    apply to the state *after* the slot; bus-side energy caps per slot)."""

    charge_step: np.ndarray
    discharge_step: np.ndarray
    soc_lo: np.ndarray
    soc_hi: np.ndarray


class ReservationPlan:
    """The reservation of one request, attached to `LifetimeInputs.ancillary`."""

    def __init__(self, life) -> None:
        request = life.request
        spec = request.ancillary
        opts = life.opts
        bat = request.battery
        self.spec = spec
        self.cfg = load_ancillary_config()
        self.eff = math.sqrt(bat.roundtrip_efficiency)
        window = (
            bat.depth_of_discharge
            if opts.soc_window is None
            else opts.soc_window[1] - opts.soc_window[0]
        )
        charge_kw = bat.power_kw if opts.charge_power_kw is None else opts.charge_power_kw
        discharge_kw = bat.power_kw if opts.discharge_power_kw is None else opts.discharge_power_kw
        # Resolved once for the new battery; later years keep C and squeeze the
        # reservoirs into the degraded window (`limits`).
        self.reservation: Reservation = resolve_reservation(
            spec,
            charge_kw,
            discharge_kw,
            bat.capacity_kwh * window,
            self.eff,
            self.cfg.default_power_share,
        )
        self.market = self.reservation.market
        self.mask = reserved_mask(life.index, spec.start_hour, spec.end_hour, spec.days)
        self.count = int(self.mask.sum())
        # Window for the state after slot t: also the next slot's, so the
        # reservoir is in place when a reserved stretch begins.
        nxt = np.append(self.mask[1:], False)
        self.window_mask = self.mask | nxt
        c = self.reservation.reserved_kw
        self.activation_up_kwh = c * self.market.activation_up * STEP_HOURS  # per reserved slot
        self.activation_down_kwh = c * self.market.activation_down * STEP_HOURS
        rte = bat.roundtrip_efficiency
        # Wear: up-activated energy leaves the battery; down-activated energy
        # is stored and delivered later (after the round-trip loss).
        self.extra_discharge_kwh = (
            self.activation_up_kwh * self.count + (self.activation_down_kwh * self.count) * rte
        )
        self._limits: dict[tuple, SlotLimits] = {}

    # ---------------------------------------------------------------- physics

    def limits(self, battery) -> SlotLimits:
        key = (battery.soc_min, battery.soc_max, battery.power_step_kwh, battery.discharge_step_kwh)
        lim = self._limits.get(key)
        if lim is None:
            res = self.reservation
            eff = battery.efficiency
            usable = battery.soc_max - battery.soc_min
            floor = min(res.energy_up_kwh / eff, usable)
            margin = min(res.energy_down_kwh * eff, usable - floor)
            ps = battery.power_step_kwh
            ds = battery.discharge_step_kwh
            mask = self.mask
            wmask = self.window_mask
            lim = SlotLimits(
                charge_step=np.where(mask, max(ps - res.power_down_kw * STEP_HOURS, 0.0), ps),
                discharge_step=np.where(mask, max(ds - res.power_up_kw * STEP_HOURS, 0.0), ds),
                soc_lo=np.where(wmask, battery.soc_min + floor, battery.soc_min),
                soc_hi=np.where(wmask, battery.soc_max - margin, battery.soc_max),
            )
            self._limits[key] = lim
        return lim

    def dispatch(self, ctx, battery, clipped=None):
        """Strategies A/B′ with the reservation: the rules of
        simulate.dispatch_year (same plan, thresholds and budgets) on a plain
        per-slot loop with per-slot power caps and SoC window. Below the
        reservoir floor the battery is topped up from the grid (the
        aggregator's job, booked as grid charging)."""
        from .simulate import DispatchTrace

        lim = self.limits(battery)
        n = ctx.n
        soc0 = soc = battery.soc
        spv = battery.stored_pv
        sgr = battery.stored_grid
        soc_min = battery.soc_min
        eff = battery.efficiency
        ps_l = lim.charge_step.tolist()
        lo_l = lim.soc_lo.tolist()
        hi_l = lim.soc_hi.tolist()
        pvs_l = np.minimum(ctx.pvs, lim.charge_step).tolist()
        res_l = np.minimum(ctx.res, lim.discharge_step).tolist()
        pv_cand = ctx.pv_cand_l
        grid_ok = ctx.grid_ok_l
        dis_cand = ctx.dis_cand_l
        day_of = ctx.day_of_l
        budgets = ctx.budgets
        reserve = ctx.reserve_l
        target = ctx.target_l
        has_reserve = ctx.has_reserve

        rec_t: list[int] = []
        rec_cpv: list[float] = []
        rec_cg: list[float] = []
        rec_d: list[float] = []
        rec_frac: list[float] = []
        rec_soc: list[float] = []
        cur_day = -1
        gb = 0.0
        for t in range(n):
            day = day_of[t]
            if day != cur_day:
                cur_day = day
                gb = budgets[day]
            lo = lo_l[t]
            hi = hi_l[t]
            c_pv = 0.0
            c_g = 0.0
            if pv_cand[t]:
                drawn = pvs_l[t]
                headroom = (hi - soc) / eff
                if headroom < drawn:
                    drawn = headroom
                if drawn > 0.0:
                    stored = drawn * eff
                    soc += stored
                    spv += stored
                    c_pv = drawn
            want = 0.0
            if gb > 0.0 and grid_ok[t]:
                want = (target[t] - (soc - soc_min)) / eff
                if gb < want:
                    want = gb
            need = (lo - soc) / eff  # top up to the reservoir floor
            if need > want:
                want = need
            if want > 0.0:
                drawn = min(want, ps_l[t] - c_pv, (hi - soc) / eff)
                if drawn > 0.0:
                    stored = drawn * eff
                    soc += stored
                    sgr += stored
                    c_g = drawn
                    if gb > 0.0:
                        gb -= drawn
                        if gb < 0.0:
                            gb = 0.0
            if c_pv > 0.0 or c_g > 0.0:
                rec_t.append(t)
                rec_cpv.append(c_pv)
                rec_cg.append(c_g)
                rec_d.append(0.0)
                rec_frac.append(0.0)
                rec_soc.append(soc)
            elif dis_cand[t]:
                usable = soc - soc_min
                keep = lo - soc_min
                if has_reserve and reserve[t] > keep:
                    keep = reserve[t]
                delivered = res_l[t]
                spare = (usable - keep) * eff
                if spare < delivered:
                    delivered = spare
                if delivered > 0.0:
                    drawn = delivered / eff
                    frac = spv / usable
                    soc -= drawn
                    spv -= drawn * frac
                    sgr -= drawn * (1.0 - frac)
                    if spv < 0.0:
                        spv = 0.0
                    if sgr < 0.0:
                        sgr = 0.0
                    rec_t.append(t)
                    rec_cpv.append(0.0)
                    rec_cg.append(0.0)
                    rec_d.append(delivered)
                    rec_frac.append(frac)
                    rec_soc.append(soc)

        battery.soc = soc
        battery.stored_pv = spv
        battery.stored_grid = sgr
        return DispatchTrace(
            t=np.asarray(rec_t, dtype=np.int64),
            c_pv=np.asarray(rec_cpv, dtype=float),
            c_g=np.asarray(rec_cg, dtype=float),
            d=np.asarray(rec_d, dtype=float),
            pv_frac=np.asarray(rec_frac, dtype=float),
            soc_after=np.asarray(rec_soc, dtype=float),
            soc_start=soc0,
            soc_end=soc,
            stored_pv_end=spv,
            stored_grid_end=sgr,
        )

    # -------------------------------------------------------------- economics

    def activation_cost(self, life, prices) -> float:
        """Value of one year's activated energy at the household's prices.

        Activated energy passes the household meter: in a slot where the
        household imports (load > PV) a kWh is worth the buy price, otherwise
        the sell price. Up-activation earns that value, down-activation pays
        it, and the net change of stored energy (losses, asymmetric
        activation) is replaced or used at the average buy price of the
        reserved slots (conservative: full buy price incl. taxes)."""
        mask = self.mask
        if self.count == 0:
            return 0.0
        importing = (life.load - life.pv) > 0.0
        meter = np.where(importing, prices.buy, prices.sell)[mask]
        meter_sum = _seq(meter)
        avg_buy = _seq(prices.buy[mask]) / self.count
        up = self.activation_up_kwh * self.count
        down = self.activation_down_kwh * self.count
        eff = self.eff
        drift = up / eff - down * eff  # storage-side energy to replace (>0) or spare (<0)
        drift_cost = drift / eff * avg_buy if drift > 0.0 else drift * eff * avg_buy
        return (self.activation_down_kwh - self.activation_up_kwh) * meter_sum + drift_cost


def _seq(values: np.ndarray) -> float:
    """Left-to-right float sum (as simulate._seq_sum)."""
    if len(values) == 0:
        return 0.0
    return float(np.cumsum(values)[-1])


# ----------------------------------------------------------------- pipeline


def _hours_da(spec) -> str:
    if spec.start_hour == 0 and spec.end_hour == 24:
        hours = "hele døgnet"
    else:
        hours = f"kl. {spec.start_hour:02d}–{spec.end_hour % 24:02d}"
    days = {"all": "alle dage", "weekdays": "på hverdage", "weekends": "i weekenden"}[spec.days]
    return f"{hours} {days}"


def _assumptions(plan: ReservationPlan, result: AncillaryResult, battery_power: tuple) -> list[str]:
    res = plan.reservation
    mk = plan.market
    spec = plan.spec
    cfg = plan.cfg
    charge_kw, discharge_kw = battery_power
    fee = (
        f" og tager et fast gebyr på {fmt_number(spec.fixed_fee_dkk_yr)} kr./år"
        if spec.fixed_fee_dkk_yr > 0
        else ""
    )
    lines = [
        f"Systemydelser: {mk.label_da} via en aggregator, der samler mange batterier og byder "
        f"dem ind hos Energinet (mindste bud {fmt_number(mk.min_bid_mw, 1)} MW — en husstand "
        f"kan ikke byde selv). {fmt_number(res.reserved_kw, 1)} kW reserveret "
        f"{_hours_da(spec)} ({fmt_number(result.reserved_hours_per_year)} timer/år); "
        f"aggregatoren beholder {fmt_percent(spec.aggregator_share * 100)} af betalingen{fee}.",
        "Systemydelser — reservation: i de reserverede timer må husstandens styring kun lade med "
        f"{fmt_number(max(charge_kw - res.power_down_kw, 0.0), 1)} kW og aflade med "
        f"{fmt_number(max(discharge_kw - res.power_up_kw, 0.0), 1)} kW, og batteriet holder "
        f"{fmt_number(res.energy_up_kwh, 1)} kWh klar til op-regulering og "
        f"{fmt_number(res.energy_down_kwh, 1)} kWh fri plads til ned-regulering (Energinets "
        "krav til effekt og energi, inkl. LER-tillæg). Falder batteriet under det, lades der "
        "op fra nettet. Hovedtallene er uden systemydelser; afsnittet om systemydelser sammenligner "
        "hver styring med og uden reservationen.",
        f"Systemydelser — pris: historiske timepriser for kapacitet i "
        f"{load_ancillary_meta().get('reference_year', '')} (Energi Data Service, "
        f"{_DATASETS.get(mk.price_column, mk.price_column)}), gennemsnit "
        f"{fmt_number(result.capacity_price_avg_dkk_mw_h)} kr./MW/time i de reserverede timer, "
        f"skaleret med {fmt_number(result.year1_price_scale, 2)} til prisniveauet i 2026. "
        f"Antagelse, ikke en prognose: prisen falder derefter {fmt_percent(cfg.annual_decline * 100)} "
        f"om året mod {fmt_percent(cfg.floor_share * 100)} af 2026-niveauet, fordi flere batterier "
        "byder ind; priserne er allerede faldet kraftigt siden 2024.",
        "Systemydelser — aktiveret energi: forventet "
        f"{fmt_percent(mk.activation_up * 100, 2)} op og {fmt_percent(mk.activation_down * 100, 2)} "
        "ned af den reserverede effekt (Energinets belastningsfaktor 2025), ca. "
        f"{fmt_number(result.activation_kwh_up_per_year)} kWh op og "
        f"{fmt_number(result.activation_kwh_down_per_year)} kWh ned om året. Energien går "
        "gennem husstandens måler og er værdisat til husstandens egne priser inkl. afgifter "
        "(forsigtigt skøn); tab og ekstra slid på batteriet er medregnet.",
        "Systemydelser — skat og aftale: indtægten kan være skattepligtig, og skat er ikke "
        "fratrukket. Vilkår (andel, gebyr, binding) varierer mellem aggregatorer; tjek aftalen.",
    ]
    if res.source == "clamped":
        lines.append(
            f"Systemydelser: ønsket {fmt_number(spec.reserved_kw or 0.0, 1)} kW er begrænset til "
            f"{fmt_number(res.reserved_kw, 1)} kW (batteriets effekt og energi)."
        )
    return lines


def run_ancillary_simulation(request, options=None):
    """Regular result (no reservation) plus the `ancillary` comparison block."""
    from .custom_load import echo_request
    from .economics import payback_years, run_simulation
    from .simulate import LifetimeInputs

    base = run_simulation(request.model_copy(update={"ancillary": None}), options)
    core = run_simulation(request, options, ancillary_core=True)

    life = LifetimeInputs(request, options)
    plan: ReservationPlan = life.ancillary
    res = plan.reservation
    spec = plan.spec
    horizon = request.battery.lifetime_years
    rate = request.scenario.discount_rate
    cfg = plan.cfg

    price = load_capacity_prices(plan.market.price_column)[plan.mask]
    mw = res.reserved_kw / 1000.0
    gross_ref = _seq(price * (mw * STEP_HOURS))
    scale = year1_price_scale(plan.market.price_column, life.reference_year, life.start_year)
    factors = price_factors(scale, horizon, cfg.annual_decline, cfg.floor_share)
    revenue = [
        gross_ref * f * (1.0 - spec.aggregator_share) - spec.fixed_fee_dkk_yr for f in factors
    ]
    activation = []
    for k in range(horizon):
        _, _, prices, _, _ = life.year(k)
        activation.append(plan.activation_cost(life, prices))
    net = [r - a for r, a in zip(revenue, activation)]
    net_avg = sum(net) / horizon
    anc_npv = sum(v / (1.0 + rate) ** (k + 1) for k, v in enumerate(net))

    effects = {}
    for name, with_s in core.strategies.items():
        without = base.strategies.get(name)
        if without is None:
            continue
        w1 = without.year1.savings_total_dkk
        r1 = with_s.year1.savings_total_dkk
        wa = without.lifetime.savings_total_dkk / horizon
        ra = with_s.lifetime.savings_total_dkk / horizon
        total_avg = ra + net_avg
        effects[name] = AncillaryEffect(
            savings_without_dkk_year1=w1,
            savings_with_dkk_year1=r1,
            lost_value_dkk_year1=w1 - r1,
            savings_without_dkk_avg=wa,
            savings_with_dkk_avg=ra,
            lost_value_dkk_avg=wa - ra,
            net_gain_dkk_year1=net[0] - (w1 - r1),
            net_gain_dkk_avg=net_avg - (wa - ra),
            total_with_ancillary_dkk_avg=total_avg,
            payback_years_with_ancillary=payback_years(
                request.battery.price_dkk_installed, total_avg, horizon
            ),
            npv_dkk_with_ancillary=with_s.npv_dkk + anc_npv,
            equivalent_full_cycles_avg_without=_deg(without, "equivalent_full_cycles_avg"),
            equivalent_full_cycles_avg_with=_deg(with_s, "equivalent_full_cycles_avg"),
            soh_end_of_life_pct_without=_deg(without, "soh_end_of_life_pct"),
            soh_end_of_life_pct_with=_deg(with_s, "soh_end_of_life_pct"),
        )

    up_year = plan.activation_up_kwh * plan.count
    down_year = plan.activation_down_kwh * plan.count
    block = AncillaryResult(
        market=spec.market,
        label_da=plan.market.label_da,
        direction=plan.market.direction,
        reserved_kw=res.reserved_kw,
        reserved_kw_source=res.source,
        power_up_kw=res.power_up_kw,
        power_down_kw=res.power_down_kw,
        reservoir_up_kwh=res.energy_up_kwh,
        reservoir_down_kwh=res.energy_down_kwh,
        reserved_hours_per_year=plan.count * STEP_HOURS,
        min_bid_mw=plan.market.min_bid_mw,
        aggregator_share=spec.aggregator_share,
        fixed_fee_dkk_yr=spec.fixed_fee_dkk_yr,
        capacity_price_avg_dkk_mw_h=_seq(price) / plan.count if plan.count else 0.0,
        year1_price_scale=scale,
        price_factor_by_year=factors,
        revenue_gross_dkk_year1=gross_ref * factors[0],
        revenue_net_dkk_year1=revenue[0],
        revenue_net_dkk_avg=sum(revenue) / horizon,
        revenue_net_dkk_by_year=revenue,
        activation_kwh_up_per_year=up_year,
        activation_kwh_down_per_year=down_year,
        activation_cost_dkk_year1=activation[0],
        activation_cost_dkk_avg=sum(activation) / horizon,
        ancillary_net_dkk_year1=net[0],
        ancillary_net_dkk_avg=net_avg,
        strategies=effects,
    )
    opts = life.opts
    bat = request.battery
    power = (
        bat.power_kw if opts.charge_power_kw is None else opts.charge_power_kw,
        bat.power_kw if opts.discharge_power_kw is None else opts.discharge_power_kw,
    )
    # Headline figures stay those of the battery alone (comparable with every
    # other result); the block holds the comparison with the reservation.
    return base.model_copy(
        update={
            "assumptions": base.assumptions + _assumptions(plan, block, power),
            "input_echo": echo_request(request),  # eloverblik: series values never echoed
            "ancillary": block,
        }
    )


def _deg(strategy, field: str) -> float | None:
    return None if strategy.degradation is None else getattr(strategy.degradation, field)
