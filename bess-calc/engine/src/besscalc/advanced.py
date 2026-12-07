"""Advanced ("installer") overrides on top of a SimulationRequest.

Opt-in only: `SimulationRequest.advanced` defaults to None, in which case this
module is never consulted and every output is byte-identical to the plain
consumer flow. When the block is present (even empty) it is resolved into an
*effective* request and simulated by the normal engine path
(`economics.run_simulation` and everything it composes: dispatch, aging,
grid services, capacity tariff, day view, sensitivity, ...). The knobs the
consumer request cannot express are optional request fields that the core
honours when set and that default to the original behaviour:

* BatterySpec.discharge_power_kw / max_soc / end_of_life_soh
* PVSpec.yield_factor (tilt) / inverter_limit_kw
* ConsumptionSpec.ev_kwh_per_km / ev_charger_kw / ev_charge_*_hour / hp_annual_kwh
* SiteSpec.export_allowed / tariff_rates_dkk_kwh

They are part of the engine's cache keys (simulate.py) and of `input_echo`.
An empty block resolves to exactly the original request, so its numbers are
identical to the plain run (pinned by a test).

Units on the wire are installer friendly (percent, kW, hours); every field is
optional and validated with conservative bounds. Every override that is set
is echoed in `SimulationResult.advanced_used` and explained by an assumption
line in the requested language (texts.py, adv_* keys).

This module must not import `.models` at import time (models imports it).
"""

from __future__ import annotations

from functools import wraps
from typing import TYPE_CHECKING, Callable, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .texts import DEFAULT_LANGUAGE, format_number, normalize_language, text

if TYPE_CHECKING:  # pragma: no cover
    from .models import SimulationRequest, SimulationResult

_ConsumptionProfile = Literal["base", "base_ev", "base_hp", "base_ev_hp"]
_PriceArea = Literal["DK1", "DK2"]
_Dso = Literal["n1", "radius", "cerius"]
_TaxScenario = Literal["low_2026_27", "normalized_post_2027"]
_Strategy = Literal["self_consumption", "price_optimized"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class BatteryOverrides(_Strict):
    usable_capacity_kwh: float | None = Field(default=None, ge=0.5, le=200)
    charge_power_kw: float | None = Field(default=None, ge=0.1, le=50)
    discharge_power_kw: float | None = Field(default=None, ge=0.1, le=50)
    roundtrip_efficiency_pct: float | None = Field(default=None, ge=50, le=100)
    min_soc_pct: float | None = Field(default=None, ge=0, le=50)
    max_soc_pct: float | None = Field(default=None, ge=50, le=100)
    cycle_life: int | None = Field(default=None, ge=500, le=20000)
    calendar_degradation_pct_yr: float | None = Field(default=None, ge=0, le=10)
    end_of_life_pct: float | None = Field(default=None, ge=40, le=95)
    price_dkk: float | None = Field(default=None, gt=0, le=2_000_000)
    installation_cost_dkk: float | None = Field(default=None, ge=0, le=500_000)
    warranty_years: int | None = Field(default=None, ge=0, le=30)

    @model_validator(mode="after")
    def _soc_window(self) -> BatteryOverrides:
        lo = self.min_soc_pct if self.min_soc_pct is not None else 0.0
        hi = self.max_soc_pct if self.max_soc_pct is not None else 100.0
        if hi - lo < 10:
            raise ValueError("max_soc_pct must exceed min_soc_pct by at least 10 points")
        return self


class PVOverrides(_Strict):
    enabled: bool | None = Field(default=None, description="False removes PV, True adds it")
    kwp: float | None = Field(default=None, ge=0.5, le=50)
    azimuth_deg: float | None = Field(
        default=None, ge=0, le=360, description="Compass bearing: 90 = east, 180 = south"
    )
    tilt_deg: float | None = Field(default=None, ge=0, le=90)
    inverter_limit_kw: float | None = Field(default=None, ge=0.5, le=50)
    export_allowed: bool | None = None
    price_dkk: float | None = Field(default=None, gt=0, le=2_000_000)


class EVOverrides(_Strict):
    has_ev: bool = True
    km_per_year: float | None = Field(default=None, ge=0, le=100_000)
    kwh_per_km: float | None = Field(default=None, ge=0.08, le=0.40)
    charger_kw: float | None = Field(default=None, ge=1.4, le=22)
    charge_start_hour: int | None = Field(default=None, ge=0, le=23)
    charge_end_hour: int | None = Field(default=None, ge=0, le=23)

    @model_validator(mode="after")
    def _window(self) -> EVOverrides:
        if (
            self.charge_start_hour is not None
            and self.charge_end_hour is not None
            and self.charge_start_hour == self.charge_end_hour
        ):
            raise ValueError("charge window start and end must differ")
        return self


class HeatPumpOverrides(_Strict):
    annual_kwh: float = Field(ge=0, le=30_000)


class HouseholdOverrides(_Strict):
    annual_kwh: float | None = Field(default=None, ge=500, le=50_000)
    profile: _ConsumptionProfile | None = None


class TariffRateOverrides(_Strict):
    """DSO time-of-use rates [DKK/kWh ex VAT] by season and band name; hours
    stay those of the selected DSO in tariffs.yaml."""

    winter_low: float | None = Field(default=None, ge=0, le=5)
    winter_high: float | None = Field(default=None, ge=0, le=5)
    winter_peak: float | None = Field(default=None, ge=0, le=5)
    summer_low: float | None = Field(default=None, ge=0, le=5)
    summer_high: float | None = Field(default=None, ge=0, le=5)
    summer_peak: float | None = Field(default=None, ge=0, le=5)


class GridOverrides(_Strict):
    price_area: _PriceArea | None = None
    dso: _Dso | None = None
    tariff_rates_dkk_kwh: TariffRateOverrides | None = None
    tax_scenario: _TaxScenario | None = None
    supplier_markup_dkk_kwh: float | None = Field(default=None, ge=0, le=2)


class EconomicsOverrides(_Strict):
    discount_rate_pct: float | None = Field(default=None, ge=0, le=20)
    lifetime_years: int | None = Field(default=None, ge=1, le=30)
    spot_escalation_pct_yr: float | None = Field(default=None, ge=-10, le=15)
    tariff_escalation_pct_yr: float | None = Field(default=None, ge=-10, le=15)
    realism_factor: float | None = Field(default=None, ge=0.3, le=1.0)
    strategy: _Strategy | None = Field(
        default=None, description="Headline strategy for the installer view (both are computed)"
    )


class AdvancedOverrides(_Strict):
    battery: BatteryOverrides | None = None
    pv: PVOverrides | None = None
    ev: EVOverrides | None = None
    heat_pump: HeatPumpOverrides | None = None
    household: HouseholdOverrides | None = None
    grid: GridOverrides | None = None
    economics: EconomicsOverrides | None = None

    @model_validator(mode="after")
    def _composition(self) -> AdvancedOverrides:
        composed = self.ev is not None or self.heat_pump is not None
        if composed and self.household and self.household.profile not in (None, "base"):
            raise ValueError(
                "household.profile must be 'base' when ev/heat_pump are given "
                "(they are added as separate components)"
            )
        return self


class AdvancedParam(BaseModel):
    """One override as applied, for the installer's 'Parametre brugt' table."""

    key: str
    label_da: str
    label: str = Field(default="", description="label_da in the requested language")
    value: float | int | str | bool
    unit: str = Field(default="", description="Unit in the requested language")


# --- labels -------------------------------------------------------------------

# (group, field) -> unit key. Texts: adv_label_<group>_<field> (table label)
# and adv_phrase_<group>_<field> (lower-case phrase used in assumption lines).
# Units starting with "@" are catalogue keys (adv_unit_*), others are literal.
_UNITS: dict[tuple[str, str], str] = {
    ("battery", "usable_capacity_kwh"): "kWh",
    ("battery", "charge_power_kw"): "kW",
    ("battery", "discharge_power_kw"): "kW",
    ("battery", "roundtrip_efficiency_pct"): "%",
    ("battery", "min_soc_pct"): "%",
    ("battery", "max_soc_pct"): "%",
    ("battery", "cycle_life"): "@cycles",
    ("battery", "calendar_degradation_pct_yr"): "@pct_yr",
    ("battery", "end_of_life_pct"): "%",
    ("battery", "price_dkk"): "@dkk",
    ("battery", "installation_cost_dkk"): "@dkk",
    ("battery", "warranty_years"): "@years",
    ("pv", "enabled"): "",
    ("pv", "kwp"): "kWp",
    ("pv", "azimuth_deg"): "°",
    ("pv", "tilt_deg"): "°",
    ("pv", "inverter_limit_kw"): "kW",
    ("pv", "export_allowed"): "",
    ("pv", "price_dkk"): "@dkk",
    ("ev", "has_ev"): "",
    ("ev", "km_per_year"): "@km_yr",
    ("ev", "kwh_per_km"): "kWh/km",
    ("ev", "charger_kw"): "kW",
    ("ev", "charge_start_hour"): "@clock",
    ("ev", "charge_end_hour"): "@clock",
    ("heat_pump", "annual_kwh"): "@kwh_yr",
    ("household", "annual_kwh"): "@kwh_yr",
    ("household", "profile"): "",
    ("grid", "price_area"): "",
    ("grid", "dso"): "",
    ("grid", "tax_scenario"): "",
    ("grid", "supplier_markup_dkk_kwh"): "@dkk_kwh",
    ("economics", "discount_rate_pct"): "%",
    ("economics", "lifetime_years"): "@years",
    ("economics", "spot_escalation_pct_yr"): "@pct_yr",
    ("economics", "tariff_escalation_pct_yr"): "@pct_yr",
    ("economics", "realism_factor"): "",
    ("economics", "strategy"): "",
}

_GROUPS = ("battery", "pv", "ev", "heat_pump", "household", "grid", "economics")
_DSO_NAMES = {"n1": "N1", "radius": "Radius", "cerius": "Cerius"}


def _unit(language: str, unit: str) -> str:
    return text(language, f"adv_unit_{unit[1:]}") if unit.startswith("@") else unit


def _num(language: str, value: float) -> str:
    """Grouped number, up to 3 decimals with trailing zeros trimmed."""
    if float(value).is_integer():
        return format_number(language, value, 0)
    out = format_number(language, value, 3)
    mark = "," if normalize_language(language) == "da" else "."
    return out.rstrip("0").rstrip(mark)


def _fmt_value(language: str, value: object, unit: str) -> str:
    if isinstance(value, bool):
        return text(language, "adv_yes" if value else "adv_no")
    if isinstance(value, (int, float)):
        if unit == "@clock":
            return text(language, "adv_clock", hour=int(value))
        return f"{_num(language, float(value))} {_unit(language, unit)}".strip()
    value = str(value)
    if value in ("self_consumption", "price_optimized"):
        return text(language, f"adv_value_{value}")
    if value in ("low_2026_27", "normalized_post_2027"):
        return text(language, f"adv_value_{value}")
    return _DSO_NAMES.get(value, value)


def _flatten(adv: AdvancedOverrides) -> list[tuple[str, str, object]]:
    """(group, field, value) for every set override, in a stable order; tariff
    rates as ("grid", "tariff_rates_dkk_kwh.<band>", rate)."""
    out: list[tuple[str, str, object]] = []
    for group in _GROUPS:
        block = getattr(adv, group)
        if block is None:
            continue
        for name in type(block).model_fields:
            value = getattr(block, name)
            if value is None:
                continue
            if group == "grid" and name == "tariff_rates_dkk_kwh":
                for band, rate in value.model_dump().items():
                    if rate is not None:
                        out.append((group, f"{name}.{band}", rate))
                continue
            out.append((group, name, value))
    return out


def used_params(adv: AdvancedOverrides, language: str = DEFAULT_LANGUAGE) -> list[AdvancedParam]:
    """Every override that is set, for the installer's parameter table."""
    params: list[AdvancedParam] = []
    for group, name, value in _flatten(adv):
        if name.startswith("tariff_rates_dkk_kwh."):
            band = name.split(".", 1)[1]
            label_da = text("da", "adv_tariff_label", band=text("da", f"adv_band_{band}"))
            label = text(language, "adv_tariff_label", band=text(language, f"adv_band_{band}"))
            unit = _unit(language, "@dkk_kwh")
        else:
            label_da = text("da", f"adv_label_{group}_{name}")
            label = text(language, f"adv_label_{group}_{name}")
            unit = _UNITS[(group, name)]
            unit = "" if unit == "@clock" else _unit(language, unit)
        params.append(
            AdvancedParam(
                key=f"{group}.{name}", label_da=label_da, label=label, value=value, unit=unit
            )
        )
    return params


def _override_lines(adv: AdvancedOverrides, language: str) -> list[str]:
    lines: list[str] = []
    for group, name, value in _flatten(adv):
        if name.startswith("tariff_rates_dkk_kwh."):
            band = text(language, f"adv_band_{name.split('.', 1)[1]}")
            phrase = text(language, "adv_tariff_phrase", band=band)
            unit = "@dkk_kwh"
        else:
            phrase = text(language, f"adv_phrase_{group}_{name}")
            unit = _UNITS[(group, name)]
        shown = _fmt_value(language, value, unit)
        key = "adv_bool" if isinstance(value, bool) else "adv_set"
        line = text(language, key, phrase=phrase, value=shown)
        lines.append(line[:-1] if line.endswith("..") else line)
    return lines


# --- resolution -----------------------------------------------------------------

# Simple Danish (≈56°N) yield curve vs tilt, relative to the optimum ~38°:
# 0° ≈ 83 %, 90° ≈ 68 % of optimum. The bundled PVGIS profiles are at 35°.
_TILT_OPT = 38.0
_TILT_K = 0.00012
_PROFILE_TILT = 35.0
EV_DEFAULT_KM = 15_000.0


def _tilt_yield(tilt: float) -> float:
    return 1.0 - _TILT_K * (tilt - _TILT_OPT) ** 2


def map_orientation(azimuth_deg: float) -> str:
    """Nearest bundled profile for a compass azimuth (180 = south)."""
    dev = abs(((azimuth_deg - 180.0) + 180.0) % 360.0 - 180.0)
    if dev <= 22.5:
        return "S"
    if dev <= 67.5:
        return "SE_SW"
    return "E_W"


def pv_tilt_factor(tilt_deg: float | None) -> float:
    if tilt_deg is None:
        return 1.0
    return _tilt_yield(tilt_deg) / _tilt_yield(_PROFILE_TILT)


def _merge(model, changes: dict):
    """Validated copy of a sub-model with `changes`; the same object when empty
    (so an empty advanced block reproduces the request exactly)."""
    if not changes:
        return model
    return type(model).model_validate({**model.model_dump(), **changes})


def _battery(request: SimulationRequest, adv: AdvancedOverrides):
    b = adv.battery or BatteryOverrides()
    eco = adv.economics or EconomicsOverrides()
    base = request.battery
    ch: dict = {}
    if b.min_soc_pct is not None or b.max_soc_pct is not None:
        top = b.max_soc_pct / 100.0 if b.max_soc_pct is not None else (base.max_soc or 1.0)
        bottom = (
            b.min_soc_pct / 100.0
            if b.min_soc_pct is not None
            else max(0.0, top - base.depth_of_discharge)
        )
        ch["max_soc"] = top
        ch["depth_of_discharge"] = top - bottom
    window = ch.get("depth_of_discharge", base.depth_of_discharge)
    if b.usable_capacity_kwh is not None:
        ch["capacity_kwh"] = b.usable_capacity_kwh / window
    if b.charge_power_kw is not None:
        ch["power_kw"] = b.charge_power_kw
        if b.discharge_power_kw is None and base.discharge_power_kw is None:
            ch["discharge_power_kw"] = base.power_kw  # discharge keeps its limit
    if b.discharge_power_kw is not None:
        ch["discharge_power_kw"] = b.discharge_power_kw
    if b.roundtrip_efficiency_pct is not None:
        ch["roundtrip_efficiency"] = b.roundtrip_efficiency_pct / 100.0
    if b.calendar_degradation_pct_yr is not None:
        ch["calendar_degradation_pct_yr"] = b.calendar_degradation_pct_yr
    if b.cycle_life is not None:
        ch["cycle_life"] = b.cycle_life
    if b.end_of_life_pct is not None:
        ch["end_of_life_soh"] = b.end_of_life_pct / 100.0
    if b.price_dkk is not None or b.installation_cost_dkk:
        price = b.price_dkk if b.price_dkk is not None else base.price_dkk_installed
        ch["price_dkk_installed"] = price + (b.installation_cost_dkk or 0.0)
    if eco.lifetime_years is not None:
        ch["lifetime_years"] = eco.lifetime_years
    return _merge(base, ch)


def _pv(request: SimulationRequest, adv: AdvancedOverrides):
    from .models import PVSpec

    pvo = adv.pv or PVOverrides()
    base = request.pv
    enabled = pvo.enabled if pvo.enabled is not None else (base is not None or pvo.kwp is not None)
    if not enabled:
        return None
    if base is None:
        base = PVSpec(kwp=pvo.kwp or 6.0, orientation="S")
    ch: dict = {}
    if pvo.kwp is not None:
        ch["kwp"] = pvo.kwp
    if pvo.azimuth_deg is not None:
        ch["orientation"] = map_orientation(pvo.azimuth_deg)
    if pvo.tilt_deg is not None:
        ch["tilt_deg"] = int(round(pvo.tilt_deg))
        ch["yield_factor"] = pv_tilt_factor(pvo.tilt_deg)
    if pvo.inverter_limit_kw is not None:
        ch["inverter_limit_kw"] = pvo.inverter_limit_kw
    if pvo.price_dkk is not None:
        ch["price_dkk_installed"] = pvo.price_dkk
    return _merge(base, ch)


def _consumption(request: SimulationRequest, adv: AdvancedOverrides):
    from .components.consumption import ev_kwh_per_km, has_ev, has_hp, load_split

    hh = adv.household or HouseholdOverrides()
    base = request.consumption
    if adv.ev is None and adv.heat_pump is None:
        ch: dict = {}
        if hh.annual_kwh is not None:
            ch["annual_kwh"] = hh.annual_kwh
        if hh.profile is not None:
            ch["profile"] = hh.profile
        return _merge(base, ch)

    # Composed: household base + EV + heat pump as separate components; a
    # component without its own block is inherited from the request profile.
    split = load_split(base)
    household = hh.annual_kwh if hh.annual_kwh is not None else split.base_kwh
    ch = {"consumption_series": None}
    ev = adv.ev or EVOverrides()
    km = (
        ev.km_per_year
        if ev.km_per_year is not None
        else (base.ev_km_per_year if has_ev(base) else EV_DEFAULT_KM)
    )
    ev_on = (adv.ev.has_ev if adv.ev is not None else has_ev(base)) and km > 0
    ev_kwh = 0.0
    if ev_on:
        ch["ev_km_per_year"] = km
        for src, dst in (
            ("kwh_per_km", "ev_kwh_per_km"),
            ("charger_kw", "ev_charger_kw"),
            ("charge_start_hour", "ev_charge_start_hour"),
            ("charge_end_hour", "ev_charge_end_hour"),
        ):
            if getattr(ev, src) is not None:
                ch[dst] = getattr(ev, src)
        per_km = ch.get("ev_kwh_per_km") or ev_kwh_per_km(base)
        ev_kwh = km * per_km
    hp_on = adv.heat_pump is not None or has_hp(base)
    hp_kwh = 0.0
    if hp_on:
        hp_kwh = adv.heat_pump.annual_kwh if adv.heat_pump is not None else split.hp_kwh
        ch["hp_annual_kwh"] = hp_kwh
    ch["profile"] = "base" + ("_ev" if ev_on else "") + ("_hp" if hp_on else "")
    ch["annual_kwh"] = household + ev_kwh + hp_kwh
    return _merge(base, ch)


def resolve(request: SimulationRequest) -> SimulationRequest:
    """The effective request: `request` with every set override applied and
    `advanced` removed. An empty block gives back the same sub-models."""
    adv = request.advanced or AdvancedOverrides()
    grid = adv.grid or GridOverrides()
    eco = adv.economics or EconomicsOverrides()
    pvo = adv.pv or PVOverrides()

    site_ch: dict = {}
    if grid.price_area is not None:
        site_ch["price_area"] = grid.price_area
    if grid.dso is not None:
        site_ch["dso"] = grid.dso
        site_ch["dso_display_name"] = None
    if grid.supplier_markup_dkk_kwh is not None:
        site_ch["supplier_markup_dkk_kwh"] = grid.supplier_markup_dkk_kwh
    if pvo.export_allowed is not None:
        site_ch["export_allowed"] = pvo.export_allowed
    if grid.tariff_rates_dkk_kwh is not None:
        rates = {k: v for k, v in grid.tariff_rates_dkk_kwh.model_dump().items() if v is not None}
        site_ch["tariff_rates_dkk_kwh"] = rates or None

    sc_ch: dict = {}
    if grid.tax_scenario is not None:
        sc_ch["tax_scenario"] = grid.tax_scenario
    if eco.realism_factor is not None:
        sc_ch["realism_factor"] = eco.realism_factor
    if eco.discount_rate_pct is not None:
        sc_ch["discount_rate"] = eco.discount_rate_pct / 100.0
    if eco.spot_escalation_pct_yr is not None:
        sc_ch["spot_escalation_rate"] = eco.spot_escalation_pct_yr / 100.0
    if eco.tariff_escalation_pct_yr is not None:
        sc_ch["tariff_escalation_rate"] = eco.tariff_escalation_pct_yr / 100.0

    effective = request.model_copy(
        update={
            "battery": _battery(request, adv),
            "pv": _pv(request, adv),
            "consumption": _consumption(request, adv),
            "site": _merge(request.site, site_ch),
            "scenario": _merge(request.scenario, sc_ch),
            "advanced": None,
        }
    )
    # Re-validate the whole request (cross-field checks such as financing).
    return type(request).model_validate(effective.model_dump())


# --- explanation -----------------------------------------------------------------


def _note_lines(
    request: SimulationRequest, effective: SimulationRequest, language: str
) -> list[str]:
    from .components.consumption import ev_window_series, has_ev_window, load_split
    from .components.pv import pv_generation
    from .data import load_pv_profile

    adv = request.advanced or AdvancedOverrides()
    b = adv.battery or BatteryOverrides()
    pvo = adv.pv or PVOverrides()
    bat = effective.battery
    notes: list[str] = []
    if b.end_of_life_pct is not None:
        notes.append(text(language, "adv_note_eol", pct=_num(language, b.end_of_life_pct)))
    if b.warranty_years is not None and b.warranty_years < bat.lifetime_years:
        notes.append(
            text(language, "adv_note_warranty", years=bat.lifetime_years, warranty=b.warranty_years)
        )
    if b.charge_power_kw is not None or b.discharge_power_kw is not None:
        notes.append(text(language, "adv_note_power"))
    pv = effective.pv
    if pv is not None and (pvo.azimuth_deg is not None or pvo.tilt_deg is not None):
        notes.append(
            text(
                language,
                "adv_note_pv_approx",
                orientation=pv.orientation,
                factor=_num(language, round(pv.yield_factor or 1.0, 3)),
            )
        )
    if pv is not None and pv.inverter_limit_kw is not None:
        n = len(load_pv_profile(pv.orientation))
        lost = float(
            pv_generation(pv.model_copy(update={"inverter_limit_kw": None}), n).sum()
            - pv_generation(pv, n).sum()
        )
        notes.append(text(language, "adv_note_inverter", kwh=_num(language, round(lost))))
    if not effective.site.export_allowed:
        notes.append(text(language, "adv_note_no_export"))
    if adv.ev is not None or adv.heat_pump is not None:
        split = load_split(effective.consumption)
        parts = ""
        if split.ev_kwh > 0:
            parts += text(language, "adv_part_ev", kwh=_num(language, round(split.ev_kwh)))
        if split.hp_kwh > 0:
            parts += text(language, "adv_part_hp", kwh=_num(language, round(split.hp_kwh)))
        notes.append(
            text(
                language,
                "adv_note_composed",
                base=_num(language, round(split.base_kwh)),
                parts=parts,
            )
        )
        cons = effective.consumption
        if split.ev_kwh > 0 and has_ev_window(cons):
            n = len(load_pv_profile("S"))
            if ev_window_series(cons, split.ev_kwh, n)[1]:
                notes.append(text(language, "adv_note_ev_window_short"))
    if effective.site.tariff_rates_dkk_kwh:
        notes.append(text(language, "adv_note_tariff"))
    return notes


def assumption_lines(
    request: SimulationRequest, effective: SimulationRequest, language: str = DEFAULT_LANGUAGE
) -> list[str]:
    """One line per override plus the model approximations it implies."""
    adv = request.advanced or AdvancedOverrides()
    return _override_lines(adv, language) + _note_lines(request, effective, language)


# advanced-mode hook fields on the core models (see module docstring)
_PHYSICS_FIELDS = {
    "battery": ("discharge_power_kw", "max_soc", "end_of_life_soh"),
    "pv": ("yield_factor", "inverter_limit_kw"),
    "consumption": (
        "ev_kwh_per_km",
        "ev_charger_kw",
        "ev_charge_start_hour",
        "ev_charge_end_hour",
        "hp_annual_kwh",
    ),
    "site": ("tariff_rates_dkk_kwh",),
}


def advanced_requested(request: SimulationRequest) -> bool:
    """True when a request uses installer-only inputs: an `advanced` block or
    one of the physics fields it resolves to. The API requires an installer
    token for these."""
    if request.advanced is not None or not request.site.export_allowed:
        return True
    for part, names in _PHYSICS_FIELDS.items():
        model = getattr(request, part)
        if model is not None and any(getattr(model, n) is not None for n in names):
            return True
    return False


Runner = Callable[..., "SimulationResult"]


def with_advanced_mode(inner: Runner) -> Runner:
    """Wrap a `(request, language)` runner: a no-op unless `request.advanced`
    is set; then the effective request runs through `inner` (the normal
    pipeline) and the result echoes the original request plus the applied
    overrides and their assumption lines."""

    @wraps(inner)
    def wrapper(request: SimulationRequest, language: str = DEFAULT_LANGUAGE):
        if request.advanced is None:
            return inner(request, language)
        effective = resolve(request)
        result = inner(effective, language)
        return result.model_copy(
            update={
                "input_echo": request,
                "assumptions": result.assumptions + assumption_lines(request, effective, language),
                "advanced_used": used_params(request.advanced, language),
                "effective_input": effective,
            }
        )

    return wrapper
