"""Custom (metered) load series instead of a bundled profile (opt-in).

A customer can upload their own consumption, e.g. the "Måledata" export from
Eloverblik (docs/eloverblik.md). The widget parses the file in the browser,
moves it onto the reference year's calendar and sends it as
`consumption.series_kwh`. Without that field nothing here runs and every
output is unchanged.

Request fields (on ConsumptionSpec, all optional):

* `series_kwh`: grid consumption per slot of the reference year in local
  time, starting 1 January 00:00: 8760 hourly or 35040 quarter-hourly values
  [kWh]. Leap-year lengths (8784 / 35136) are accepted; 29 February is then
  dropped. Hourly values are spread evenly over the four quarters.
* `export_series_kwh`: metered export to the grid (the production metering
  point of a PV owner), same length.
* `series_net_of_pv`: true when `series_kwh` is measured after the
  household's own PV (a net meter). Implied by `export_series_kwh`.

`annual_kwh` is derived from the series (the sum of the values used), and
`series_info` (digest, resolution, export total) is computed by the engine.

How net data is modelled (see docs/eloverblik.md for the reasoning):

* gross (no PV, or PV not yet installed when measured): load = series, PV
  modelled from kWp as usual.
* net with export: the gross load is reconstructed as
  ``load = import - export + pv`` with ``pv = max(pv_model, export - import)``,
  so without a battery the simulated grid exchange equals the metered one in
  every slot, and the load is never negative.
* net without export: the surplus that a battery could store is unknown.
  The metered import is used as the load and no PV surplus is credited
  (PV array = 0), so self-consumption savings are underestimated (a lower
  bound); the assumptions say so.

Privacy: the series is not echoed back. `input_echo` carries `series_info`
(SHA-256 digest, number of points) instead, and leads store only that.
Cache keys use the digest (`KEY_EXCLUDE` + `series_info`).

This module must not import `.models` at runtime (models imports it).
"""

from __future__ import annotations

import hashlib
import threading
from collections import OrderedDict
from dataclasses import dataclass
from typing import TYPE_CHECKING, Annotated, Literal

import numpy as np
from pydantic import BaseModel, Field, model_validator

from .advanced import omit_none_keys

if TYPE_CHECKING:
    from .models import ConsumptionSpec, SimulationRequest

HOURLY_POINTS = (8760, 8784)
QUARTER_POINTS = (35040, 35136)
MAX_SERIES_POINTS = 35136
# Upper bound per value: 100 kW average power (a 3 x 63 A supply is ~44 kW).
MAX_KW = 100.0
# Day of year (0-based) of 29 February in a leap-year series.
_FEB29_DAY = 31 + 28

# Fields that never go into cache keys (series_info.sha256 stands in for them).
KEY_EXCLUDE = {"consumption": {"series_kwh", "export_series_kwh"}}


def key_dump(request: SimulationRequest) -> dict:
    """model_dump(mode="json") for cache keys: the series values are replaced by
    their digest (series_info) plus a marker that they were sent, so an echo
    (digest only, no values) never hits a cached result. Unchanged without a series."""
    if request.consumption.series_kwh is None:
        return request.model_dump(mode="json")
    data = request.model_dump(mode="json", exclude=KEY_EXCLUDE)
    data["consumption"]["series_values"] = True
    return data


# One value per slot: a real number (no strings, booleans, NaN or infinity).
SeriesKwh = Annotated[
    list[Annotated[float, Field(strict=True, allow_inf_nan=False)]],
    Field(max_length=MAX_SERIES_POINTS, description="kWh per slot, reference-year calendar"),
]


class CustomLoadError(ValueError):
    """A custom load series cannot be used for this simulation."""


class SeriesInfo(BaseModel):
    """Computed by the engine from `series_kwh` (echoed instead of the data)."""

    sha256: str = Field(
        pattern=r"^[0-9a-f]{64}$",
        description="SHA-256 of series_kwh (then export_series_kwh) as float64 little-endian",
    )
    points: int = Field(description="Number of values in series_kwh as sent")
    resolution_minutes: Literal[15, 60]
    net_of_pv: bool = Field(description="Consumption is measured after the household's own PV")
    annual_export_kwh: float | None = Field(
        default=None, description="Sum of export_series_kwh (values used) [kWh]; None without"
    )


def _seq_sum(values) -> float:
    """Left-to-right float sum (the JS port sums the same way)."""
    total = 0.0
    for v in values:
        total += v
    return total


def used_values(values: list[float]) -> list[float]:
    """The values that map onto a non-leap reference year (29 Feb dropped)."""
    n = len(values)
    if n in (HOURLY_POINTS[1], QUARTER_POINTS[1]):
        per_day = 24 if n == HOURLY_POINTS[1] else 96
        lo = _FEB29_DAY * per_day
        return values[:lo] + values[lo + per_day :]
    return values


def series_digest(series: list[float], export: list[float] | None) -> str:
    h = hashlib.sha256(np.asarray(series, dtype="<f8").tobytes())
    if export is not None:
        h.update(np.asarray(export, dtype="<f8").tobytes())
    return h.hexdigest()


def _check_values(values: list[float], name: str) -> None:
    n = len(values)
    if n not in HOURLY_POINTS + QUARTER_POINTS:
        raise ValueError(
            f"{name} skal have 8760 eller 8784 timeværdier eller 35040 eller 35136 "
            f"kvartersværdier (fik {n})"
        )
    cap = MAX_KW * (1.0 if n in HOURLY_POINTS else 0.25)
    for i, v in enumerate(values):
        if v < 0.0 or v > cap:
            raise ValueError(f"{name}[{i}] = {v} kWh er uden for 0–{cap:g} kWh")


# --- pydantic hooks (ConsumptionSpec / SimulationRequest) -----------------------


def prepare_consumption(cls, data):
    """Before-validator: annual_kwh is derived from the series, so it may be omitted."""
    if isinstance(data, dict) and data.get("series_kwh") is not None:
        if data.get("annual_kwh") is None:
            data = {**data, "annual_kwh": 1.0}  # placeholder, replaced below
    return data


def finish_consumption(spec: ConsumptionSpec) -> ConsumptionSpec:
    """After-validator: check the series, derive annual_kwh and series_info."""
    series, export = spec.series_kwh, spec.export_series_kwh
    if series is None:
        if export is not None or spec.series_net_of_pv is not None:
            raise ValueError("export_series_kwh og series_net_of_pv kræver series_kwh")
        return spec
    _check_values(series, "series_kwh")
    if export is not None:
        if len(export) != len(series):
            raise ValueError("export_series_kwh skal have samme længde som series_kwh")
        _check_values(export, "export_series_kwh")
        if spec.series_net_of_pv is False:
            raise ValueError("export_series_kwh betyder nettomåling (series_net_of_pv må ikke være false)")
    annual = _seq_sum(used_values(series))
    if not annual > 0.0:
        raise ValueError("series_kwh skal have et samlet forbrug over 0 kWh")
    spec.annual_kwh = annual
    spec.series_info = SeriesInfo(
        sha256=series_digest(series, export),
        points=len(series),
        resolution_minutes=60 if len(series) in HOURLY_POINTS else 15,
        net_of_pv=bool(spec.series_net_of_pv) or export is not None,
        annual_export_kwh=None if export is None else _seq_sum(used_values(export)),
    )
    return spec


def custom_load_hooks():
    """(before-validator, after-validator, serializer) for ConsumptionSpec."""
    return (
        model_validator(mode="before")(prepare_consumption),
        model_validator(mode="after")(finish_consumption),
        omit_none_keys("series_kwh", "export_series_kwh", "series_net_of_pv", "series_info"),
    )


def check_series_request(request: SimulationRequest) -> SimulationRequest:
    """After-validator on SimulationRequest: net data needs the PV system."""
    c = request.consumption
    if c.series_kwh is not None and c.series_info.net_of_pv and request.pv is None:
        raise ValueError("Forbrug målt efter egne solceller (nettomåling) kræver pv")
    return request


# --- engine hooks -----------------------------------------------------------------


@dataclass(frozen=True)
class CustomKey:
    """Third element of the consumption cache key for a custom series."""

    sha256: str
    net_of_pv: bool
    has_export: bool


# Series arrays by digest. LifetimeInputs registers the request's series
# before any cached function needs it; bounded like the plan caches.
_REGISTRY: OrderedDict[str, tuple[np.ndarray, np.ndarray | None]] = OrderedDict()
_REGISTRY_SIZE = 32
_LOCK = threading.Lock()


def cons_key(request: SimulationRequest, key: tuple) -> tuple:
    """The consumption cache key; unchanged without a custom series."""
    c = request.consumption
    if c.series_kwh is None:
        if c.series_info is not None:
            raise CustomLoadError(
                "consumption.series_info er angivet uden series_kwh — send selve måleserien"
            )
        return key
    info = c.series_info
    imp = np.asarray(used_values(c.series_kwh), dtype=float)
    exp = None if c.export_series_kwh is None else np.asarray(used_values(c.export_series_kwh), dtype=float)
    with _LOCK:
        _REGISTRY[info.sha256] = (imp, exp)
        _REGISTRY.move_to_end(info.sha256)
        while len(_REGISTRY) > _REGISTRY_SIZE:
            _REGISTRY.popitem(last=False)
    return (float(c.annual_kwh), c.profile, CustomKey(info.sha256, info.net_of_pv, exp is not None))


def is_custom_key(key: tuple) -> bool:
    return len(key) > 2 and isinstance(key[2], CustomKey)


def to_slots(values: np.ndarray, n: int) -> np.ndarray:
    """Engine slots [kWh] from hourly (spread over 4 quarters) or 15-min values."""
    if len(values) == n:
        return values
    if len(values) * 4 == n:
        return np.repeat(values / 4.0, 4)
    raise CustomLoadError(
        f"Måleserien ({len(values)} værdier) passer ikke til referenceåret ({n} kvarterer)"
    )


def pv_load(pv: np.ndarray, key: CustomKey, n: int) -> tuple[np.ndarray, np.ndarray]:
    """(PV, load) arrays for a custom series; `pv` is the modelled PV."""
    with _LOCK:
        entry = _REGISTRY.get(key.sha256)
    if entry is None:
        raise CustomLoadError("Måleserien er ikke længere registreret — prøv igen")
    imp, exp = entry
    load = to_slots(imp, n)
    if not key.net_of_pv:
        return pv, load
    if exp is None:
        return np.zeros(n), load  # surplus unknown: no PV surplus credited
    e = to_slots(exp, n)
    pv_eff = np.maximum(pv, e - load)
    return pv_eff, load - e + pv_eff


def echo_request(request: SimulationRequest) -> SimulationRequest:
    """The request without the series values (series_info stays and also
    carries the net-of-PV flag)."""
    c = request.consumption
    if c.series_kwh is None and c.export_series_kwh is None and c.series_net_of_pv is None:
        return request
    compact = c.model_copy(
        update={"series_kwh": None, "export_series_kwh": None, "series_net_of_pv": None}
    )
    return request.model_copy(update={"consumption": compact})


def _fmt(x: float) -> str:
    from .format_da import fmt_number

    return fmt_number(x)


def patch_assumptions(request: SimulationRequest, assumptions: list[str]) -> list[str]:
    """Replace the profile line and explain how net data was handled."""
    info = request.consumption.series_info
    if info is None:
        return assumptions
    res = "timeværdier (fordelt ligeligt på kvarterer)" if info.resolution_minutes == 60 else (
        "kvartersværdier"
    )
    line = (
        f"Forbrug: dit eget målte forbrug (fx fra Eloverblik), "
        f"{_fmt(request.consumption.annual_kwh)} kWh/år købt fra nettet i {res}, "
        "lagt på referenceårets kalender med samme ugedage."
    )
    out = [line if a.startswith("Forbrugsprofil:") else a for a in assumptions]
    if info.net_of_pv and info.annual_export_kwh is not None:
        out.append(
            "Dit forbrug er målt efter egne solceller (nettomåling). Det samlede forbrug er "
            "genskabt som købt strøm + modelleret solcelleproduktion − solgt strøm "
            f"({_fmt(info.annual_export_kwh)} kWh/år solgt ifølge målingerne); hvor den målte "
            "eksport er større end modellen, er produktionen hævet tilsvarende. Uden batteri "
            "svarer købt og solgt strøm dermed til dine målinger."
        )
    elif info.net_of_pv:
        out.append(
            "Dit forbrug er målt efter egne solceller (nettomåling), og der er ikke angivet "
            "målt salg til nettet. Beregningen bruger derfor den købte strøm direkte og medregner "
            "ikke solcelleoverskud, som batteriet kunne gemme — besparelsen ved egetforbrug er "
            "undervurderet. Hent også produktionsmålepunktet i Eloverblik for et bedre resultat."
        )
    return out
