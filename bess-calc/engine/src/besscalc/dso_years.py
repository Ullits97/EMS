"""Year-indexed DSO (netselskab) tariffs.

Each DSO in tariffs.yaml has one *sheet* per published tariff year: the
top-level `bands` / `feed_in_tariff_dkk_kwh` are the sheet of
`meta.dso_base_year` (2026), and `by_year: {2027: {...}}` adds later ones. A
sheet may set `winter_months` (a structural change such as N1 moving summer
to May-October); otherwise the Danish standard Oct-Mar applies.

Which sheet a calendar year uses is set by the rule (scenario option
`dso_tariff_rule`, see docs/nettariffer.md):

* ``published_then_flat`` (default): the year's own published sheet, else the
  latest earlier one held flat in real terms (no sheets are guessed).
* ``first_year_flat``: the sheet of simulation year 1 for every year (the
  behaviour before year-indexed DSO tariffs).

This module depends only on `data` (prices.py and simulate.py import it).
"""

from __future__ import annotations

from .data import DataError, load_defaults, load_tariffs

DEFAULT_RULE = "published_then_flat"
RULES = ("published_then_flat", "first_year_flat")
DEFAULT_WINTER_MONTHS = frozenset({10, 11, 12, 1, 2, 3})

_MONTHS_DA = (
    "januar", "februar", "marts", "april", "maj", "juni",
    "juli", "august", "september", "oktober", "november", "december",
)


def resolve_rule(rule: str | None) -> str:
    rule = DEFAULT_RULE if rule is None else rule
    if rule not in RULES:
        raise ValueError(f"unknown DSO tariff rule {rule!r}")
    return rule


def _dso_cfg(dso: str) -> dict:
    try:
        return load_tariffs()["dsos"][dso]
    except KeyError as exc:
        raise DataError(f"DSO {dso!r} not found in tariffs.yaml") from exc


def base_year() -> int:
    """Calendar year of the DSOs' top-level sheets."""
    meta = load_tariffs().get("meta", {})
    return int(meta.get("dso_base_year", load_defaults()["start_year"]))


def published_years(dso: str) -> list[int]:
    """Calendar years with a published sheet, ascending."""
    later = [int(y) for y in (_dso_cfg(dso).get("by_year") or {})]
    base = base_year()
    if any(y <= base for y in later):
        raise DataError(f"tariffs.yaml: {dso} by_year must be later than {base}")
    return [base, *sorted(later)]


def sheet_year(dso: str, year: int, rule: str | None = None) -> int:
    """Calendar year of the sheet that applies to `year` under `rule`."""
    if resolve_rule(rule) == "first_year_flat":
        year = int(load_defaults()["start_year"])
    years = published_years(dso)
    earlier = [y for y in years if y <= year]
    return earlier[-1] if earlier else years[0]


def sheet(dso: str, year: int) -> dict:
    """The sheet published for calendar year `year` (a `published_years` entry)."""
    cfg = _dso_cfg(dso)
    if year == base_year():
        return cfg
    by_year = cfg.get("by_year") or {}
    entry = by_year.get(year, by_year.get(str(year)))
    if entry is None:
        raise DataError(f"tariffs.yaml: no {year} sheet for {dso}")
    return entry


def winter_months(dso: str, year: int) -> frozenset[int]:
    months = sheet(dso, year).get("winter_months")
    return DEFAULT_WINTER_MONTHS if months is None else frozenset(int(m) for m in months)


def year_table(dso: str, start_year: int, years: int, rule: str | None = None) -> list[dict]:
    """Per simulation year: calendar year, sheet year used, and whether that
    is the year's own published tariff (`known`) or an assumption."""
    out = []
    for i in range(years):
        y = start_year + i
        sy = sheet_year(dso, y, rule)
        out.append({"year": y, "tariff_year": sy, "known": sy == y})
    return out


def _join_da(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " og " + items[-1]


def _summer_da(months: frozenset[int]) -> str:
    """'maj–oktober' for the (contiguous) months outside `months`."""
    summer = [m for m in range(1, 13) if m not in months]
    if not summer:
        return "ingen sommerperiode"
    return f"{_MONTHS_DA[summer[0] - 1]}–{_MONTHS_DA[summer[-1] - 1]}"


def assumption_da(
    dso: str, display_name: str, start_year: int, years: int, rule: str | None = None
) -> str:
    """Danish assumption line: which DSO tariff years are published vs assumed."""
    end = start_year + years - 1
    table = year_table(dso, start_year, years, rule)
    if resolve_rule(rule) == "first_year_flat":
        y1 = table[0]["tariff_year"]
        later = [str(y) for y in published_years(dso) if start_year < y <= end]
        text = f"Nettarif ({display_name}): {y1}-tariffen bruges i alle år (valgt regel)"
        if later:
            text += f"; offentliggjorte tariffer for {_join_da(later)} er ikke medregnet"
        return text + "."
    known = [str(r["year"]) for r in table if r["known"]]
    assumed = [r for r in table if not r["known"]]
    text = f"Nettarif ({display_name}): offentliggjorte tariffer for {_join_da(known)}"
    if assumed:
        first, sy = assumed[0]["year"], assumed[0]["tariff_year"]
        text += (
            f"; fra {first} er {sy}-tariffen fastholdt i faste priser (antagelse – "
            "senere tariffer er ikke offentliggjort)"
        )
    text += "."
    pub = [y for y in published_years(dso) if y <= end]
    for prev, cur in zip(pub, pub[1:]):
        if cur > start_year and winter_months(dso, cur) != winter_months(dso, prev):
            text += (
                f" Fra {cur} gælder sommertariffen i {_summer_da(winter_months(dso, cur))} "
                f"(før {_summer_da(winter_months(dso, prev))})."
            )
    return text
