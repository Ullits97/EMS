"""Advanced ("installer") overrides on top of a SimulationRequest.

Opt-in only: `SimulationRequest.advanced` defaults to None, in which case the
engine never touches this module and every output is byte-identical to the
plain consumer flow. When the block is present (even empty), the request is
resolved into an *effective* request plus a small context of physics/price
knobs that the base models cannot express, and simulated by
`advanced_sim.simulate_lifetime_advanced`.

Units on the wire are installer friendly (percent, kW, hours); every field is
optional and validated with conservative min/max bounds. Every override that
is set is echoed back in `SimulationResult.advanced_used` and as a Danish
assumption line ("Avanceret: batteriets virkningsgrad sat til 88 %").

This module must not import `.models` at import time (models imports it);
functions that need the base models import them lazily.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, ConfigDict, Field, model_serializer, model_validator

if TYPE_CHECKING:  # pragma: no cover
    from .models import SimulationRequest, SimulationResult

_ConsumptionProfile = Literal["base", "base_ev", "base_hp", "base_ev_hp"]
_PriceArea = Literal["DK1", "DK2"]
_Dso = Literal["n1", "radius", "cerius"]
_TaxScenario = Literal["low_2026_27", "normalized_post_2027"]
_Strategy = Literal["self_consumption", "price_optimized"]


def omit_none_keys(*keys: str):
    """Wrap-serializer for the base models' advanced-mode hook fields: drops
    the given keys from the output while they are None, so requests and
    results without an `advanced` block serialize byte-identically to before."""

    def _serialize(self, handler):
        data = handler(self)
        if isinstance(data, dict):
            for key in keys:
                if key in data and data[key] is None:
                    del data[key]
        return data

    return model_serializer(mode="wrap")(_serialize)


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
    def _soc_window(self) -> "BatteryOverrides":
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
    def _window(self) -> "EVOverrides":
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
    def _composition(self) -> "AdvancedOverrides":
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
    value: float | int | str | bool
    unit: str = ""


# --- resolution ------------------------------------------------------------

# (group, field) -> (Danish label used in tables, Danish phrase for the
# assumption line, unit). The phrase is lower-case and reads after
# "Avanceret: ".
_LABELS: dict[tuple[str, str], tuple[str, str, str]] = {
    ("battery", "usable_capacity_kwh"): ("Brugbar kapacitet", "batteriets brugbare kapacitet", "kWh"),
    ("battery", "charge_power_kw"): ("Ladeeffekt", "batteriets ladeeffekt", "kW"),
    ("battery", "discharge_power_kw"): ("Afladeeffekt", "batteriets afladeeffekt", "kW"),
    ("battery", "roundtrip_efficiency_pct"): ("Virkningsgrad (round-trip)", "batteriets virkningsgrad", "%"),
    ("battery", "min_soc_pct"): ("Min. ladetilstand", "batteriets min. ladetilstand", "%"),
    ("battery", "max_soc_pct"): ("Maks. ladetilstand", "batteriets maks. ladetilstand", "%"),
    ("battery", "cycle_life"): ("Cykluslevetid", "batteriets cykluslevetid (til 80 %)", "cykler"),
    ("battery", "calendar_degradation_pct_yr"): ("Kalenderdegradering", "batteriets kalenderdegradering", "%/år"),
    ("battery", "end_of_life_pct"): ("Levetidsgrænse (SoH)", "batteriets levetidsgrænse", "%"),
    ("battery", "price_dkk"): ("Batteripris", "batteriprisen", "kr."),
    ("battery", "installation_cost_dkk"): ("Installationsomkostning", "installationsomkostningen", "kr."),
    ("battery", "warranty_years"): ("Garanti", "batteriets garanti", "år"),
    ("pv", "enabled"): ("Solceller", "solceller", ""),
    ("pv", "kwp"): ("Solcellestørrelse", "solcelleanlæggets størrelse", "kWp"),
    ("pv", "azimuth_deg"): ("Orientering (azimut)", "solcellernes azimut", "°"),
    ("pv", "tilt_deg"): ("Hældning", "solcellernes hældning", "°"),
    ("pv", "inverter_limit_kw"): ("Inverterbegrænsning", "inverterbegrænsningen", "kW"),
    ("pv", "export_allowed"): ("Eksport tilladt", "eksport af solcelleoverskud", ""),
    ("pv", "price_dkk"): ("Solcellepris", "solcelleprisen", "kr."),
    ("ev", "has_ev"): ("Elbil", "elbil", ""),
    ("ev", "km_per_year"): ("Kørsel", "elbilens kørsel", "km/år"),
    ("ev", "kwh_per_km"): ("Elbilens forbrug", "elbilens forbrug", "kWh/km"),
    ("ev", "charger_kw"): ("Ladeboks", "ladeboksens effekt", "kW"),
    ("ev", "charge_start_hour"): ("Ladevindue start", "ladevinduets start", "kl."),
    ("ev", "charge_end_hour"): ("Ladevindue slut", "ladevinduets slut", "kl."),
    ("heat_pump", "annual_kwh"): ("Varmepumpe", "varmepumpens årsforbrug", "kWh/år"),
    ("household", "annual_kwh"): ("Husstandens forbrug", "husstandens årsforbrug", "kWh/år"),
    ("household", "profile"): ("Forbrugsprofil", "forbrugsprofilen", ""),
    ("grid", "price_area"): ("Elområde", "elområdet", ""),
    ("grid", "dso"): ("Netselskab", "netselskabet", ""),
    ("grid", "tax_scenario"): ("Afgiftsscenarie", "afgiftsscenariet", ""),
    ("grid", "supplier_markup_dkk_kwh"): ("Leverandørtillæg", "leverandørtillægget", "kr./kWh"),
    ("economics", "discount_rate_pct"): ("Diskonteringsrente", "diskonteringsrenten", "%"),
    ("economics", "lifetime_years"): ("Levetid", "levetiden", "år"),
    ("economics", "spot_escalation_pct_yr"): ("Spotprisudvikling", "spotprisudviklingen", "%/år"),
    ("economics", "tariff_escalation_pct_yr"): ("Tarifudvikling", "tarifudviklingen", "%/år"),
    ("economics", "realism_factor"): ("Realismefaktor", "realismefaktoren", ""),
    ("economics", "strategy"): ("Valgt styring", "den valgte styring", ""),
}

_TARIFF_LABELS = {
    "winter_low": "vinter lav",
    "winter_high": "vinter høj",
    "winter_peak": "vinter spids",
    "summer_low": "sommer lav",
    "summer_high": "sommer høj",
    "summer_peak": "sommer spids",
}

_VALUE_LABELS = {
    "self_consumption": "standardstyring (egetforbrug)",
    "price_optimized": "prisoptimeret styring",
    "low_2026_27": "lav elafgift 2026-27",
    "normalized_post_2027": "normaliseret elafgift",
    "n1": "N1",
    "radius": "Radius",
    "cerius": "Cerius",
}


def _fmt_number(value: float) -> str:
    """Danish number format: thousands '.', decimal ','; trims trailing zeros."""
    if float(value).is_integer():
        return f"{int(value):,}".replace(",", ".")
    text = f"{value:,.3f}".rstrip("0").rstrip(".")
    return text.replace(",", "X").replace(".", ",").replace("X", ".")


def _fmt_value(value: object, unit: str) -> str:
    if isinstance(value, bool):
        return "ja" if value else "nej"
    if isinstance(value, (int, float)):
        if unit == "kl.":
            return f"kl. {int(value):02d}"
        return f"{_fmt_number(float(value))} {unit}".strip()
    return _VALUE_LABELS.get(str(value), str(value))


def used_params(adv: AdvancedOverrides) -> list[AdvancedParam]:
    """Flatten every override that is set, in a stable order."""
    params: list[AdvancedParam] = []
    for group in ("battery", "pv", "ev", "heat_pump", "household", "grid", "economics"):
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
                        params.append(
                            AdvancedParam(
                                key=f"grid.tariff_rates_dkk_kwh.{band}",
                                label_da=f"Nettarif {_TARIFF_LABELS[band]}",
                                value=rate,
                                unit="kr./kWh",
                            )
                        )
                continue
            label, _phrase, unit = _LABELS[(group, name)]
            params.append(AdvancedParam(key=f"{group}.{name}", label_da=label, value=value, unit=unit))
    return params


def assumption_lines(adv: AdvancedOverrides, ctx: "AdvancedContext") -> list[str]:
    """Danish assumption lines: one per override plus model approximations."""
    lines: list[str] = []
    for p in used_params(adv):
        if p.key.startswith("grid.tariff_rates_dkk_kwh."):
            phrase = f"nettariffen ({p.label_da.removeprefix('Nettarif ')})"
        else:
            group, name = p.key.split(".", 1)
            phrase = _LABELS[(group, name)][1]
        text = _fmt_value(p.value, p.unit)
        if isinstance(p.value, bool):
            lines.append(f"Avanceret: {phrase}: {text}.")
        else:
            end = "" if text.endswith(".") else "."
            lines.append(f"Avanceret: {phrase} sat til {text}{end}")
    lines.extend(ctx.notes)
    return lines


@dataclass
class AdvancedContext:
    """Knobs the base models cannot express, consumed by advanced_sim."""

    min_soc: float  # fraction of nominal capacity
    max_soc: float
    charge_kw: float
    discharge_kw: float
    cycle_life: int | None  # set -> cycle aging enabled
    end_of_life: float | None  # SoH fraction; below it the battery stops contributing
    pv_factor: float  # tilt/azimuth yield correction vs the mapped profile
    inverter_limit_kw: float | None
    export_allowed: bool
    ev: EVOverrides | None  # explicit EV component (None -> profile-based load)
    heat_pump_kwh: float | None  # explicit HP component
    household_kwh: float  # household base when composing
    composed_load: bool
    tariff_rates: dict[str, float]  # "winter_low" -> DKK/kWh ex VAT
    spot_escalation: float  # fraction per year
    tariff_escalation: float
    strategy: str
    warranty_years: int | None
    notes: list[str] = field(default_factory=list)


# Simple Danish (≈56°N) yield curve vs tilt, relative to the optimum ~38°:
# 0° ≈ 83 %, 90° ≈ 68 % of optimum. The bundled PVGIS profiles are at 35°.
_TILT_OPT = 38.0
_TILT_K = 0.00012
_PROFILE_TILT = 35.0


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


def resolve(request: "SimulationRequest") -> tuple["SimulationRequest", AdvancedContext]:
    """Build the effective base request + advanced context."""
    from .models import BatterySpec, ConsumptionSpec, PVSpec, ScenarioConfig, SiteSpec

    adv = request.advanced or AdvancedOverrides()
    b = adv.battery or BatteryOverrides()
    pvo = adv.pv or PVOverrides()
    hh = adv.household or HouseholdOverrides()
    grid = adv.grid or GridOverrides()
    eco = adv.economics or EconomicsOverrides()
    base_b = request.battery
    notes: list[str] = []

    # Battery SoC window: explicit min/max SoC, else the spec's DoD at the top.
    max_soc = b.max_soc_pct / 100.0 if b.max_soc_pct is not None else 1.0
    if b.min_soc_pct is not None:
        min_soc = b.min_soc_pct / 100.0
    else:
        min_soc = max(0.0, max_soc - base_b.depth_of_discharge)
    window = max_soc - min_soc
    if b.usable_capacity_kwh is not None:
        nominal = b.usable_capacity_kwh / window
    else:
        nominal = base_b.capacity_kwh
    charge_kw = b.charge_power_kw if b.charge_power_kw is not None else base_b.power_kw
    discharge_kw = b.discharge_power_kw if b.discharge_power_kw is not None else base_b.power_kw
    price = b.price_dkk if b.price_dkk is not None else base_b.price_dkk_installed
    if b.installation_cost_dkk:
        price += b.installation_cost_dkk
    lifetime = eco.lifetime_years if eco.lifetime_years is not None else base_b.lifetime_years

    battery = BatterySpec(
        name=base_b.name,
        capacity_kwh=nominal,
        power_kw=max(charge_kw, discharge_kw),
        roundtrip_efficiency=(
            b.roundtrip_efficiency_pct / 100.0
            if b.roundtrip_efficiency_pct is not None
            else base_b.roundtrip_efficiency
        ),
        depth_of_discharge=(
            base_b.depth_of_discharge
            if b.min_soc_pct is None and b.max_soc_pct is None
            else min(window, 1.0)
        ),
        calendar_degradation_pct_yr=(
            b.calendar_degradation_pct_yr
            if b.calendar_degradation_pct_yr is not None
            else base_b.calendar_degradation_pct_yr
        ),
        cycle_life=b.cycle_life if b.cycle_life is not None else base_b.cycle_life,
        lifetime_years=lifetime,
        price_dkk_installed=price,
    )
    if b.cycle_life is not None:
        notes.append(
            "Avanceret: cyklusaldring medregnes (20 % kapacitetstab ved den angivne "
            "cykluslevetid, lineært i ækvivalente fulde cyklusser) oven i kalenderdegraderingen."
        )
    if b.end_of_life_pct is not None:
        notes.append(
            f"Avanceret: når batteriets restkapacitet falder under {_fmt_number(b.end_of_life_pct)} %, "
            "regnes det som udtjent og giver ingen besparelse resten af perioden "
            "(udskiftning er ikke medregnet)."
        )
    if b.warranty_years is not None and b.warranty_years < lifetime:
        notes.append(
            f"Avanceret: beregningsperioden ({lifetime} år) er længere end garantien "
            f"({b.warranty_years} år)."
        )

    # PV.
    pv_enabled = pvo.enabled if pvo.enabled is not None else (request.pv is not None or pvo.kwp is not None)
    pv: PVSpec | None = None
    pv_factor = 1.0
    if pv_enabled:
        base_pv = request.pv
        kwp = pvo.kwp if pvo.kwp is not None else (base_pv.kwp if base_pv else 6.0)
        orientation = (
            map_orientation(pvo.azimuth_deg)
            if pvo.azimuth_deg is not None
            else (base_pv.orientation if base_pv else "S")
        )
        tilt = pvo.tilt_deg if pvo.tilt_deg is not None else (base_pv.tilt_deg if base_pv else 35)
        pv_price = pvo.price_dkk if pvo.price_dkk is not None else (
            base_pv.price_dkk_installed if base_pv else None
        )
        pv = PVSpec(kwp=kwp, orientation=orientation, tilt_deg=int(round(tilt)), price_dkk_installed=pv_price)
        pv_factor = pv_tilt_factor(pvo.tilt_deg)
        if pvo.azimuth_deg is not None or pvo.tilt_deg is not None:
            notes.append(
                "Avanceret: solcelleproduktionen er tilnærmet — azimut afrundes til nærmeste "
                f"profil ({orientation}) og hældningen skalerer årsudbyttet med faktor "
                f"{_fmt_number(round(pv_factor, 3))} i forhold til profilens 35°."
            )
        if pvo.inverter_limit_kw is not None:
            notes.append(
                "Avanceret: solcelleproduktion over inverterbegrænsningen afskæres (tabes) "
                "kvarter for kvarter."
            )
    export_allowed = pvo.export_allowed if pvo.export_allowed is not None else True
    if not export_allowed:
        notes.append(
            "Avanceret: eksport ikke tilladt — overskydende solcellestrøm afregnes til 0 kr. "
            "(svarer til nulstilling/afskæring)."
        )

    # Consumption.
    composed = adv.ev is not None or adv.heat_pump is not None
    household_kwh = hh.annual_kwh if hh.annual_kwh is not None else request.consumption.annual_kwh
    ev = adv.ev if (adv.ev is not None and adv.ev.has_ev) else None
    hp_kwh = adv.heat_pump.annual_kwh if adv.heat_pump is not None else None
    if composed:
        ev_kwh = ev_annual_kwh(ev) if ev is not None else 0.0
        total = household_kwh + ev_kwh + (hp_kwh or 0.0)
        consumption = ConsumptionSpec(annual_kwh=total, profile="base")
        notes.append(
            "Avanceret: forbruget er sammensat af grundprofil "
            f"({_fmt_number(round(household_kwh))} kWh/år)"
            + (f" + elbil ({_fmt_number(round(ev_kwh))} kWh/år)" if ev is not None else "")
            + (f" + varmepumpe ({_fmt_number(round(hp_kwh))} kWh/år)" if hp_kwh else "")
            + "."
        )
    else:
        consumption = ConsumptionSpec(
            annual_kwh=household_kwh,
            profile=hh.profile if hh.profile is not None else request.consumption.profile,
        )

    site = SiteSpec(
        price_area=grid.price_area or request.site.price_area,
        dso=grid.dso or request.site.dso,
        supplier_markup_dkk_kwh=(
            grid.supplier_markup_dkk_kwh
            if grid.supplier_markup_dkk_kwh is not None
            else request.site.supplier_markup_dkk_kwh
        ),
    )
    scenario = ScenarioConfig(
        tax_scenario=grid.tax_scenario or request.scenario.tax_scenario,
        realism_factor=(
            eco.realism_factor if eco.realism_factor is not None else request.scenario.realism_factor
        ),
        discount_rate=(
            eco.discount_rate_pct / 100.0
            if eco.discount_rate_pct is not None
            else request.scenario.discount_rate
        ),
    )
    tariff_rates = (
        {k: v for k, v in grid.tariff_rates_dkk_kwh.model_dump().items() if v is not None}
        if grid.tariff_rates_dkk_kwh
        else {}
    )
    if tariff_rates:
        notes.append(
            "Avanceret: nettariffen er tilpasset; tidsbåndenes timer følger det valgte netselskab."
        )
    spot_esc = (eco.spot_escalation_pct_yr or 0.0) / 100.0
    tariff_esc = (eco.tariff_escalation_pct_yr or 0.0) / 100.0
    if spot_esc or tariff_esc:
        notes.append(
            "Avanceret: spotpris og nettarif fremskrives årligt med de angivne procenter "
            "(leverandørtillæg og elafgift følger ikke med); styringen planlægges på ny hvert år."
        )

    effective = request.model_copy(
        update={
            "battery": battery,
            "pv": pv,
            "consumption": consumption,
            "site": site,
            "scenario": scenario,
            "advanced": None,
        }
    )
    ctx = AdvancedContext(
        min_soc=min_soc,
        max_soc=max_soc,
        charge_kw=charge_kw,
        discharge_kw=discharge_kw,
        cycle_life=b.cycle_life,
        end_of_life=b.end_of_life_pct / 100.0 if b.end_of_life_pct is not None else None,
        pv_factor=pv_factor,
        inverter_limit_kw=pvo.inverter_limit_kw if pv is not None else None,
        export_allowed=export_allowed,
        ev=ev,
        heat_pump_kwh=hp_kwh,
        household_kwh=household_kwh,
        composed_load=composed,
        tariff_rates=tariff_rates,
        spot_escalation=spot_esc,
        tariff_escalation=tariff_esc,
        strategy=eco.strategy or "price_optimized",
        warranty_years=b.warranty_years,
        notes=notes,
    )
    return effective, ctx


EV_DEFAULT_KM = 15_000.0
EV_DEFAULT_KWH_PER_KM = 0.18
EV_DEFAULT_CHARGER_KW = 11.0
EV_DEFAULT_START = 23
EV_DEFAULT_END = 6


def ev_annual_kwh(ev: EVOverrides) -> float:
    km = ev.km_per_year if ev.km_per_year is not None else EV_DEFAULT_KM
    per_km = ev.kwh_per_km if ev.kwh_per_km is not None else EV_DEFAULT_KWH_PER_KM
    return km * per_km


def run_advanced_simulation(request: "SimulationRequest") -> "SimulationResult":
    """Advanced pipeline: resolve overrides, simulate, build the same result
    shape as the base pipeline plus `advanced_used`."""
    from . import economics as eco
    from .advanced_sim import simulate_lifetime_advanced
    from .models import SimulationResult

    effective, ctx = resolve(request)
    raw = simulate_lifetime_advanced(effective, ctx)
    realism = effective.scenario.realism_factor
    strategies = {s.name: s for s in eco.make_strategies()}

    a_years = raw.years["self_consumption"]
    b_years = raw.years["price_optimized"]
    b_headline = [eco._blend(b, a, realism) for b, a in zip(b_years, a_years)]
    result_strategies = {
        "self_consumption": eco._strategy_economics(
            "self_consumption", strategies["self_consumption"].label_da, a_years, a_years, effective
        ),
        "price_optimized": eco._strategy_economics(
            "price_optimized", strategies["price_optimized"].label_da, b_headline, b_years, effective
        ),
    }
    adv = request.advanced or AdvancedOverrides()
    return SimulationResult(
        strategies=result_strategies,
        reference_year=raw.reference_year,
        assumptions=eco.build_assumptions(effective, raw) + assumption_lines(adv, ctx),
        input_echo=request,
        cost_without_pv_dkk_year1=raw.no_pv_years[0],
        pv_economics=eco._pv_economics(effective, raw),
        package_economics=eco._package_economics(effective, raw, b_headline, b_years),
        advanced_used=used_params(adv),
        effective_input=effective,
    )
