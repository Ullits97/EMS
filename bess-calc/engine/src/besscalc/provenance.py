"""Provenance of config values and reference data.

Every tariff/tax value in config/*.yaml carries `source`, `valid_from`,
`valid_to` and `verified` (schema in the tariffs.yaml header). This module
walks the annotated config, answers "which values does this simulation use
and are they verified / valid for the simulated years", and summarizes the
reference-data provenance in data/reference/meta.json.

Used by the engine (one consolidated assumption line), the API
(/api/v1/data-status) and tools/check_config.py.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date
from typing import Any, Iterable, Iterator

from .data import PROVENANCE_KEYS, load_config_raw, load_reference_meta, load_spot
from .texts import DEFAULT_LANGUAGE, text

CONFIG_FILES = ("tariffs.yaml", "taxes.yaml")
PRICE_AREAS = ("DK1", "DK2")


@dataclass(frozen=True)
class ConfigValue:
    """One numeric config value with its effective provenance."""

    file: str
    path: str  # dotted path, e.g. "dsos.radius.bands[winter/peak]"
    value: float
    source: str | None
    valid_from: date | None
    valid_to: date | None
    verified: bool
    note: str | None = None

    @property
    def has_provenance(self) -> bool:
        return bool(self.source)

    def covers_year(self, year: int) -> bool:
        """True if the value is valid for the whole calendar year."""
        if self.valid_from is not None and self.valid_from > date(year, 1, 1):
            return False
        if self.valid_to is not None and self.valid_to < date(year, 12, 31):
            return False
        return True

    def is_expired(self, as_of: date) -> bool:
        return self.valid_to is not None and self.valid_to < as_of

    def to_dict(self) -> dict:
        d = asdict(self)
        d["valid_from"] = self.valid_from.isoformat() if self.valid_from else None
        d["valid_to"] = self.valid_to.isoformat() if self.valid_to else None
        return d


def _as_date(raw: Any, where: str) -> date | None:
    if raw is None or raw == "":
        return None
    if isinstance(raw, date):
        return raw
    try:
        return date.fromisoformat(str(raw))
    except ValueError as exc:
        raise ValueError(f"{where}: invalid date {raw!r} (expected YYYY-MM-DD)") from exc


def _is_number(x: Any) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _label(item: Any, i: int) -> str:
    if isinstance(item, dict) and "season" in item and "name" in item:
        return f"[{item['season']}/{item['name']}]"
    return f"[{i}]"


def iter_config_values(raw: dict, file: str) -> Iterator[ConfigValue]:
    """Yield every numeric value of an annotated config tree.

    Provenance keys on a mapping apply to everything beneath it (nearest
    wins). Skips the legacy `meta` block and `_`-prefixed anchor holders.
    """

    def walk(node: Any, path: str, inherited: dict) -> Iterator[ConfigValue]:
        if isinstance(node, dict):
            prov = dict(inherited)
            prov.update({k: v for k, v in node.items() if k in PROVENANCE_KEYS})
            if "value" in node and set(node) - {"value"} <= PROVENANCE_KEYS:
                if _is_number(node["value"]):
                    yield _make(path, node["value"], prov)
                return
            for key, val in node.items():
                if key in PROVENANCE_KEYS:
                    continue
                if not path and isinstance(key, str) and (key == "meta" or key.startswith("_")):
                    continue
                yield from walk(val, f"{path}.{key}" if path else str(key), prov)
        elif isinstance(node, list):
            for i, item in enumerate(node):
                yield from walk(item, f"{path}{_label(item, i)}", inherited)
        elif _is_number(node):
            yield _make(path, node, inherited)

    def _make(path: str, value: Any, prov: dict) -> ConfigValue:
        # Bands: "dsos.radius.bands[winter/peak].rate_dkk_kwh" -> drop the
        # field name so paths read naturally.
        if path.endswith(".rate_dkk_kwh"):
            path = path[: -len(".rate_dkk_kwh")]
        where = f"{file}:{path}"
        return ConfigValue(
            file=file,
            path=path,
            value=float(value),
            source=(str(prov["source"]).strip() or None) if prov.get("source") else None,
            valid_from=_as_date(prov.get("valid_from"), where),
            valid_to=_as_date(prov.get("valid_to"), where),
            verified=prov.get("verified") is True,
            note=(str(prov["note"]).strip() if prov.get("note") else None),
        )

    yield from walk(raw, "", {})


def all_config_values(configs: dict[str, dict] | None = None) -> list[ConfigValue]:
    """All tariff/tax values. `configs` maps file name -> annotated tree
    (defaults to the bundled config)."""
    if configs is None:
        configs = {name: load_config_raw(name) for name in CONFIG_FILES}
    out: list[ConfigValue] = []
    for name, raw in configs.items():
        out.extend(iter_config_values(raw, name))
    return out


def values_used(
    dso: str,
    tax_scenario: str,
    years: Iterable[int],
    values: list[ConfigValue] | None = None,
) -> dict[int, list[ConfigValue]]:
    """Config values a simulation uses, per simulated year.

    Mirrors prices.py: the DSO's bands, VAT, feed-in fees, and the
    year-indexed entries — each Energinet tariff and the elafgift for
    (scenario, year) — taken for that year or else the "default" entry. A
    plain (not year-indexed) Energinet value applies to every year.
    """
    values = all_config_values() if values is None else values
    by_path = {v.path: v for v in values}
    static = [
        v
        for v in values
        if v.path.startswith(f"dsos.{dso}.bands")
        or v.path in ("vat_rate", "feed_in_fees_dkk_kwh")
    ]
    energinet_keys = sorted({v.path.split(".")[1] for v in values if v.path.startswith("energinet.")})

    def for_year(prefix: str, year: int) -> ConfigValue | None:
        return by_path.get(f"{prefix}.{year}") or by_path.get(f"{prefix}.default") or by_path.get(prefix)

    out: dict[int, list[ConfigValue]] = {}
    for year in years:
        used = list(static)
        prefixes = [f"energinet.{k}" for k in energinet_keys]
        prefixes.append(f"elafgift_dkk_kwh.{tax_scenario}")
        for prefix in prefixes:
            v = for_year(prefix, year)
            if v is not None:
                used.append(v)
        out[year] = used
    return out


def _year_ranges(years: list[int]) -> str:
    """[2027, 2028, 2029, 2031] -> "2027–2029, 2031"."""
    parts: list[str] = []
    years = sorted(set(years))
    i = 0
    while i < len(years):
        j = i
        while j + 1 < len(years) and years[j + 1] == years[j] + 1:
            j += 1
        parts.append(str(years[i]) if i == j else f"{years[i]}–{years[j]}")
        i = j + 1
    return ", ".join(parts)


def data_quality_note(
    dso: str,
    tax_scenario: str,
    years: Iterable[int],
    meta: dict | None = None,
    values: list[ConfigValue] | None = None,
    language: str = DEFAULT_LANGUAGE,
) -> str | None:
    """One consolidated assumption/warning line about the data basis (texts
    catalogue, Danish by default), or None when data is real, every used
    value is verified and valid for every simulated year.

    Starts with "ADVARSEL"/"WARNING" only for synthetic reference data (the
    widget renders that as the critical banner); unverified rates contain
    "ikke verificeret"/"not verified" (widget warning callout).
    """
    meta = load_reference_meta() if meta is None else meta
    years = list(years)
    per_year = values_used(dso, tax_scenario, years, values)

    used: dict[str, ConfigValue] = {}
    for vs in per_year.values():
        for v in vs:
            used[v.path] = v
    unverified = [v for v in used.values() if not v.verified]

    outside_years: list[int] = []
    outside_paths: set[str] = set()
    for year, vs in per_year.items():
        bad = [v for v in vs if not v.covers_year(year)]
        if bad:
            outside_years.append(year)
            outside_paths.update(v.path for v in bad)

    synthetic = bool(meta.get("synthetic"))
    parts: list[str] = []
    if synthetic:
        parts.append(text(language, "dq_part_synthetic"))
    if unverified:
        parts.append(
            text(language, "dq_part_unverified", unverified=len(unverified), used=len(used))
        )
    if outside_years:
        parts.append(
            text(
                language,
                "dq_part_outside",
                count=len(outside_paths),
                years=_year_ranges(outside_years),
            )
        )
    if not parts:
        return None
    joined = "; ".join(parts)
    if synthetic:
        return text(language, "dq_synthetic", details=joined)
    details = f"{joined[0].upper()}{joined[1:]}"
    return text(language, "dq_unverified" if unverified else "dq_note", details=details)


def config_status(values: list[ConfigValue] | None = None, as_of: date | None = None) -> dict:
    values = all_config_values() if values is None else values
    as_of = as_of or date.today()
    by_file: dict[str, dict] = {}
    for v in values:
        f = by_file.setdefault(v.file, {"total": 0, "verified": 0, "unverified": 0, "expired": 0})
        f["total"] += 1
        f["verified" if v.verified else "unverified"] += 1
        f["expired"] += int(v.is_expired(as_of))
    ends = [v.valid_to for v in values if v.valid_to is not None]
    return {
        "as_of": as_of.isoformat(),
        "total": len(values),
        "verified": sum(v.verified for v in values),
        "unverified": sum(not v.verified for v in values),
        "expired": sum(v.is_expired(as_of) for v in values),
        "missing_source": sum(not v.has_provenance for v in values),
        # Earliest valid_to: the whole config is valid at most through this day.
        "valid_through": min(ends).isoformat() if ends else None,
        "by_file": by_file,
    }


def spot_data_status() -> dict:
    """Years and row counts actually present in the spot reference Parquets."""
    out: dict[str, dict] = {}
    for area in PRICE_AREAS:
        try:
            s = load_spot(area)
        except Exception as exc:  # noqa: BLE001 - report, don't fail the status endpoint
            out[area] = {"available": False, "error": str(exc)}
            continue
        out[area] = {
            "available": True,
            "years": sorted({int(y) for y in s.index.year}),
            "rows": int(len(s)),
            "first": s.index[0].isoformat(),
            "last": s.index[-1].isoformat(),
        }
    return out


def data_status() -> dict:
    """Full provenance report for /api/v1/data-status."""
    meta = load_reference_meta()
    spot = spot_data_status()
    years = sorted({y for a in spot.values() for y in a.get("years", [])})
    return {
        "synthetic": bool(meta.get("synthetic", True)) if meta else True,
        "reference_year": meta.get("reference_year"),
        "spot_data_years": years,
        "spot": spot,
        "reference_meta": meta,
        "config": config_status(),
    }
