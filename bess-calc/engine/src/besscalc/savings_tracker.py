"""Post-installation savings tracker (opt-in feature).

Compares *realised* savings from metered hourly data (grid import/export,
optionally battery SoC and spot price) with what the calculator predicts for
exactly the same hours and the same prices.

Pipeline:

1. ``parse_meter_csv`` reads the uploaded CSV into an hourly frame
   (Europe/Copenhagen) with ``import_kwh``, ``export_kwh`` and optional
   ``soc_frac`` / ``spot_dkk_kwh``.
2. For every 15-min slot of the metered hours, the calculator's modelled load
   and PV are taken from the reference year by calendar position (same month,
   day, hour, minute). Spot is the metered spot when provided, else the
   reference-year spot at the same calendar position. Prices are built with
   the regular ``build_prices`` (same tariffs/taxes as the calculator).
3. Predicted savings: the regular dispatch (``build_year_plan`` +
   ``run_year``) runs month by month over those slots with a fresh battery,
   blended with the realism factor exactly like the headline figure.
4. Actual savings: metered cost with battery vs. a no-battery counterfactual.
   With SoC, the counterfactual removes the battery's metered bus-side flow
   hour by hour (accurate). Without SoC it is estimated from the modelled
   profiles rescaled per day to the metered net energy (lower confidence).
5. Likely causes (Danish): lower cycling, different consumption and price
   spread, each with the evidence numbers.

Nothing here is used by ``run_simulation``; the calculator's outputs are
untouched.
"""

from __future__ import annotations

import csv
import io
import math
from dataclasses import dataclass

import numpy as np
import pandas as pd
from pydantic import BaseModel, Field

from .components.battery import Battery
from .components.consumption import consumption_series
from .components.pv import pv_generation
from .data import STEP_HOURS, TIMEZONE, DataError, load_defaults, load_spot
from .models import SimulationRequest, StrategyName
from .prices import PriceSet, build_prices
from .simulate import YearRun, _day_start_indices, build_year_plan, make_strategies, run_year

MAX_CSV_BYTES = 6_000_000
MAX_PERIOD_DAYS = 800
MIN_HOURS = 24

# Thresholds for the cause analysis.
CYCLING_LOW_RATIO = 0.80
CONSUMPTION_DEVIATION = 0.15
SPREAD_DEVIATION = 0.15
ON_TRACK_DEVIATION = 0.10

MONTHS_DA = [
    "januar", "februar", "marts", "april", "maj", "juni",
    "juli", "august", "september", "oktober", "november", "december",
]

TRACKER_DISCLAIMER = (
    "Sammenligningen er vejledende. Den faktiske besparelse er beregnet ud fra "
    "de uploadede måledata og de samme priser, tariffer og afgifter som "
    "beregneren bruger — ikke ud fra din elregning. Abonnementer, rabatter og "
    "afregningsforskelle er ikke medregnet."
)


class SavingsTrackerError(ValueError):
    """Invalid or unusable meter data (message is Danish, user-facing)."""


# --- API models ---------------------------------------------------------------


class SavingsTrackerRequest(BaseModel):
    request: SimulationRequest = Field(description="The calculation the installation was sold on")
    csv: str = Field(min_length=1, description="Metered data, see parse_meter_csv")
    strategy: StrategyName = "price_optimized"


class MonthComparison(BaseModel):
    month: str = Field(description="YYYY-MM")
    label_da: str
    hours: int
    coverage_pct: float = Field(description="Metered hours / hours in the month [%]")
    predicted_savings_dkk: float = Field(description="Calculator, same hours and prices")
    actual_savings_dkk: float
    deviation_dkk: float
    deviation_pct: float | None = Field(description="None when predicted is ~0")
    predicted_reference_prices_dkk: float | None = Field(
        default=None, description="Calculator with reference-year prices (only if spot uploaded)"
    )
    actual_import_kwh: float
    actual_export_kwh: float
    predicted_import_kwh: float
    predicted_export_kwh: float
    actual_discharge_kwh: float | None = Field(description="From SoC; None without SoC")
    predicted_discharge_kwh: float
    actual_net_consumption_kwh: float = Field(
        description="Household consumption minus PV, without battery (counterfactual)"
    )
    predicted_net_consumption_kwh: float
    price_spread_dkk_kwh: float = Field(description="Avg daily max-min buy price, prices used")
    reference_price_spread_dkk_kwh: float


class TrackerCause(BaseModel):
    code: str
    severity: str = Field(description="'high', 'medium' or 'info'")
    title_da: str
    detail_da: str
    impact_dkk: float | None = None


class TrackerTotals(BaseModel):
    predicted_savings_dkk: float
    actual_savings_dkk: float
    deviation_dkk: float
    deviation_pct: float | None
    predicted_reference_prices_dkk: float | None = None
    actual_discharge_kwh: float | None
    predicted_discharge_kwh: float
    actual_net_consumption_kwh: float
    predicted_net_consumption_kwh: float
    actual_cycles: float | None
    predicted_cycles: float


class SavingsTrackerResult(BaseModel):
    period_start: str
    period_end: str
    hours: int
    strategy: StrategyName
    has_soc: bool
    has_spot: bool
    baseline_method: str = Field(description="'soc' (measured) or 'model' (estimated)")
    months: list[MonthComparison]
    totals: TrackerTotals
    causes: list[TrackerCause]
    notes: list[str]
    disclaimer: str = TRACKER_DISCLAIMER


# --- CSV parsing ----------------------------------------------------------------

_COLUMN_ALIASES = {
    "timestamp": {"timestamp", "time", "tid", "tidspunkt", "datetime", "dato", "date", "hour", "time_start", "start"},
    "import_kwh": {"import_kwh", "import", "kob_kwh", "kob", "kobt_kwh", "kobt", "forbrug_kwh", "grid_import_kwh"},
    "export_kwh": {"export_kwh", "export", "salg_kwh", "salg", "solgt_kwh", "solgt", "grid_export_kwh"},
    "soc": {"soc", "soc_pct", "soc_percent", "battery_soc", "batteri_soc", "soc_procent", "ladetilstand"},
    "spot_dkk_kwh": {"spot_dkk_kwh", "spot", "spotpris", "spotpris_dkk_kwh", "spot_price"},
}


def _norm_header(name: str) -> str:
    s = name.strip().lower().replace("ø", "o").replace("æ", "ae").replace("å", "aa")
    s = s.replace("(", "").replace(")", "").replace("%", "pct").replace("/", "_")
    for ch in " -.":
        s = s.replace(ch, "_")
    while "__" in s:
        s = s.replace("__", "_")
    return s.strip("_")


def _to_float(value: str, decimal_comma: bool) -> float:
    v = value.strip()
    if v == "":
        return math.nan
    if decimal_comma:
        v = v.replace(".", "").replace(",", ".") if "," in v else v
    return float(v)


def parse_meter_csv(text: str) -> pd.DataFrame:
    """Parse metered data into an hourly, tz-aware (Europe/Copenhagen) frame.

    Accepted: comma- or semicolon-separated (semicolon implies decimal comma);
    columns timestamp, import_kwh, export_kwh, optional soc (percent 0-100 or
    fraction 0-1) and spot_dkk_kwh (DKK/kWh, ex VAT). Danish header aliases
    work (tidspunkt, købt, solgt, spotpris, ...). Timestamps mark the start of
    the interval; ISO strings with offset are converted, naive ones are taken
    as local Danish time. Sub-hourly data is aggregated to hours (energy
    summed, SoC = last reading, spot averaged).
    """
    if len(text.encode("utf-8")) > MAX_CSV_BYTES:
        raise SavingsTrackerError("Filen er for stor (maks. 6 MB).")
    text = text.lstrip("﻿")
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if len(lines) < 2:
        raise SavingsTrackerError("Filen indeholder ingen datarækker.")
    delimiter = ";" if lines[0].count(";") > lines[0].count(",") else ","
    decimal_comma = delimiter == ";"
    rows = list(csv.reader(lines, delimiter=delimiter))
    header = [_norm_header(h) for h in rows[0]]

    col_idx: dict[str, int] = {}
    for key, aliases in _COLUMN_ALIASES.items():
        for i, h in enumerate(header):
            if h in aliases:
                col_idx[key] = i
                break
    missing = [k for k in ("timestamp", "import_kwh", "export_kwh") if k not in col_idx]
    if missing:
        raise SavingsTrackerError(
            "Mangler kolonne(r): " + ", ".join(missing)
            + ". Forventet: timestamp, import_kwh, export_kwh (valgfrit: soc, spot_dkk_kwh)."
        )

    data: dict[str, list] = {k: [] for k in col_idx}
    for line_no, row in enumerate(rows[1:], start=2):
        if len(row) < len(header):
            raise SavingsTrackerError(f"Linje {line_no} har for få kolonner.")
        for key, i in col_idx.items():
            if key == "timestamp":
                data[key].append(row[i].strip())
            else:
                try:
                    data[key].append(_to_float(row[i], decimal_comma))
                except ValueError as exc:
                    raise SavingsTrackerError(
                        f"Linje {line_no}: '{row[i]}' er ikke et tal ({key})."
                    ) from exc

    stamps = pd.Series(data["timestamp"])
    has_offset = stamps.str.contains(r"(?:Z|[+-]\d{2}:?\d{2})$", regex=True)
    try:
        if has_offset.any():
            if not has_offset.all():
                raise SavingsTrackerError("Tidsstempler blander tidszone og lokal tid.")
            idx = pd.DatetimeIndex(pd.to_datetime(stamps, utc=True, format="mixed"))
            idx = idx.tz_convert(TIMEZONE)
        else:
            idx = pd.DatetimeIndex(pd.to_datetime(stamps, format="mixed", dayfirst=False))
            idx = idx.tz_localize(TIMEZONE, ambiguous="NaT", nonexistent="NaT")
    except (ValueError, TypeError) as exc:
        raise SavingsTrackerError(f"Ugyldigt tidsstempel: {exc}") from exc

    frame = pd.DataFrame(
        {k: np.asarray(v, dtype=float) for k, v in data.items() if k != "timestamp"}, index=idx
    )
    frame = frame[~frame.index.isna()]
    frame = frame[~frame.index.duplicated(keep="first")].sort_index()
    for col in ("import_kwh", "export_kwh"):
        if frame[col].isna().any():
            frame = frame[frame[col].notna()]
        if (frame[col] < 0).any():
            raise SavingsTrackerError(f"Negative værdier i {col}.")
    if frame.empty:
        raise SavingsTrackerError("Filen indeholder ingen gyldige datarækker.")

    # Aggregate to clock hours (UTC floor so DST fall-back hours stay distinct).
    hour_key = frame.index.tz_convert("UTC").floor("h")
    agg: dict[str, str] = {"import_kwh": "sum", "export_kwh": "sum"}
    if "soc" in frame:
        agg["soc"] = "last"
    if "spot_dkk_kwh" in frame:
        agg["spot_dkk_kwh"] = "mean"
    hourly = frame.groupby(hour_key).agg(agg)
    hourly.index = pd.DatetimeIndex(hourly.index).tz_convert(TIMEZONE)

    out = pd.DataFrame(index=hourly.index)
    out["import_kwh"] = hourly["import_kwh"]
    out["export_kwh"] = hourly["export_kwh"]
    if "soc" in hourly and hourly["soc"].notna().any():
        soc = hourly["soc"].astype(float)
        scale = 100.0 if soc.max() > 1.0 + 1e-9 else 1.0
        soc = soc / scale
        if (soc < -1e-9).any() or (soc > 1.0 + 1e-9).any():
            raise SavingsTrackerError("SoC skal være mellem 0 og 100 %.")
        out["soc_frac"] = soc.clip(0.0, 1.0)
    if "spot_dkk_kwh" in hourly and hourly["spot_dkk_kwh"].notna().all():
        out["spot_dkk_kwh"] = hourly["spot_dkk_kwh"]

    if len(out) < MIN_HOURS:
        raise SavingsTrackerError(f"Der skal være mindst {MIN_HOURS} timers data.")
    span_days = (out.index[-1] - out.index[0]).total_seconds() / 86400
    if span_days > MAX_PERIOD_DAYS:
        raise SavingsTrackerError(f"Perioden er for lang (maks. {MAX_PERIOD_DAYS} dage).")
    return out


# --- reference mapping & simulation ---------------------------------------------


def _calendar_key(ts: pd.DatetimeIndex) -> np.ndarray:
    """(month, day, hour, minute) packed into one int; 29 Feb maps to 28 Feb."""
    month = ts.month.to_numpy()
    day = ts.day.to_numpy()
    day = np.where((month == 2) & (day == 29), 28, day)
    return ((month * 100 + day) * 100 + ts.hour.to_numpy()) * 100 + ts.minute.to_numpy()


def _reference_positions(ref_index: pd.DatetimeIndex, slots: pd.DatetimeIndex) -> np.ndarray:
    ref_keys = _calendar_key(ref_index)
    lookup: dict[int, int] = {}
    for pos, key in enumerate(ref_keys.tolist()):
        lookup.setdefault(key, pos)
    keys = _calendar_key(slots).tolist()
    out = np.empty(len(keys), dtype=int)
    for i, key in enumerate(keys):
        pos = lookup.get(key)
        if pos is None:  # spring-forward hour absent in reference: use previous hour
            pos = lookup.get(key - 100, 0)
        out[i] = pos
    return out


@dataclass
class _MonthModel:
    run: YearRun  # headline (realism-blended for price_optimized)
    net_consumption_kwh: float
    hourly_load: np.ndarray
    hourly_pv: np.ndarray
    hourly_buy: np.ndarray
    hourly_sell: np.ndarray
    buy_spread: float


def _blend(b: YearRun, a: YearRun, realism: float) -> YearRun:
    def mix(x: float, y: float) -> float:
        return y + realism * (x - y)

    return YearRun(
        cost_dkk=mix(b.cost_dkk, a.cost_dkk),
        baseline_cost_dkk=b.baseline_cost_dkk,
        savings_self_consumption_dkk=mix(b.savings_self_consumption_dkk, a.savings_self_consumption_dkk),
        savings_arbitrage_dkk=mix(b.savings_arbitrage_dkk, a.savings_arbitrage_dkk),
        savings_tariff_avoidance_dkk=mix(b.savings_tariff_avoidance_dkk, a.savings_tariff_avoidance_dkk),
        import_kwh=mix(b.import_kwh, a.import_kwh),
        export_kwh=mix(b.export_kwh, a.export_kwh),
        charge_kwh=mix(b.charge_kwh, a.charge_kwh),
        discharge_kwh=mix(b.discharge_kwh, a.discharge_kwh),
        losses_kwh=mix(b.losses_kwh, a.losses_kwh),
    )


def _daily_spread(buy_hourly: np.ndarray, hours: pd.DatetimeIndex) -> float:
    if len(buy_hourly) == 0:
        return 0.0
    s = pd.Series(buy_hourly, index=hours)
    by_day = s.groupby(hours.normalize())
    return float((by_day.max() - by_day.min()).mean())


def _model_month(
    request: SimulationRequest,
    strategy: StrategyName,
    hours: pd.DatetimeIndex,
    spot_q: np.ndarray,
    load_q: np.ndarray,
    pv_q: np.ndarray,
    year: int,
    tolerance: float,
) -> _MonthModel:
    slots = _quarter_slots(hours)
    spot = pd.Series(spot_q, index=slots)
    prices = build_prices(spot, request.site, request.scenario.tax_scenario, year)
    day_starts = _day_start_indices(slots)
    runs: dict[str, YearRun] = {}
    for strat in make_strategies(roundtrip_efficiency=request.battery.roundtrip_efficiency):
        plan = build_year_plan(prices.buy, pv_q, load_q, day_starts, strat)
        battery = Battery(request.battery, 1.0, STEP_HOURS)
        runs[strat.name] = run_year(pv_q, load_q, prices, plan, battery, tolerance)
    if strategy == "self_consumption":
        run = runs["self_consumption"]
    else:
        run = _blend(runs["price_optimized"], runs["self_consumption"], request.scenario.realism_factor)
    buy_h = prices.buy.reshape(-1, 4).mean(axis=1)
    return _MonthModel(
        run=run,
        net_consumption_kwh=float((load_q - pv_q).sum()),
        hourly_load=load_q.reshape(-1, 4).sum(axis=1),
        hourly_pv=pv_q.reshape(-1, 4).sum(axis=1),
        hourly_buy=buy_h,
        hourly_sell=prices.sell.reshape(-1, 4).mean(axis=1),
        buy_spread=_daily_spread(buy_h, hours),
    )


def _quarter_slots(hours: pd.DatetimeIndex) -> pd.DatetimeIndex:
    utc = hours.tz_convert("UTC")
    offsets = pd.to_timedelta(np.tile([0, 15, 30, 45], len(utc)), unit="m")
    return pd.DatetimeIndex(np.repeat(utc, 4) + offsets).tz_convert(TIMEZONE)


# --- actual savings ---------------------------------------------------------------


def _battery_bus_flow(soc_frac: pd.Series, request: SimulationRequest) -> np.ndarray:
    """Bus-side battery flow per hour [kWh], + = charging, from SoC deltas.

    SoC is read at the end of each hour; the first hour and hours after a gap
    get 0 (no previous reading).
    """
    stored = soc_frac.to_numpy(dtype=float) * request.battery.capacity_kwh
    eff = math.sqrt(request.battery.roundtrip_efficiency)
    delta = np.zeros(len(stored))
    if len(stored) > 1:
        steps = np.diff(soc_frac.index.tz_convert("UTC")).astype("timedelta64[s]").astype(np.int64)
        gaps = steps != 3_600
        d = np.diff(stored)
        d[gaps] = 0.0
        d[np.isnan(d)] = 0.0
        delta[1:] = d
    return np.where(delta > 0, delta / eff, delta * eff)


def _model_counterfactual_net(
    meter: pd.DataFrame, model: _MonthModel, losses_kwh: float
) -> np.ndarray:
    """No-battery net consumption per hour, estimated without SoC.

    Modelled PV is kept; modelled load is rescaled per day so that the day's
    net energy equals the metered net minus the battery's expected losses.
    """
    net_meter = (meter["import_kwh"] - meter["export_kwh"]).to_numpy()
    days = meter.index.normalize()
    loss_per_hour = losses_kwh / max(len(meter), 1)
    out = np.empty(len(meter))
    for day in days.unique():
        m = np.asarray(days == day)
        target = net_meter[m].sum() - loss_per_hour * m.sum()
        load = model.hourly_load[m]
        pv = model.hourly_pv[m]
        scale = (target + pv.sum()) / load.sum() if load.sum() > 0 else 1.0
        out[m] = load * max(scale, 0.0) - pv
    return out


def _deviation_pct(actual: float, predicted: float) -> float | None:
    if abs(predicted) < 1.0:
        return None
    return round((actual - predicted) / abs(predicted) * 100.0, 1)


# --- main entry -------------------------------------------------------------------


def track_savings(
    request: SimulationRequest,
    meter: pd.DataFrame,
    strategy: StrategyName = "price_optimized",
) -> SavingsTrackerResult:
    """Compare metered (actual) vs. predicted savings for the metered hours."""
    defaults = load_defaults()
    tolerance = float(defaults["energy_balance_tolerance_kwh"])

    ref_spot = load_spot(request.site.price_area)
    ref_index = ref_spot.index
    n_ref = len(ref_index)
    ref_load = consumption_series(request.consumption, n_ref)
    ref_pv = pv_generation(request.pv, n_ref)
    ref_spot_arr = ref_spot.to_numpy(dtype=float)

    has_soc = "soc_frac" in meter
    has_spot = "spot_dkk_kwh" in meter
    month_keys = meter.index.strftime("%Y-%m")

    months: list[MonthComparison] = []
    tot_act_dis = 0.0
    for key in pd.unique(month_keys):
        m = meter[np.asarray(month_keys == key)]
        hours = pd.DatetimeIndex(m.index)
        slots = _quarter_slots(hours)
        pos = _reference_positions(ref_index, slots)
        load_q = ref_load[pos]
        pv_q = ref_pv[pos]
        ref_spot_q = ref_spot_arr[pos]
        spot_q = np.repeat(m["spot_dkk_kwh"].to_numpy(dtype=float), 4) if has_spot else ref_spot_q
        year = int(hours[0].year)

        model = _model_month(request, strategy, hours, spot_q, load_q, pv_q, year, tolerance)
        model_ref = (
            _model_month(request, strategy, hours, ref_spot_q, load_q, pv_q, year, tolerance)
            if has_spot
            else model
        )

        imp = m["import_kwh"].to_numpy(dtype=float)
        exp = m["export_kwh"].to_numpy(dtype=float)
        actual_cost = float(imp @ model.hourly_buy - exp @ model.hourly_sell)
        if has_soc:
            flow = _battery_bus_flow(m["soc_frac"], request)
            net_cf = imp - exp - flow
            act_dis = float(np.maximum(-flow, 0.0).sum())
            tot_act_dis += act_dis
        else:
            net_cf = _model_counterfactual_net(m, model, model.run.losses_kwh)
            act_dis = None
        baseline_cost = float(
            np.maximum(net_cf, 0.0) @ model.hourly_buy - np.maximum(-net_cf, 0.0) @ model.hourly_sell
        )
        actual = baseline_cost - actual_cost
        predicted = model.run.savings_total_dkk
        first = hours[0]
        days_in_month = pd.Period(year=first.year, month=first.month, freq="M").days_in_month
        months.append(
            MonthComparison(
                month=key,
                label_da=f"{MONTHS_DA[first.month - 1]} {first.year}",
                hours=len(m),
                coverage_pct=round(min(len(m) / (days_in_month * 24) * 100.0, 100.0), 1),
                predicted_savings_dkk=predicted,
                actual_savings_dkk=actual,
                deviation_dkk=actual - predicted,
                deviation_pct=_deviation_pct(actual, predicted),
                predicted_reference_prices_dkk=model_ref.run.savings_total_dkk if has_spot else None,
                actual_import_kwh=float(imp.sum()),
                actual_export_kwh=float(exp.sum()),
                predicted_import_kwh=model.run.import_kwh,
                predicted_export_kwh=model.run.export_kwh,
                actual_discharge_kwh=act_dis,
                predicted_discharge_kwh=model.run.discharge_kwh,
                actual_net_consumption_kwh=float(net_cf.sum()),
                predicted_net_consumption_kwh=model.net_consumption_kwh,
                price_spread_dkk_kwh=model.buy_spread,
                reference_price_spread_dkk_kwh=model_ref.buy_spread,
            )
        )

    usable = request.battery.capacity_kwh * request.battery.depth_of_discharge
    pred_total = sum(mo.predicted_savings_dkk for mo in months)
    act_total = sum(mo.actual_savings_dkk for mo in months)
    pred_dis = sum(mo.predicted_discharge_kwh for mo in months)
    totals = TrackerTotals(
        predicted_savings_dkk=pred_total,
        actual_savings_dkk=act_total,
        deviation_dkk=act_total - pred_total,
        deviation_pct=_deviation_pct(act_total, pred_total),
        predicted_reference_prices_dkk=(
            sum(mo.predicted_reference_prices_dkk or 0.0 for mo in months) if has_spot else None
        ),
        actual_discharge_kwh=tot_act_dis if has_soc else None,
        predicted_discharge_kwh=pred_dis,
        actual_net_consumption_kwh=sum(mo.actual_net_consumption_kwh for mo in months),
        predicted_net_consumption_kwh=sum(mo.predicted_net_consumption_kwh for mo in months),
        actual_cycles=round(tot_act_dis / usable, 1) if has_soc and usable > 0 else None,
        predicted_cycles=round(pred_dis / usable, 1) if usable > 0 else 0.0,
    )

    return SavingsTrackerResult(
        period_start=meter.index[0].isoformat(),
        period_end=meter.index[-1].isoformat(),
        hours=len(meter),
        strategy=strategy,
        has_soc=has_soc,
        has_spot=has_spot,
        baseline_method="soc" if has_soc else "model",
        months=months,
        totals=totals,
        causes=analyse_causes(totals, months, has_soc, has_spot),
        notes=_notes(months, has_soc, has_spot),
    )


def run_savings_tracker(body: SavingsTrackerRequest) -> SavingsTrackerResult:
    """Parse + compare; raises SavingsTrackerError (Danish) on bad input."""
    meter = parse_meter_csv(body.csv)
    try:
        return track_savings(body.request, meter, body.strategy)
    except DataError:
        raise
    except (ValueError, KeyError) as exc:
        raise SavingsTrackerError(f"Data kunne ikke sammenlignes: {exc}") from exc


# --- interpretation ---------------------------------------------------------------


def _pct(x: float) -> str:
    return f"{x:.0f} %".replace(".", ",")


def _num(x: float) -> str:
    return f"{x:.1f}".replace(".", ",")


def _kr(x: float) -> str:
    return f"{x:.2f}".replace(".", ",")


def _kwh(x: float) -> str:
    return f"{x:,.0f} kWh".replace(",", ".")


def _dkk(x: float) -> str:
    return f"{x:,.0f} kr.".replace(",", ".")


def analyse_causes(
    totals: TrackerTotals, months: list[MonthComparison], has_soc: bool, has_spot: bool
) -> list[TrackerCause]:
    """Rule-based likely causes, most important first (Danish texts)."""
    causes: list[TrackerCause] = []
    dev = totals.deviation_pct
    behind = dev is not None and dev < -ON_TRACK_DEVIATION * 100

    if dev is not None and abs(dev) <= ON_TRACK_DEVIATION * 100:
        causes.append(TrackerCause(
            code="on_track",
            severity="info",
            title_da="Besparelsen følger beregningen",
            detail_da=(
                f"Den faktiske besparelse afviger {_pct(abs(dev))} fra det beregnede for samme "
                "periode og priser — inden for den normale usikkerhed."
            ),
        ))

    # 1) Cycling
    if has_soc and totals.actual_discharge_kwh is not None and totals.predicted_discharge_kwh > 1.0:
        ratio = totals.actual_discharge_kwh / totals.predicted_discharge_kwh
        if ratio < CYCLING_LOW_RATIO:
            causes.append(TrackerCause(
                code="low_cycling",
                severity="high" if ratio < 0.5 else "medium",
                title_da="Batteriet har cyklet mindre end beregnet",
                detail_da=(
                    f"Batteriet har afladet {_kwh(totals.actual_discharge_kwh)} mod forventet "
                    f"{_kwh(totals.predicted_discharge_kwh)} ({_pct(ratio * 100)}), svarende til "
                    f"{_num(totals.actual_cycles or 0.0)} mod {_num(totals.predicted_cycles)} fulde "
                    "cyklusser. "
                    "Tjek batteriets styring (fx at prisstyring er slået til), reserve-/backup-"
                    "indstillinger og om batteriet har været ude af drift."
                ),
                # Rough attribution, never larger than the observed shortfall.
                impact_dkk=(
                    max(-(1.0 - ratio) * totals.predicted_savings_dkk, totals.deviation_dkk)
                    if totals.deviation_dkk < 0
                    else None
                ),
            ))
        elif ratio > 1.0 / CYCLING_LOW_RATIO:
            causes.append(TrackerCause(
                code="high_cycling",
                severity="info",
                title_da="Batteriet har cyklet mere end beregnet",
                detail_da=(
                    f"Batteriet har afladet {_kwh(totals.actual_discharge_kwh)} mod forventet "
                    f"{_kwh(totals.predicted_discharge_kwh)} ({_pct(ratio * 100)})."
                ),
            ))

    # 2) Consumption
    pred_net = totals.predicted_net_consumption_kwh
    act_net = totals.actual_net_consumption_kwh
    if abs(pred_net) > 1.0:
        rel = (act_net - pred_net) / abs(pred_net)
        if abs(rel) > CONSUMPTION_DEVIATION:
            higher = rel > 0
            causes.append(TrackerCause(
                code="different_consumption",
                severity="medium" if behind else "info",
                title_da="Andet forbrug end antaget",
                detail_da=(
                    f"Dit nettoforbrug (forbrug minus solcelleproduktion, uden batteri) har været "
                    f"{_kwh(act_net)} mod {_kwh(pred_net)} i beregningen — "
                    f"{_pct(abs(rel) * 100)} {'højere' if higher else 'lavere'}. "
                    + (
                        "Mere forbrug i dyre timer giver typisk større besparelse."
                        if higher
                        else "Lavere forbrug (eller mere solcelleproduktion) giver batteriet "
                        "mindre at flytte og dermed mindre besparelse."
                    )
                    + ("" if has_soc else " (Uden SoC-data er forbruget estimeret.)")
                ),
            ))

    # 3) Price spread
    spread = np.mean([mo.price_spread_dkk_kwh for mo in months]) if months else 0.0
    ref_spread = np.mean([mo.reference_price_spread_dkk_kwh for mo in months]) if months else 0.0
    if has_spot and ref_spread > 0:
        rel = (spread - ref_spread) / ref_spread
        impact = (
            totals.predicted_savings_dkk - totals.predicted_reference_prices_dkk
            if totals.predicted_reference_prices_dkk is not None
            else None
        )
        if rel < -SPREAD_DEVIATION:
            causes.append(TrackerCause(
                code="lower_price_spread",
                severity="medium",
                title_da="Mindre prisforskel mellem billige og dyre timer",
                detail_da=(
                    f"Forskellen mellem dagens dyreste og billigste time var i gennemsnit "
                    f"{_kr(spread)} kr./kWh mod {_kr(ref_spread)} kr./kWh i beregnerens referenceår "
                    f"({_pct(abs(rel) * 100)} lavere). Det mindsker gevinsten ved at flytte forbrug "
                    "— og er allerede indregnet i den beregnede besparelse for perioden."
                ),
                impact_dkk=impact,
            ))
        elif rel > SPREAD_DEVIATION:
            causes.append(TrackerCause(
                code="higher_price_spread",
                severity="info",
                title_da="Større prisforskel end i referenceåret",
                detail_da=(
                    f"Forskellen mellem dagens dyreste og billigste time var i gennemsnit "
                    f"{_kr(spread)} kr./kWh mod {_kr(ref_spread)} kr./kWh i referenceåret "
                    f"({_pct(rel * 100)} højere) — det øger gevinsten ved prisstyring."
                ),
                impact_dkk=impact,
            ))

    if behind and not any(c.code in {"low_cycling", "different_consumption"} for c in causes):
        causes.append(TrackerCause(
            code="unexplained",
            severity="medium",
            title_da="Afvigelsen kan ikke forklares entydigt",
            detail_da=(
                "Besparelsen er lavere end beregnet, uden at cyklusser eller forbrug forklarer det. "
                "Mulige årsager: batteriets styring lader/aflader på andre tidspunkter end de "
                "billigste/dyreste, større tab end databladet, eller anden solcelleproduktion end "
                "standardprofilen."
                + ("" if has_soc else " Upload SoC-data for en mere præcis analyse.")
            ),
        ))

    order = {"high": 0, "medium": 1, "info": 2}
    causes.sort(key=lambda c: order.get(c.severity, 3))
    return causes


def _notes(months: list[MonthComparison], has_soc: bool, has_spot: bool) -> list[str]:
    notes = [
        "Beregnet besparelse er beregnerens forventning for præcis de samme timer, med samme "
        "tariffer, afgifter og batteristyring som i den oprindelige beregning."
    ]
    if has_soc:
        notes.append(
            "Faktisk besparelse: målt import/eksport sammenlignet med samme time uden batteri, "
            "hvor batteriets strøm er udledt af ladetilstanden (SoC)."
        )
    else:
        notes.append(
            "Uden SoC-data er forbruget uden batteri estimeret ud fra standardprofiler tilpasset "
            "dit målte døgnforbrug — den faktiske besparelse er derfor et skøn."
        )
    if has_spot:
        notes.append("Spotpriser er taget fra den uploadede fil.")
    else:
        notes.append(
            "Filen indeholder ingen spotpriser, så beregnerens referenceårs-priser for samme "
            "kalenderdag og time er brugt. Tilføj kolonnen spot_dkk_kwh for at bruge de faktiske priser."
        )
    partial = [mo.label_da for mo in months if mo.coverage_pct < 90.0]
    if partial:
        notes.append("Måneder med ufuldstændige data: " + ", ".join(partial) + ".")
    return notes
