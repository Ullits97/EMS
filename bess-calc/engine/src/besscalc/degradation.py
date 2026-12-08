"""Combined calendar + cycle aging (SPEC §7.3).

State of health (SoH) is remaining capacity as a fraction of nominal. After
each simulated year:

    SoH_next = SoH - calendar_rate - EFC * (1 - EOL_SOH) / cycle_life

where EFC (equivalent full cycles) is the storage-side discharged energy
divided by that year's usable capacity, and the cycle term follows from the
datasheet definition of `cycle_life` (full equivalent cycles to 80% SoH).
Both terms are linear and absolute (fractions of nominal capacity). SoH is
floored so a heavily cycled battery keeps a small residual capacity rather
than vanishing; such a battery would in practice be replaced.
"""

from __future__ import annotations

from dataclasses import dataclass

EOL_SOH = 0.80
SOH_FLOOR = 0.50


@dataclass(frozen=True)
class AgingStep:
    soh_next: float
    calendar_loss: float
    cycle_loss: float


def equivalent_full_cycles(discharged_storage_kwh: float, usable_kwh: float) -> float:
    """Full equivalent cycles for a period: storage-side throughput / usable capacity."""
    if usable_kwh <= 0.0:
        return 0.0
    return max(discharged_storage_kwh, 0.0) / usable_kwh


def age_one_year(
    soh: float,
    efc: float,
    calendar_rate: float,
    cycle_life: int,
    floor: float = SOH_FLOOR,
) -> AgingStep:
    """Advance SoH by one year. `calendar_rate` is a fraction per year (0.015 = 1.5%).

    Losses are reported as actually applied, i.e. clipped by the floor
    (calendar first, then cycling).
    """
    cal = calendar_rate
    cyc = max(efc, 0.0) * (1.0 - EOL_SOH) / cycle_life
    room = max(soh - floor, 0.0)
    cal_applied = min(cal, room)
    cyc_applied = min(cyc, room - cal_applied)
    return AgingStep(
        soh_next=soh - cal_applied - cyc_applied,
        calendar_loss=cal_applied,
        cycle_loss=cyc_applied,
    )


def soh_schedule(
    efc_per_year: list[float],
    calendar_rate: float,
    cycle_life: int,
    floor: float = SOH_FLOOR,
) -> list[float]:
    """SoH at the start of each year plus the end-of-life value (len = years + 1)."""
    soh = [1.0]
    for efc in efc_per_year:
        soh.append(age_one_year(soh[-1], efc, calendar_rate, cycle_life, floor).soh_next)
    return soh


def end_of_life_year(soh_path: list[float], threshold: float = EOL_SOH) -> int | None:
    """1-based year at whose end SoH first reaches the threshold; None if never.

    `soh_path` is a schedule as returned by `soh_schedule` (index 0 = start of year 1).
    """
    for i, value in enumerate(soh_path[1:], start=1):
        if value <= threshold + 1e-12:
            return i
    return None


@dataclass
class AgingPath:
    """One strategy's aging trajectory over the simulated lifetime."""

    soh: list[float]  # start of each year, plus end of life (len = years + 1)
    efc: list[float]  # equivalent full cycles per year
    calendar_loss: float = 0.0  # cumulative, fraction of nominal capacity
    cycle_loss: float = 0.0  # cumulative, fraction of nominal capacity

    @classmethod
    def start(cls) -> AgingPath:
        return cls(soh=[1.0], efc=[])

    def advance(self, efc: float, calendar_rate: float, cycle_life: int) -> None:
        step = age_one_year(self.soh[-1], efc, calendar_rate, cycle_life)
        self.efc.append(efc)
        self.soh.append(step.soh_next)
        self.calendar_loss += step.calendar_loss
        self.cycle_loss += step.cycle_loss
