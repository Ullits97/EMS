"""Optional "Alternativer til et batteri" analysis.

A fair calculator should say when cheaper flexibility beats a battery. Given
the household's load components (EV charging and/or heat pump, recovered
from the bundled standard profile) and the spot+tariff buy price, this module
computes:

1. Price-smart EV charging: each charging session's energy is moved to the
   cheapest 15-min slots inside a plug-in window (default 17-07), capped by
   the charger power. Every noon-to-noon period keeps its energy, and no EV
   energy is ever placed outside the window.
2. Price-smart heat pump: a limited share (default 25%) of each slot's
   heat-pump energy may move up to N hours (default 3) within the same local
   day (thermal inertia), capped per receiving slot. Daily energy is kept.
3. The battery on top: the regular lifetime simulation is re-run on the
   flexibility-shifted load (via the `load_override` hook in simulate.py),
   giving the battery's remaining value once the cheap flexibility is used.

Savings are grid-cost differences (same PV, no battery) over the battery's
lifetime with the year-indexed tax timeline. The high end assumes perfect
day-ahead information and full flexibility; the low end is scaled by the
scenario realism factor and a per-alternative availability factor.

Only runs when SimulationRequest.include_flex_alternatives is true; nothing
here is touched otherwise, so existing outputs are unchanged.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .components.consumption import consumption_series
from .components.pv import pv_generation
from .data import _load_yaml, load_consumption_profile, load_defaults, load_spot
from .flex_models import FlexAlternativesResult, FlexOption
from .models import ConsumptionSpec, SimulationRequest, StrategyEconomics
from .prices import PriceSet, build_prices, elafgift_for_year, vat_factor
from .simulate import _day_start_indices, baseline_cost, simulate_lifetime

SPLIT_TOLERANCE = 1e-9  # relative, for the profile-split self-check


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


def _block_shape(
    profile: str, weight_block: float, weight_base: float, base: np.ndarray
) -> np.ndarray:
    """Recover a normalized add-on block from a base+block profile column."""
    combined = load_consumption_profile(profile).to_numpy(dtype=float)
    return (combined * (weight_base + weight_block) - weight_base * base) / weight_block


def split_load_components(
    spec: ConsumptionSpec, n_steps: int, cfg: dict | None = None
) -> LoadComponents | None:
    """Split the scaled household load into base / EV / heat-pump parts.

    The synthetic profiles are weighted sums of normalized blocks (see
    ingestion/build_consumption.py), so the EV and heat-pump blocks can be
    recovered exactly from the bundled columns. Returns None if the bundled
    profiles do not decompose cleanly (e.g. replaced by empirical data), so
    callers report "not applicable" rather than guessing.
    """
    cfg = cfg or load_flex_config()
    w = cfg["profile_blocks_kwh"]
    wb, we, wh = float(w["base"]), float(w["ev"]), float(w["hp"])
    has_ev = "ev" in spec.profile
    has_hp = "hp" in spec.profile

    load = consumption_series(spec, n_steps)
    if not (has_ev or has_hp):
        return LoadComponents(base=load, ev=None, hp=None)

    base_n = load_consumption_profile("base").to_numpy(dtype=float)
    base_n = base_n / base_n.sum()
    total_w = wb + (we if has_ev else 0.0) + (wh if has_hp else 0.0)
    scale = spec.annual_kwh / total_w

    ev = hp = None
    if has_ev:
        ev = scale * we * _block_shape("base_ev", we, wb, base_n)
    if has_hp:
        hp = scale * wh * _block_shape("base_hp", wh, wb, base_n)
    base = load - (ev if ev is not None else 0.0) - (hp if hp is not None else 0.0)

    tol = SPLIT_TOLERANCE * max(float(load.max()), 1.0) * 1e3
    expected_base = scale * wb * base_n
    for part in (ev, hp, base):
        if part is not None and float(part.min()) < -tol:
            return None
    if float(np.abs(base - expected_base).max()) > tol:
        return None
    # Zero float residue so every component is a physical (non-negative) load
    # and slots without EV/heat-pump activity hold exactly zero.
    def clean(a: np.ndarray | None) -> np.ndarray | None:
        return None if a is None else np.where(a > tol, a, 0.0)

    ev, hp = clean(ev), clean(hp)
    base = load - (ev if ev is not None else 0.0) - (hp if hp is not None else 0.0)
    return LoadComponents(base=base, ev=ev, hp=hp)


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
    step_hours: float = 0.25,
) -> np.ndarray:
    """Move each period's in-window EV energy to its cheapest window slots.

    Energy outside the window (none for the bundled profiles) is left where
    it is. If a period's energy cannot fit under the charger cap, that period
    is left unchanged.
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


def _lifetime_prices(
    request: SimulationRequest, spot: pd.Series, start_year: int
) -> tuple[PriceSet, list[float]]:
    """Year-1 prices plus each lifetime year's buy-price shift from the
    year-indexed elafgift (mirrors simulate_lifetime: sell side unchanged)."""
    tax = request.scenario.tax_scenario
    year1 = build_prices(spot, request.site, tax, start_year)
    el1 = elafgift_for_year(tax, start_year)
    vat = vat_factor()
    deltas = [
        (elafgift_for_year(tax, start_year + offset) - el1) * vat
        for offset in range(request.battery.lifetime_years)
    ]
    return year1, deltas


def _avg_savings(
    pv: np.ndarray, before: np.ndarray, after: np.ndarray, year1: PriceSet, deltas: list[float]
) -> float:
    """Lifetime-average grid-cost saving (same PV, no battery) of `after` vs `before`.

    A constant buy-price shift d changes a year's cost by d * imported kWh,
    so every year follows exactly from the year-1 cost and the import delta.
    """
    saving_y1 = baseline_cost(pv, before, year1) - baseline_cost(pv, after, year1)
    d_import = float(np.maximum(before - pv, 0.0).sum() - np.maximum(after - pv, 0.0).sum())
    return saving_y1 + d_import * sum(deltas) / len(deltas)


def _payback(cost: float, savings: float, horizon: int) -> float | None:
    from .economics import payback_years

    return payback_years(cost, savings, horizon)


def _kr(v: float) -> str:
    return f"{round(v):,}".replace(",", ".")


def _num(v: float, decimals: int = 2) -> str:
    return f"{v:.{decimals}f}".replace(".", ",")


def _interval(lo: float, hi: float) -> str:
    if abs(hi - lo) < 50:
        return f"ca. {_kr(lo)} kr./år"
    return f"{_kr(lo)}–{_kr(hi)} kr./år"


def _option(
    key: str,
    label: str,
    note: str,
    cost: float,
    low: float,
    high: float,
    horizon: int,
    shifted_kwh: float | None = None,
) -> FlexOption:
    return FlexOption(
        key=key,
        label_da=label,
        applicable=True,
        note_da=note,
        cost_dkk=cost,
        annual_savings_dkk_low=low,
        annual_savings_dkk_high=high,
        payback_years_low=_payback(cost, high, horizon),
        payback_years_high=_payback(cost, low, horizon),
        shifted_kwh_per_year=shifted_kwh,
    )


def _not_applicable(key: str, label: str, reason: str) -> FlexOption:
    return FlexOption(
        key=key,
        label_da=label,
        applicable=False,
        note_da=reason,
        cost_dkk=0.0,
        annual_savings_dkk_low=0.0,
        annual_savings_dkk_high=0.0,
        payback_years_low=None,
        payback_years_high=None,
    )


EV_LABEL = "Prisstyret opladning af elbil"
HP_LABEL = "Prisstyret varmepumpe"
TOTAL_LABEL = "Elbil og varmepumpe prisstyret"
AFTER_LABEL = "Batteri oven i prisstyret forbrug"


def compute_flex_alternatives(
    request: SimulationRequest, battery_alone: StrategyEconomics
) -> FlexAlternativesResult:
    """Full analysis; `battery_alone` is the price-optimized result on the original load."""
    cfg = load_flex_config()
    ev_cfg, hp_cfg = cfg["ev"], cfg["heat_pump"]
    ev_start, ev_end = int(ev_cfg["plug_in_start_hour"]), int(ev_cfg["plug_in_end_hour"])
    ev_kw = float(ev_cfg["charger_power_kw"])
    horizon = request.battery.lifetime_years
    realism = request.scenario.realism_factor

    battery_row = FlexOption(
        key="battery_alone",
        label_da=f"Batteri alene ({request.battery.name})",
        applicable=True,
        note_da="Prisoptimeret styring på dit nuværende forbrug.",
        cost_dkk=request.battery.price_dkk_installed,
        annual_savings_dkk_low=battery_alone.annual_savings_dkk_low,
        annual_savings_dkk_high=battery_alone.annual_savings_dkk_high,
        payback_years_low=battery_alone.payback_years_low,
        payback_years_high=battery_alone.payback_years_high,
    )

    spot = load_spot(request.site.price_area)
    index = spot.index
    n = len(index)
    parts = split_load_components(request.consumption, n, cfg)

    no_ev = "Din forbrugsprofil indeholder ingen elbil."
    no_hp = "Din forbrugsprofil indeholder ingen varmepumpe."
    if parts is None:
        reason = "Forbrugsprofilen kan ikke opdeles i elbil/varmepumpe."
        ev_na = _not_applicable("ev_smart_charging", EV_LABEL, reason)
        hp_na = _not_applicable("heat_pump_smart_control", HP_LABEL, reason)
    else:
        ev_na = (
            None if parts.ev is not None
            else _not_applicable("ev_smart_charging", EV_LABEL, no_ev)
        )
        hp_na = (
            None if parts.hp is not None
            else _not_applicable("heat_pump_smart_control", HP_LABEL, no_hp)
        )
    if parts is None or (parts.ev is None and parts.hp is None):
        return FlexAlternativesResult(
            applicable=False,
            ev_smart_charging=ev_na,
            heat_pump_smart_control=hp_na,
            battery_alone=battery_row,
            summary_da=(
                "Din forbrugsprofil indeholder hverken elbil eller varmepumpe, så der er "
                "intet fleksibelt forbrug at flytte. Sammenligningen er ikke relevant for dig."
            ),
            assumptions=[
                "Alternativer til et batteri: prisstyring af elbil og varmepumpe vurderes kun, "
                "når forbrugsprofilen indeholder dem."
            ],
        )

    start_year = int(load_defaults()["start_year"])
    year1, deltas = _lifetime_prices(request, spot, start_year)
    buy = year1.buy  # within-day rankings are year-invariant (constant elafgift shift)
    pv = pv_generation(request.pv, n)
    load = parts.total

    shifted = load.copy()
    ev_row = ev_na
    hp_row = hp_na
    lows: list[float] = []
    highs: list[float] = []
    costs = 0.0
    names: list[str] = []
    assumptions: list[str] = []

    if parts.ev is not None:
        ev_new = shift_ev_charging(
            parts.ev,
            buy,
            index,
            ev_start,
            ev_end,
            ev_kw,
        )
        after = load - parts.ev + ev_new
        high = _avg_savings(pv, load, after, year1, deltas)
        low = high * realism * float(ev_cfg["availability_factor"])
        moved = float(np.maximum(ev_new - parts.ev, 0.0).sum())
        cost = float(ev_cfg["cost_dkk"])
        ev_row = _option(
            "ev_smart_charging",
            EV_LABEL,
            f"Ladningen flyttes til de billigste timer mellem kl. {ev_start:02d} og "
            f"{ev_end:02d}.",
            cost, low, high, horizon, moved,
        )
        shifted = shifted - parts.ev + ev_new
        lows.append(low)
        highs.append(high)
        costs += cost
        names.append("elbilens opladning")
        assumptions.append(
            f"Elbil: opladningen (ca. {_kr(parts.ev.sum())} kWh/år) flyttes til de billigste "
            f"kvarterer mens bilen holder, kl. {ev_start:02d}–{ev_end:02d}, med højst "
            f"{_num(ev_kw, 1)} kW ladeeffekt. Samme energi pr. døgn (middag til middag)."
        )

    if parts.hp is not None:
        share = float(hp_cfg["flexible_share"])
        hours = int(hp_cfg["max_shift_hours"])
        boost = float(hp_cfg["max_boost_factor"])
        hp_new = shift_heat_pump(
            parts.hp,
            buy,
            _day_start_indices(index),
            share,
            hours * 4,
            boost,
            float(hp_cfg.get("min_gain_dkk_kwh", 0.0)),
        )
        after = load - parts.hp + hp_new
        high = _avg_savings(pv, load, after, year1, deltas)
        low = high * realism * float(hp_cfg["availability_factor"])
        moved = float(np.maximum(hp_new - parts.hp, 0.0).sum())
        cost = float(hp_cfg["cost_dkk"])
        hp_row = _option(
            "heat_pump_smart_control",
            HP_LABEL,
            f"Op til {share * 100:.0f}% af varmepumpens forbrug flyttes højst {hours} timer "
            "(husets varmelager).",
            cost, low, high, horizon, moved,
        )
        shifted = shifted - parts.hp + hp_new
        lows.append(low)
        highs.append(high)
        costs += cost
        names.append("varmepumpen")
        assumptions.append(
            f"Varmepumpe: op til {share * 100:.0f}% af forbruget (ca. {_kr(parts.hp.sum())} "
            f"kWh/år i alt) kan flyttes højst {hours} timer frem eller tilbage inden for samme "
            f"døgn; et kvarter kan højst få {boost * 100:.0f}% ekstra. Ekstra varmetab ved "
            "forskydning og komfortgrænser er ikke modelleret i detaljer."
        )

    what = " og ".join(names)
    flex_total = None
    if len(names) > 1:
        flex_total = _option(
            "flex_total",
            TOTAL_LABEL,
            "Begge dele styres efter elprisen, uden batteri.",
            costs, sum(lows), sum(highs), horizon,
            sum(r.shifted_kwh_per_year or 0.0 for r in (ev_row, hp_row)),
        )
    flex_low, flex_high = sum(lows), sum(highs)

    # (3) battery on top of the shifted load: reuse the regular lifetime run.
    from .economics import _blend, _strategy_economics

    raw = simulate_lifetime(request, load_override=shifted)
    a_years = raw.years["self_consumption"]
    b_years = raw.years["price_optimized"]
    b_headline = [_blend(b, a, realism) for b, a in zip(b_years, a_years)]
    after_econ = _strategy_economics(
        "price_optimized", battery_alone.label_da, b_headline, b_years, request
    )
    after_row = FlexOption(
        key="battery_after_flex",
        label_da=AFTER_LABEL,
        applicable=True,
        note_da=f"Batteriets ekstra besparelse, når {what} allerede styres efter prisen.",
        cost_dkk=request.battery.price_dkk_installed,
        annual_savings_dkk_low=after_econ.annual_savings_dkk_low,
        annual_savings_dkk_high=after_econ.annual_savings_dkk_high,
        payback_years_low=after_econ.payback_years_low,
        payback_years_high=after_econ.payback_years_high,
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

    cost_txt = "uden ekstra udstyr" if costs <= 0 else f"for ca. {_kr(costs)} kr"
    bat_txt = _interval(battery_row.annual_savings_dkk_low, battery_row.annual_savings_dkk_high)
    after_txt = _interval(after_row.annual_savings_dkk_low, after_row.annual_savings_dkk_high)
    summary = (
        f"Prisstyring af {what} sparer {_interval(flex_low, flex_high)} {cost_txt}. "
        f"Batteriet alene sparer {bat_txt} for {_kr(request.battery.price_dkk_installed)} kr.; "
        f"oven i den billige fleksibilitet sparer det {after_txt}."
    )
    if captures_most:
        summary += (
            f" Ærligt råd: Den billige fleksibilitet står for størstedelen af værdien (ca. "
            f"{flex_share:.0f}%). Start med at styre {what} efter elprisen – et batteri giver "
            f"derefter kun ca. {_kr(max(after_mid, 0.0))} kr./år ekstra."
        )
    elif retained is not None and retained >= 100.0:
        summary += (
            f" Batteriet mister ikke værdi af, at {what} styres efter prisen – de to "
            "supplerer hinanden."
        )
    elif retained is not None:
        summary += (
            f" Batteriet beholder ca. {retained:.0f}% af sin værdi, også når {what} "
            "styres efter prisen."
        )

    flex_payback = _payback(costs, flex_low, horizon)
    if flex_payback is not None and (
        battery_row.payback_years_high is None or flex_payback < battery_row.payback_years_high / 2
    ):
        summary += (
            " Målt på tilbagebetalingstid er prisstyring det klart billigste første skridt."
        )

    assumptions += [
        "Øvre ende af intervallet antager kendte day-ahead-priser og fuld fleksibilitet; nedre "
        f"ende er ganget med realismefaktor {_num(realism)} og en tilgængelighedsfaktor "
        f"(elbil {_num(float(ev_cfg['availability_factor']))}, varmepumpe "
        f"{_num(float(hp_cfg['availability_factor']))}).",
        f"Elbil- og varmepumpeforbrug er udledt af standardprofilen "
        f"'{request.consumption.profile}', ikke af dine egne måledata.",
        f"Udgifter: prisstyret elbilopladning {_kr(float(ev_cfg['cost_dkk']))} kr. (de fleste "
        f"nye ladebokse kan det i forvejen), styring af varmepumpe "
        f"{_kr(float(hp_cfg['cost_dkk']))} kr. Tilbagebetaling over samme horisont "
        f"({horizon} år) som batteriet.",
        "Batteriet sammenlignes med prisoptimeret styring; 'oven i' er batteriets besparelse, "
        "når forbruget først er flyttet til de billige timer.",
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
        assumptions=assumptions,
    )
