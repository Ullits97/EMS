"""Optional "Alternativer til et batteri" analysis.

A fair calculator should say when cheaper flexibility beats a battery. Given
the household's load components (EV charging and/or heat pump, taken from the
same component split that builds the consumption series) and the spot+tariff
buy price, this module computes:

1. Price-smart EV charging: each charging session's energy is moved to the
   cheapest 15-min slots inside a plug-in window (default 17-07), capped by
   the charger power. Every noon-to-noon period keeps its energy, and no EV
   energy is ever placed outside the window.
2. Price-smart heat pump: a limited share (default 25%) of each slot's
   heat-pump energy may move up to N hours (default 3) within the same local
   day (thermal inertia), capped per receiving slot. Daily energy is kept.
3. The battery on top: the regular lifetime simulation is re-run on the
   flexibility-shifted load (`simulate_lifetime(..., load_override=...)`,
   whose caches are keyed on a digest of the overriding load), giving the
   battery's remaining value once the cheap flexibility is used.

Savings are grid-cost differences (same PV, no battery) averaged over the
battery's lifetime years, with each year's prices from the same
LifetimeContext as the main simulation (tax timeline and escalation). The
high end assumes perfect day-ahead information and full flexibility; the low
end is scaled by the scenario realism factor and a per-alternative
availability factor.

Only runs when SimulationRequest.include_flex_alternatives is true; nothing
here is touched otherwise, so existing outputs are unchanged. Texts come from
texts.py (Danish `*_da` fields always, the plain fields in the requested
language).
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .components.consumption import _component, load_split
from .data import STEP_HOURS, _load_yaml
from .flex_models import FlexAlternativesResult, FlexOption
from .models import ConsumptionSpec, SimulationRequest, StrategyEconomics
from .simulate import LifetimeContext, _day_start_indices, baseline_cost, simulate_lifetime
from .texts import DEFAULT_LANGUAGE, format_number, normalize_language, text


def load_flex_config() -> dict:
    return _load_yaml("flex_alternatives.yaml")


# --- load components ---------------------------------------------------------


@dataclass
class LoadComponents:
    """Per-step household load split into components [kWh]; sums to the load."""

    base: np.ndarray
    ev: np.ndarray | None  # None when the profile has no EV
    hp: np.ndarray | None  # None when the profile has no heat pump

    @property
    def total(self) -> np.ndarray:
        out = self.base.copy()
        if self.ev is not None:
            out = out + self.ev
        if self.hp is not None:
            out = out + self.hp
        return out


def split_load_components(spec: ConsumptionSpec, n_steps: int) -> LoadComponents | None:
    """Split the household load into base / EV / heat-pump parts.

    Uses the same component split as components.consumption.consumption_series
    (load_split + normalized component profiles, same final scaling), so the
    parts sum to the simulated load. Returns None for own meter data, which
    cannot be decomposed, so callers report "not applicable".
    """
    if getattr(spec, "consumption_series", None) is not None:
        return None
    split = load_split(spec)
    base = split.base_kwh * _component("base", n_steps)
    ev = split.ev_kwh * _component(f"ev_{spec.ev_charging}", n_steps) if split.ev_kwh > 0 else None
    hp = split.hp_kwh * _component("hp", n_steps) if split.hp_kwh > 0 else None
    total = base + (ev if ev is not None else 0.0) + (hp if hp is not None else 0.0)
    scale = spec.annual_kwh / total.sum()
    return LoadComponents(
        base=base * scale,
        ev=None if ev is None else ev * scale,
        hp=None if hp is None else hp * scale,
    )


# --- EV: shift within the plug-in window --------------------------------------


def ev_window_mask(index: pd.DatetimeIndex, start_hour: int, end_hour: int) -> np.ndarray:
    """True for slots inside the (local-time) plug-in window, which may cross midnight."""
    hours = index.hour.to_numpy()
    if start_hour > end_hour:
        return (hours >= start_hour) | (hours < end_hour)
    return (hours >= start_hour) & (hours < end_hour)


def noon_period_starts(index: pd.DatetimeIndex) -> np.ndarray:
    """Slot indices where each noon-to-noon period begins (first period starts at 0).

    A plug-in window that crosses midnight lies entirely inside one such
    period, so "same energy per period" is the EV's daily-energy invariant.
    """
    noon = np.flatnonzero((index.hour.to_numpy() == 12) & (index.minute.to_numpy() == 0))
    return np.unique(np.concatenate([[0], noon])).astype(int)


def shift_ev_charging(
    ev: np.ndarray,
    buy: np.ndarray,
    index: pd.DatetimeIndex,
    start_hour: int,
    end_hour: int,
    charger_power_kw: float,
    step_hours: float = STEP_HOURS,
) -> np.ndarray:
    """Move each period's in-window EV energy to its cheapest window slots.

    Energy outside the window is left where it is. If a period's energy
    cannot fit under the charger cap, that period is left unchanged.
    """
    window = ev_window_mask(index, start_hour, end_hour)
    cap = charger_power_kw * step_hours
    out = ev.copy()
    bounds = list(noon_period_starts(index)) + [len(ev)]
    for lo, hi in zip(bounds[:-1], bounds[1:]):
        slots = lo + np.flatnonzero(window[lo:hi])
        if len(slots) == 0:
            continue
        energy = float(ev[slots].sum())
        if energy <= 0.0 or energy > cap * len(slots):
            continue
        order = slots[np.argsort(buy[slots], kind="stable")]
        n_full = int(energy // cap)
        new = np.zeros(len(slots))
        new[:n_full] = cap
        if n_full < len(slots):
            new[n_full] = energy - n_full * cap
        out[slots] = 0.0
        out[order] = new
    return out


# --- Heat pump: shift a share by up to N hours within the day ------------------


def shift_heat_pump(
    hp: np.ndarray,
    buy: np.ndarray,
    day_starts: np.ndarray,
    flexible_share: float,
    max_shift_slots: int,
    max_boost_factor: float,
    min_gain_dkk_kwh: float = 0.0,
) -> np.ndarray:
    """Greedy per-day shift of the flexible heat-pump share to cheaper nearby slots.

    Origins are processed from the most expensive slot down; each moves its
    flexible energy to the cheapest slots within +/- max_shift_slots (same
    local day), as long as the price is lower by at least min_gain and the
    receiving slot has boost headroom left (strictly cheaper even when
    min_gain is 0). Daily energy is conserved exactly.
    """
    out = hp.astype(float).copy()
    bounds = [int(s) for s in day_starts] + [len(hp)]
    for lo, hi in zip(bounds[:-1], bounds[1:]):
        prices = buy[lo:hi].tolist()
        orig = hp[lo:hi].tolist()
        day = out[lo:hi].tolist()
        room = [max_boost_factor * x for x in orig]
        m = hi - lo
        for i in sorted(range(m), key=lambda k: -prices[k]):
            flex = flexible_share * orig[i]
            if flex <= 0.0:
                continue
            room[i] = 0.0  # a slot that gives energy away does not also receive
            a, b = max(0, i - max_shift_slots), min(m, i + max_shift_slots + 1)
            for j in sorted(range(a, b), key=lambda k: prices[k]):
                if prices[j] >= prices[i] - min_gain_dkk_kwh or flex <= 0.0:
                    break
                mv = min(flex, room[j])
                if mv <= 0.0:
                    continue
                day[i] -= mv
                day[j] += mv
                room[j] -= mv
                flex -= mv
        out[lo:hi] = day
    return out


# --- economics ---------------------------------------------------------------


def _avg_savings(
    life: LifetimeContext, pv: np.ndarray, before: np.ndarray, after: np.ndarray
) -> float:
    """Lifetime-average grid-cost saving (same PV, no battery) of `after` vs
    `before`, each year priced exactly as in the main simulation."""
    years = life.request.battery.lifetime_years
    total = 0.0
    for offset in range(years):
        prices = life.prices(offset)
        total += baseline_cost(pv, before, prices) - baseline_cost(pv, after, prices)
    return total / years


def _payback(cost: float, savings: float, horizon: int) -> float | None:
    from .economics import payback_years

    return payback_years(cost, savings, horizon)


@dataclass
class _Row:
    """Numbers of one flexibility option (texts are rendered per language)."""

    cost: float
    low: float
    high: float
    moved_kwh: float
    annual_kwh: float = 0.0


@dataclass
class _Analysis:
    """Language-independent outcome of the analysis."""

    request: SimulationRequest
    battery_alone: StrategyEconomics
    reason: str | None = None  # "meter_data" | "no_flex" when not applicable
    has_ev: bool = False
    has_hp: bool = False
    ev: _Row | None = None
    hp: _Row | None = None
    after: StrategyEconomics | None = None
    cfg: dict = field(default_factory=dict)


def _analyse(request: SimulationRequest, battery_alone: StrategyEconomics) -> _Analysis:
    cfg = load_flex_config()
    out = _Analysis(request=request, battery_alone=battery_alone, cfg=cfg)
    life = LifetimeContext(request)
    index = life.spot.index
    parts = split_load_components(request.consumption, life.n)
    if parts is None:
        out.reason = "meter_data"
        return out
    out.has_ev, out.has_hp = parts.ev is not None, parts.hp is not None
    if not (out.has_ev or out.has_hp):
        out.reason = "no_flex"
        return out

    ev_cfg, hp_cfg = cfg["ev"], cfg["heat_pump"]
    realism = request.scenario.realism_factor
    # Within-day price rankings use year-1 prices (later years shift the level).
    buy = life.year1_prices.buy
    pv = life.pv
    load = parts.total
    shifted = load.copy()

    if parts.ev is not None:
        ev_new = shift_ev_charging(
            parts.ev,
            buy,
            index,
            int(ev_cfg["plug_in_start_hour"]),
            int(ev_cfg["plug_in_end_hour"]),
            float(ev_cfg["charger_power_kw"]),
        )
        high = _avg_savings(life, pv, load, load - parts.ev + ev_new)
        out.ev = _Row(
            cost=float(ev_cfg["cost_dkk"]),
            low=high * realism * float(ev_cfg["availability_factor"]),
            high=high,
            moved_kwh=float(np.maximum(ev_new - parts.ev, 0.0).sum()),
            annual_kwh=float(parts.ev.sum()),
        )
        shifted = shifted - parts.ev + ev_new

    if parts.hp is not None:
        hp_new = shift_heat_pump(
            parts.hp,
            buy,
            _day_start_indices(index),
            float(hp_cfg["flexible_share"]),
            int(hp_cfg["max_shift_hours"]) * 4,
            float(hp_cfg["max_boost_factor"]),
            float(hp_cfg.get("min_gain_dkk_kwh", 0.0)),
        )
        high = _avg_savings(life, pv, load, load - parts.hp + hp_new)
        out.hp = _Row(
            cost=float(hp_cfg["cost_dkk"]),
            low=high * realism * float(hp_cfg["availability_factor"]),
            high=high,
            moved_kwh=float(np.maximum(hp_new - parts.hp, 0.0).sum()),
            annual_kwh=float(parts.hp.sum()),
        )
        shifted = shifted - parts.hp + hp_new

    # (3) battery on top of the shifted load: the regular lifetime run (real
    # dispatch, degradation and caches), with the same blending as the result.
    from .economics import _blend, _strategy_economics

    raw = simulate_lifetime(request, load_override=shifted)
    a_years = raw.years["self_consumption"]
    b_years = raw.years["price_optimized"]
    b_headline = [_blend(b, a, realism) for b, a in zip(b_years, a_years)]
    out.after = _strategy_economics(
        "price_optimized",
        battery_alone.label_da,
        b_headline,
        b_years,
        request,
        raw.aging["price_optimized"],
    )
    return out


# --- rendering ------------------------------------------------------------------


def _render(a: _Analysis, language: str) -> FlexAlternativesResult:
    """All texts of the result in one language (numbers from `a`)."""
    lang = normalize_language(language)
    request = a.request
    horizon = request.battery.lifetime_years
    realism = request.scenario.realism_factor
    cfg = a.cfg
    ev_cfg, hp_cfg = cfg["ev"], cfg["heat_pump"]

    def t(key: str, **values: object) -> str:
        return text(lang, key, **values)

    def kr(v: float) -> str:
        return format_number(lang, round(v))

    def interval(lo: float, hi: float) -> str:
        if abs(hi - lo) < 50:
            return t("fx_interval_approx", value=kr(lo))
        return t("fx_interval", low=kr(lo), high=kr(hi))

    def option(
        key: str,
        label: str,
        note: str,
        cost: float,
        low: float,
        high: float,
        moved: float | None = None,
    ) -> FlexOption:
        return FlexOption(
            key=key,
            label_da=label,
            label=label,
            applicable=True,
            note_da=note,
            note=note,
            cost_dkk=cost,
            annual_savings_dkk_low=low,
            annual_savings_dkk_high=high,
            payback_years_low=_payback(cost, high, horizon),
            payback_years_high=_payback(cost, low, horizon),
            shifted_kwh_per_year=moved,
        )

    def not_applicable(key: str, label: str, reason: str) -> FlexOption:
        return FlexOption(
            key=key,
            label_da=label,
            label=label,
            applicable=False,
            note_da=reason,
            note=reason,
            cost_dkk=0.0,
            annual_savings_dkk_low=0.0,
            annual_savings_dkk_high=0.0,
            payback_years_low=None,
            payback_years_high=None,
        )

    bat = a.battery_alone
    battery_label = t("fx_battery_label", name=request.battery.name)
    battery_note = t("fx_battery_note")
    battery_row = FlexOption(
        key="battery_alone",
        label_da=battery_label,
        label=battery_label,
        applicable=True,
        note_da=battery_note,
        note=battery_note,
        cost_dkk=request.battery.price_dkk_installed,
        annual_savings_dkk_low=bat.annual_savings_dkk_low,
        annual_savings_dkk_high=bat.annual_savings_dkk_high,
        payback_years_low=bat.payback_years_low,
        payback_years_high=bat.payback_years_high,
    )

    ev_label, hp_label = t("fx_ev_label"), t("fx_hp_label")
    if a.reason is not None:
        why = t("fx_meter_data") if a.reason == "meter_data" else None
        summary = t("fx_summary_meter_data") if why else t("fx_summary_not_applicable")
        return FlexAlternativesResult(
            applicable=False,
            ev_smart_charging=not_applicable("ev_smart_charging", ev_label, why or t("fx_no_ev")),
            heat_pump_smart_control=not_applicable(
                "heat_pump_smart_control", hp_label, why or t("fx_no_hp")
            ),
            battery_alone=battery_row,
            summary_da=summary,
            summary=summary,
            assumptions=[t("fx_assumption_not_applicable")],
        )

    ev_start, ev_end = int(ev_cfg["plug_in_start_hour"]), int(ev_cfg["plug_in_end_hour"])
    share = float(hp_cfg["flexible_share"])
    hours = int(hp_cfg["max_shift_hours"])
    boost = float(hp_cfg["max_boost_factor"])
    names: list[str] = []
    assumptions: list[str] = []
    rows: list[_Row] = []
    if a.ev is not None:
        ev_row = option(
            "ev_smart_charging",
            ev_label,
            t("fx_ev_note", start=f"{ev_start:02d}", end=f"{ev_end:02d}"),
            a.ev.cost,
            a.ev.low,
            a.ev.high,
            a.ev.moved_kwh,
        )
        names.append(t("fx_name_ev"))
        rows.append(a.ev)
        assumptions.append(
            t(
                "fx_ev_assumption",
                kwh=kr(a.ev.annual_kwh),
                start=f"{ev_start:02d}",
                end=f"{ev_end:02d}",
                kw=format_number(lang, float(ev_cfg["charger_power_kw"]), 1),
            )
        )
    else:
        ev_row = not_applicable("ev_smart_charging", ev_label, t("fx_no_ev"))
    if a.hp is not None:
        hp_row = option(
            "heat_pump_smart_control",
            hp_label,
            t("fx_hp_note", share=f"{share * 100:.0f}", hours=hours),
            a.hp.cost,
            a.hp.low,
            a.hp.high,
            a.hp.moved_kwh,
        )
        names.append(t("fx_name_hp"))
        rows.append(a.hp)
        assumptions.append(
            t(
                "fx_hp_assumption",
                share=f"{share * 100:.0f}",
                kwh=kr(a.hp.annual_kwh),
                hours=hours,
                boost=f"{boost * 100:.0f}",
            )
        )
    else:
        hp_row = not_applicable("heat_pump_smart_control", hp_label, t("fx_no_hp"))

    what = t("fx_join_and").join(names)
    costs = sum(r.cost for r in rows)
    flex_low = sum(r.low for r in rows)
    flex_high = sum(r.high for r in rows)
    flex_total = None
    if len(rows) > 1:
        flex_total = option(
            "flex_total",
            t("fx_total_label"),
            t("fx_total_note"),
            costs,
            flex_low,
            flex_high,
            sum(r.moved_kwh for r in rows),
        )

    after = a.after
    after_label = t("fx_after_label")
    after_note = t("fx_after_note", what=what)
    after_row = FlexOption(
        key="battery_after_flex",
        label_da=after_label,
        label=after_label,
        applicable=True,
        note_da=after_note,
        note=after_note,
        cost_dkk=request.battery.price_dkk_installed,
        annual_savings_dkk_low=after.annual_savings_dkk_low,
        annual_savings_dkk_high=after.annual_savings_dkk_high,
        payback_years_low=after.payback_years_low,
        payback_years_high=after.payback_years_high,
    )

    def mid(lo: float, hi: float) -> float:
        return (lo + hi) / 2.0

    bat_mid = mid(battery_row.annual_savings_dkk_low, battery_row.annual_savings_dkk_high)
    after_mid = mid(after_row.annual_savings_dkk_low, after_row.annual_savings_dkk_high)
    flex_mid = mid(flex_low, flex_high)
    retained = round(100.0 * after_mid / bat_mid, 1) if bat_mid > 0 else None
    denom = flex_mid + max(after_mid, 0.0)
    flex_share = round(100.0 * flex_mid / denom, 1) if denom > 0 else None
    threshold = float(cfg.get("flex_captures_most_threshold", 0.5))
    captures_most = flex_share is not None and flex_share >= threshold * 100.0

    cost_txt = t("fx_cost_none") if costs <= 0 else t("fx_cost_some", cost=kr(costs))
    summary = t(
        "fx_summary",
        what=what,
        flex=interval(flex_low, flex_high),
        cost=cost_txt,
        battery=interval(battery_row.annual_savings_dkk_low, battery_row.annual_savings_dkk_high),
        price=kr(request.battery.price_dkk_installed),
        after=interval(after_row.annual_savings_dkk_low, after_row.annual_savings_dkk_high),
    )
    if captures_most:
        summary += t(
            "fx_captures_most",
            share=f"{flex_share:.0f}",
            what=what,
            after=kr(max(after_mid, 0.0)),
        )
    elif retained is not None and retained >= 100.0:
        summary += t("fx_complements", what=what)
    elif retained is not None:
        summary += t("fx_retains", retained=f"{retained:.0f}", what=what)

    flex_payback = _payback(costs, flex_low, horizon)
    if flex_payback is not None and (
        battery_row.payback_years_high is None or flex_payback < battery_row.payback_years_high / 2
    ):
        summary += t("fx_payback_first")

    assumptions += [
        t(
            "fx_range",
            realism=format_number(lang, realism, 2),
            ev_avail=format_number(lang, float(ev_cfg["availability_factor"]), 2),
            hp_avail=format_number(lang, float(hp_cfg["availability_factor"]), 2),
        ),
        t("fx_profile_source", profile=request.consumption.profile),
        t(
            "fx_costs",
            ev_cost=kr(float(ev_cfg["cost_dkk"])),
            hp_cost=kr(float(hp_cfg["cost_dkk"])),
            horizon=horizon,
        ),
        t("fx_comparison"),
    ]

    return FlexAlternativesResult(
        applicable=True,
        ev_smart_charging=ev_row,
        heat_pump_smart_control=hp_row,
        flex_total=flex_total,
        battery_alone=battery_row,
        battery_after_flex=after_row,
        battery_value_retained_pct=retained,
        flex_share_of_value_pct=flex_share,
        flex_captures_most_value=captures_most,
        summary_da=summary,
        summary=summary,
        assumptions=assumptions,
    )


_OPTION_FIELDS = (
    "ev_smart_charging",
    "heat_pump_smart_control",
    "flex_total",
    "battery_alone",
    "battery_after_flex",
)


def compute_flex_alternatives(
    request: SimulationRequest,
    battery_alone: StrategyEconomics,
    language: str = DEFAULT_LANGUAGE,
) -> FlexAlternativesResult:
    """Full analysis; `battery_alone` is the price-optimized result on the
    original load. `*_da` fields are Danish, the others in `language`."""
    analysis = _analyse(request, battery_alone)
    result = _render(analysis, language)
    if normalize_language(language) == "da":
        return result
    da = _render(analysis, "da")
    update: dict = {"summary_da": da.summary_da}
    for name in _OPTION_FIELDS:
        row, row_da = getattr(result, name), getattr(da, name)
        if row is not None:
            update[name] = row.model_copy(
                update={"label_da": row_da.label_da, "note_da": row_da.note_da}
            )
    return result.model_copy(update=update)
