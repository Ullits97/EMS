"""Total buy/sell price construction (SPEC §6.6).

buy_price[t]  = (spot[t] + dso_tariff[t] + energinet[year] + elafgift[year] + supplier_markup) * (1 + VAT)
sell_price[t] = spot[t] - feed_in_fees

For the savings decomposition the buy price is split into two components
(both incl. VAT):
  spot_component     = (spot + supplier_markup) * (1 + VAT)
  tariff_tax_component = (dso_tariff + energinet[year] + elafgift[year]) * (1 + VAT)
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .contract import energy_price, sell_price  # electricity-contract hook
from .data import DataError, load_defaults, load_taxes, load_tariffs
from .dso_years import sheet as dso_sheet  # dso-years hook
from .dso_years import sheet_year as dso_sheet_year
from .dso_years import winter_months as dso_winter_months
from .models import SiteSpec, TaxScenario

WINTER_MONTHS = frozenset({10, 11, 12, 1, 2, 3})


def _parse_hours(spec: str) -> set[int]:
    """Parse "06-17,21-24" into the set of local hours covered (half-open ranges)."""
    hours: set[int] = set()
    for part in spec.split(","):
        start_s, end_s = part.strip().split("-")
        start, end = int(start_s), int(end_s)
        if not (0 <= start < end <= 24):
            raise DataError(f"Invalid hour range in tariffs.yaml: {part!r}")
        hours.update(range(start, end))
    return hours


def _band_rates_by_season(
    dso: str, overrides: dict[str, float] | None = None, sheet_year: int | None = None
) -> dict[str, np.ndarray]:
    """Per-season array of 24 hourly rates (DKK/kWh ex VAT) for a DSO.

    `overrides` (advanced mode) replaces band rates by "<season>_<band>".
    `sheet_year` picks a published tariff year (dso_years.py; None = base)."""
    cfg = load_tariffs()
    try:
        bands = cfg["dsos"][dso]["bands"]
    except KeyError as exc:
        raise DataError(f"DSO {dso!r} not found in tariffs.yaml") from exc
    if sheet_year is not None:  # dso-years hook
        bands = dso_sheet(dso, sheet_year)["bands"]

    rates = {"winter": np.full(24, np.nan), "summer": np.full(24, np.nan)}
    for band in bands:
        arr = rates[band["season"]]
        for hour in _parse_hours(band["hours"]):
            if not np.isnan(arr[hour]):
                raise DataError(f"Overlapping tariff bands for {dso} {band['season']} hour {hour}")
        arr_hours = _parse_hours(band["hours"])
        rate = float(band["rate_dkk_kwh"])
        if overrides:  # advanced-mode hook
            rate = float(overrides.get(f"{band['season']}_{band['name']}", rate))
        arr[list(arr_hours)] = rate
    for season, arr in rates.items():
        if np.isnan(arr).any():
            missing = [h for h in range(24) if np.isnan(arr[h])]
            raise DataError(f"Tariff bands for {dso}/{season} leave hours uncovered: {missing}")
    return rates


def dso_tariff_series(
    index: pd.DatetimeIndex,
    dso: str,
    overrides: dict[str, float] | None = None,
    sheet_year: int | None = None,
) -> np.ndarray:
    """DSO time-of-use tariff (DKK/kWh ex VAT) resolved per 15-min timestamp.

    Uses local (Europe/Copenhagen) hour and month, so DST transitions and
    season boundaries resolve naturally. `sheet_year`: published tariff year
    (dso_years.py; None = base sheet).
    """
    rates = _band_rates_by_season(dso, overrides, sheet_year)
    hours = index.hour.to_numpy()
    months = WINTER_MONTHS if sheet_year is None else dso_winter_months(dso, sheet_year)
    winter = np.isin(index.month.to_numpy(), list(months))
    return np.where(winter, rates["winter"][hours], rates["summer"][hours])


def _config_value(entry: dict | float) -> float:
    """A config number, either plain or a {value, source, verified, ...} entry."""
    if isinstance(entry, dict):
        return float(entry["value"])
    return float(entry)


def _for_year(timeline: dict | float, year: int) -> float:
    """Year-indexed config value: an explicit year wins, else "default".
    A plain number (or a single metadata entry) applies to every year."""
    if isinstance(timeline, dict) and "value" not in timeline:
        return _config_value(timeline.get(year, timeline["default"]))
    return _config_value(timeline)


def energinet_flat(year: int | None = None) -> float:
    """Energinet system + net tariff [DKK/kWh ex VAT] for a calendar year
    (default: simulation year 1, `start_year` in defaults.yaml)."""
    if year is None:
        year = int(load_defaults()["start_year"])
    cfg = load_tariffs()["energinet"]
    return _for_year(cfg["system_tariff_dkk_kwh"], year) + _for_year(
        cfg["transmission_tariff_dkk_kwh"], year
    )


def elafgift_for_year(scenario: TaxScenario, year: int) -> float:
    timeline = load_taxes()["elafgift_dkk_kwh"][scenario]
    return _for_year(timeline, year)


def feed_in_fees(dso: str | None = None, sheet_year: int | None = None) -> float:
    """Sell-side fees [DKK/kWh]: Energinet production tariff plus, given a
    DSO, its feed-in tariff (`feed_in_tariff_dkk_kwh` in tariffs.yaml) of
    published tariff year `sheet_year` (None = base sheet)."""
    fees = _config_value(load_taxes()["feed_in_fees_dkk_kwh"])
    if dso is not None:
        cfg = load_tariffs()["dsos"][dso] if sheet_year is None else dso_sheet(dso, sheet_year)
        fees += _config_value(cfg.get("feed_in_tariff_dkk_kwh", 0.0))
    return fees


def vat_factor() -> float:
    return 1.0 + _config_value(load_taxes()["vat_rate"])


@dataclass(frozen=True)
class PriceSet:
    """All per-step price arrays needed for one simulation year."""

    buy: np.ndarray  # DKK/kWh incl. VAT
    sell: np.ndarray  # DKK/kWh (no VAT/elafgift on prosumer sales)
    spot_component: np.ndarray  # (spot + markup) * VAT — the "energy" share of buy
    tariff_tax_component: np.ndarray  # (dso + energinet + elafgift) * VAT


def build_prices(
    spot: pd.Series,
    site: SiteSpec,
    tax_scenario: TaxScenario,
    year: int,
    *,
    tariff_rates: dict[str, float] | None = None,
    export_allowed: bool = True,
    spot_factor: float = 1.0,
    tariff_factor: float = 1.0,
    dso_year: int | None = None,
) -> PriceSet:
    """Construct the SPEC §6.6 price arrays for one simulation year.

    The keyword arguments are advanced-mode knobs (engine_options.py): DSO
    band-rate overrides, unpaid export, and spot / tariff escalation factors
    (DSO tariff and Energinet scale with `tariff_factor`; elafgift and the
    supplier markup do not). Their defaults give the regular prices.
    `dso_year`: the DSO tariff sheet's year (dso_years.py); None = the sheet
    that applies to `year` under the default rule."""
    index = spot.index
    spot_arr = spot.to_numpy(dtype=float)
    if spot_factor != 1.0:  # advanced-mode hook
        spot_arr = spot_arr * spot_factor
    vat = vat_factor()

    if dso_year is None:  # dso-years hook
        dso_year = dso_sheet_year(site.dso, year)
    dso = dso_tariff_series(index, site.dso, tariff_rates, dso_year)
    energinet = energinet_flat(year)
    if tariff_factor != 1.0:  # advanced-mode hook
        dso = dso * tariff_factor
        energinet = energinet * tariff_factor
    grid_flat = energinet + elafgift_for_year(tax_scenario, year)

    spot_component = energy_price(spot_arr, site) * vat  # electricity-contract hook
    tariff_tax_component = (dso + grid_flat) * vat
    buy = spot_component + tariff_tax_component
    sell = sell_price(spot_arr, site, feed_in_fees(site.dso, dso_year))  # electricity-contract hook
    if not export_allowed:  # advanced-mode hook: surplus is not paid for
        sell = np.zeros_like(spot_arr)
    return PriceSet(
        buy=buy,
        sell=sell,
        spot_component=spot_component,
        tariff_tax_component=tariff_tax_component,
    )
