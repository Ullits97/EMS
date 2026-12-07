"""Shared tenant-config validation for the onboarding tools.

Validates a parsed tenant YAML (dict) in two layers:

1. **Schema** — the exact pydantic models the API uses when serving
   `GET /api/v1/tenants/{id}/catalog` (`api.main.Branding`, `PVProduct`,
   `TenantCatalog` and `besscalc.models.BatterySpec`), plus the API's full
   `api.tenant_config.TenantConfig` (extra keys forbidden). If this layer
   fails, the API would refuse to start / answer 500 for this tenant.
2. **Sanity** — things the models accept but that are almost certainly
   mistakes: malformed colours, poor contrast of white text on the primary
   colour, implausible battery figures, typo'd keys (pydantic silently
   ignores unknown keys), duplicate product names, placeholder lead keys.

Each finding is an `Issue` with severity "error" (file must not ship) or
"warning" (review, but the API will serve it). Nothing here touches the
network or the real tenants directory unless asked to.
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

BESS_CALC_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_TENANTS_DIR = BESS_CALC_ROOT / "api" / "tenants"

# Make `api` and `besscalc` importable when run as a plain script from a
# checkout (no `pip install -e` required).
for _p in (BESS_CALC_ROOT, BESS_CALC_ROOT / "engine" / "src"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import yaml  # noqa: E402
from pydantic import ValidationError  # noqa: E402

from api.main import Branding, PVProduct, TenantCatalog  # noqa: E402
from api.tenant_config import TenantConfig  # noqa: E402
from besscalc.models import BatterySpec  # noqa: E402

# Lower-case slug: what we *allow for new tenants*. The API itself accepts
# [A-Za-z0-9_-]; we are stricter so ids are safe in URLs, filenames on
# case-insensitive filesystems, and HTML data-attributes.
TENANT_ID_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?$")
HEX_COLOR_RE = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
RESERVED_IDS = {"api", "admin", "health", "demo-template", "default", "null", "none"}

WCAG_AA_NORMAL = 4.5
WCAG_AA_LARGE = 3.0

# Battery defaults written into new tenant files when a CSV omits them
# (same values as the demo tenant / BatterySpec defaults).
BATTERY_DEFAULTS: dict[str, float | int] = {
    "roundtrip_efficiency": 0.92,
    "depth_of_discharge": 0.90,
    "calendar_degradation_pct_yr": 1.5,
    "cycle_life": 6000,
    "lifetime_years": 15,
}

# (hard_min, hard_max, soft_min, soft_max). Outside hard -> error (almost
# certainly a unit/typo mistake, e.g. Wh instead of kWh, or price ex. a zero);
# outside soft -> warning (possible, but unusual for a Danish home battery).
BATTERY_RANGES: dict[str, tuple[float, float, float, float]] = {
    "capacity_kwh": (1.0, 100.0, 2.5, 30.0),
    "power_kw": (0.5, 50.0, 1.5, 15.0),
    "roundtrip_efficiency": (0.70, 1.0, 0.85, 0.97),
    "depth_of_discharge": (0.50, 1.0, 0.80, 1.0),
    "calendar_degradation_pct_yr": (0.0, 10.0, 0.5, 3.0),
    "cycle_life": (500, 20000, 3000, 12000),
    "lifetime_years": (5, 30, 10, 20),
    "price_dkk_installed": (5_000, 1_000_000, 15_000, 200_000),
}
PRICE_PER_KWH_SOFT = (1_500.0, 15_000.0)  # DKK per kWh installed
C_RATE_SOFT = (0.2, 1.5)  # power_kw / capacity_kwh

PV_RANGES: dict[str, tuple[float, float, float, float]] = {
    "kwp": (0.5, 50.0, 2.0, 20.0),
    "price_dkk_installed": (5_000, 1_000_000, 20_000, 250_000),
}

KNOWN_TOP_KEYS = {
    "branding",
    "products",
    "pv_products",
    "leads",
    "allowed_origins",
    "default_language",
    "languages",
    "embed",  # embed-options: frame-ancestors allowlist (api/embed.py)
    "analytics",  # observability: anonymous funnel counts
    "gdpr",  # GDPR: require_consent / retention_days (api/gdpr.py)
    "privacy_policy_url",  # GDPR: linked from the consent checkbox
    "financing",  # financing: loan example defaults (api/financing_config.py)
    "grid_services_offered",  # grid services: aggregator scenario opt-in
    "size_comparison",  # size comparison: neighbour battery sizes in the widget
    "capacity_tariff_scenarios",  # capacity tariff: hypothetical effektbetaling opt-in
    "capacity_tariff_design",  # capacity tariff: design id (config/capacity_tariffs.yaml)
    "meter_data_upload",  # meter data: own Eloverblik consumption upload in the widget
    "day_view",  # day view: quarter-hour sample days in the widget
    "flex_alternatives",  # flex alternatives: battery vs price-smart EV/heat pump
    "advanced_mode",  # installer "Avanceret" tab (key_env / key_sha256), internal
    "optimal_dispatch",  # strategy C: DP-optimised dispatch (opt-in per request)
}
# api_key (plain text) is still accepted by the API for backwards
# compatibility but flagged: committed config should hold api_key_sha256
# (digest) or api_key_env (name of an env var holding the key).
KNOWN_LEADS_KEYS = {"notify_email", "api_key_env", "api_key_sha256", "api_key"}
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
ENV_NAME_RE = re.compile(r"^[A-Z][A-Z0-9_]{0,127}$")


@dataclass(frozen=True)
class Issue:
    severity: str  # "error" | "warning"
    where: str
    message: str

    def __str__(self) -> str:
        return f"{self.severity.upper():7} {self.where}: {self.message}"


# --- colour helpers ----------------------------------------------------------


def normalize_hex(color: str) -> str:
    """'#abc' -> '#aabbcc', lower-case. Assumes HEX_COLOR_RE matched."""
    h = color.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return "#" + h.lower()


def relative_luminance(color: str) -> float:
    """WCAG 2.x relative luminance of an sRGB hex colour."""
    h = normalize_hex(color).lstrip("#")
    channels = [int(h[i : i + 2], 16) / 255 for i in (0, 2, 4)]
    lin = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def contrast_ratio(a: str, b: str) -> float:
    la, lb = relative_luminance(a), relative_luminance(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


# --- individual checks -------------------------------------------------------


def check_tenant_id(tenant_id: str, *, new: bool = True) -> list[Issue]:
    """`new=True` enforces the strict slug for new tenants; existing files
    only need to satisfy what the API itself accepts."""
    where = "tenant_id"
    if not tenant_id:
        return [Issue("error", where, "must not be empty")]
    if new:
        if not TENANT_ID_RE.fullmatch(tenant_id):
            return [
                Issue(
                    "error",
                    where,
                    f"'{tenant_id}' is not a safe slug: use 1-64 lower-case letters a-z, "
                    "digits and '-', not starting/ending with '-' (no æ/ø/å, spaces or '_')",
                )
            ]
        if tenant_id in RESERVED_IDS:
            return [Issue("error", where, f"'{tenant_id}' is reserved")]
        return []
    safe = "".join(c for c in tenant_id if c.isalnum() or c in "-_")
    if safe != tenant_id or len(tenant_id) > 64 or not tenant_id.isascii():
        return [Issue("error", where, f"'{tenant_id}' would be rejected by the API (404)")]
    if not TENANT_ID_RE.fullmatch(tenant_id):
        return [Issue("warning", where, f"'{tenant_id}' is not a lower-case slug")]
    return []


def _check_color(value: Any, where: str, *, contrast_with_white: bool) -> list[Issue]:
    if not isinstance(value, str) or not HEX_COLOR_RE.fullmatch(value):
        return [Issue("error", where, f"{value!r} is not a hex colour like '#1d7a5f'")]
    issues: list[Issue] = []
    if contrast_with_white:
        ratio = contrast_ratio(value, "#ffffff")
        if ratio < WCAG_AA_NORMAL:
            hint = (
                "below even the large-text minimum 3:1"
                if ratio < WCAG_AA_LARGE
                else "only passes for large/bold text (3:1)"
            )
            issues.append(
                Issue(
                    "warning",
                    where,
                    f"white text on {value} has contrast {ratio:.2f}:1, below WCAG AA 4.5:1 "
                    f"({hint}); buttons and badges may be hard to read — pick a darker shade",
                )
            )
    return issues


def _check_url(value: Any, where: str, *, schemes: tuple[str, ...], https_only: bool) -> list[Issue]:
    if value in (None, ""):
        return []
    if not isinstance(value, str) or not value.startswith(schemes) or any(c.isspace() for c in value):
        return [Issue("error", where, f"{value!r} must start with one of {', '.join(schemes)}")]
    if https_only and value.startswith("http://"):
        return [
            Issue(
                "warning",
                where,
                "http:// URL will be blocked as mixed content on https sites; use https://",
            )
        ]
    return []


def _check_range(
    value: Any, where: str, ranges: tuple[float, float, float, float], unit: str
) -> list[Issue]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return []  # type errors are reported by the pydantic layer
    hard_lo, hard_hi, soft_lo, soft_hi = ranges
    if not hard_lo <= value <= hard_hi:
        return [
            Issue(
                "error",
                where,
                f"{value} {unit} is outside the plausible range {hard_lo:g}-{hard_hi:g} "
                "(unit mistake?)",
            )
        ]
    if not soft_lo <= value <= soft_hi:
        return [
            Issue(
                "warning",
                where,
                f"{value} {unit} is unusual for a home system (typical {soft_lo:g}-{soft_hi:g})",
            )
        ]
    return []


_UNITS = {
    "capacity_kwh": "kWh",
    "power_kw": "kW",
    "roundtrip_efficiency": "",
    "depth_of_discharge": "",
    "calendar_degradation_pct_yr": "%/yr",
    "cycle_life": "cycles",
    "lifetime_years": "years",
    "price_dkk_installed": "DKK",
    "kwp": "kWp",
}


def check_battery(product: dict, where: str) -> list[Issue]:
    issues: list[Issue] = []
    unknown = set(product) - set(BatterySpec.model_fields)
    for key in sorted(unknown):
        issues.append(Issue("warning", f"{where}.{key}", "unknown key, ignored by the API (typo?)"))
    for field, rng in BATTERY_RANGES.items():
        if field in product:
            issues += _check_range(product[field], f"{where}.{field}", rng, _UNITS[field])
    cap, power, price = (product.get(k) for k in ("capacity_kwh", "power_kw", "price_dkk_installed"))
    nums = all(isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0 for v in (cap, power, price))
    if nums:
        per_kwh = price / cap
        if not PRICE_PER_KWH_SOFT[0] <= per_kwh <= PRICE_PER_KWH_SOFT[1]:
            issues.append(
                Issue(
                    "warning",
                    f"{where}.price_dkk_installed",
                    f"{per_kwh:,.0f} DKK per kWh is unusual (typical "
                    f"{PRICE_PER_KWH_SOFT[0]:,.0f}-{PRICE_PER_KWH_SOFT[1]:,.0f}); "
                    "price must be installed, incl. VAT",
                )
            )
        c_rate = power / cap
        if not C_RATE_SOFT[0] <= c_rate <= C_RATE_SOFT[1]:
            issues.append(
                Issue(
                    "warning",
                    f"{where}.power_kw",
                    f"power/capacity ratio {c_rate:.2f} is unusual (typical "
                    f"{C_RATE_SOFT[0]}-{C_RATE_SOFT[1]}); kW and kWh swapped?",
                )
            )
    return issues


def check_pv(product: dict, where: str) -> list[Issue]:
    issues: list[Issue] = []
    for key in sorted(set(product) - set(PVProduct.model_fields)):
        issues.append(Issue("warning", f"{where}.{key}", "unknown key, ignored by the API (typo?)"))
    for field, rng in PV_RANGES.items():
        if field in product:
            issues += _check_range(product[field], f"{where}.{field}", rng, _UNITS[field])
    return issues


def _pydantic_issues(exc: ValidationError, where: str) -> list[Issue]:
    out = []
    for err in exc.errors():
        loc = ".".join(str(p) for p in err["loc"])
        out.append(Issue("error", f"{where}.{loc}" if loc else where, err["msg"]))
    return out


def validate_tenant_data(tenant_id: str, raw: Any, *, new: bool = False) -> list[Issue]:
    """Validate one parsed tenant config. Never raises on bad input."""
    issues = check_tenant_id(tenant_id, new=new)
    if not isinstance(raw, dict):
        return issues + [Issue("error", "file", "top level must be a mapping (branding/products/...)")]

    for key in sorted(set(raw) - KNOWN_TOP_KEYS):
        issues.append(Issue("error", key, "unknown top-level key, rejected by the API (typo?)"))

    # --- layer 1: the API's own models (mirrors api.main.load_tenant) -------
    branding_raw = raw.get("branding")
    products_raw = raw.get("products")
    pv_raw = raw.get("pv_products", []) or []
    if not isinstance(branding_raw, dict):
        issues.append(Issue("error", "branding", "missing or not a mapping"))
        branding_raw = None
    if not isinstance(products_raw, list):
        issues.append(Issue("error", "products", "missing or not a list"))
        products_raw = None
    elif not products_raw:
        issues.append(Issue("error", "products", "at least one battery product is required"))
    if not isinstance(pv_raw, list):
        issues.append(Issue("error", "pv_products", "must be a list"))
        pv_raw = []

    branding = None
    if branding_raw is not None:
        try:
            branding = Branding(**branding_raw)
        except ValidationError as exc:
            issues += _pydantic_issues(exc, "branding")
    batteries = []
    for i, p in enumerate(products_raw or []):
        if not isinstance(p, dict):
            issues.append(Issue("error", f"products[{i}]", "must be a mapping"))
            continue
        try:
            batteries.append(BatterySpec(**p))
        except ValidationError as exc:
            issues += _pydantic_issues(exc, f"products[{i}]")
    pvs = []
    for i, p in enumerate(pv_raw):
        if not isinstance(p, dict):
            issues.append(Issue("error", f"pv_products[{i}]", "must be a mapping"))
            continue
        try:
            pvs.append(PVProduct(**p))
        except ValidationError as exc:
            issues += _pydantic_issues(exc, f"pv_products[{i}]")
    if branding is not None and not any(i.severity == "error" for i in issues):
        try:
            TenantCatalog(tenant_id=tenant_id, branding=branding, products=batteries, pv_products=pvs)
        except ValidationError as exc:  # pragma: no cover - defensive
            issues += _pydantic_issues(exc, "catalog")

    # --- layer 2: sanity checks ---------------------------------------------
    if branding_raw is not None:
        for key in sorted(set(branding_raw) - set(Branding.model_fields)):
            issues.append(
                Issue("warning", f"branding.{key}", "unknown key, ignored by the API (typo?)")
            )
        name = branding_raw.get("name")
        if isinstance(name, str) and not name.strip():
            issues.append(Issue("error", "branding.name", "must not be blank"))
        if "primary_color" not in branding_raw:
            issues.append(
                Issue("warning", "branding.primary_color", "not set; widget falls back to demo green")
            )
        else:
            issues += _check_color(
                branding_raw["primary_color"], "branding.primary_color", contrast_with_white=True
            )
        if "secondary_color" in branding_raw:
            issues += _check_color(
                branding_raw["secondary_color"], "branding.secondary_color", contrast_with_white=False
            )
        logo = branding_raw.get("logo_url")
        if not logo:
            issues.append(Issue("warning", "branding.logo_url", "no logo set; widget shows none"))
        else:
            issues += _check_url(
                logo, "branding.logo_url", schemes=("https://", "http://"), https_only=True
            )
            if isinstance(logo, str) and "placehold" in logo:
                issues.append(Issue("warning", "branding.logo_url", "looks like a placeholder logo"))
        issues += _check_url(
            branding_raw.get("cta_url"),
            "branding.cta_url",
            schemes=("https://", "http://", "mailto:", "tel:"),
            https_only=True,
        )
        if bool(branding_raw.get("cta_text")) != bool(branding_raw.get("cta_url")):
            issues.append(
                Issue("warning", "branding.cta_text", "cta_text and cta_url must both be set to show a button")
            )
        email = branding_raw.get("contact_email")
        if email and (not isinstance(email, str) or not EMAIL_RE.fullmatch(email)):
            issues.append(Issue("error", "branding.contact_email", f"{email!r} is not an email address"))

    seen: dict[str, int] = {}
    for i, p in enumerate(products_raw or []):
        if isinstance(p, dict):
            issues += check_battery(p, f"products[{i}]")
            name = str(p.get("name", "")).strip().casefold()
            if name in seen:
                issues.append(
                    Issue("error", f"products[{i}].name", f"duplicate of products[{seen[name]}]")
                )
            seen.setdefault(name, i)
    seen = {}
    for i, p in enumerate(pv_raw):
        if isinstance(p, dict):
            issues += check_pv(p, f"pv_products[{i}]")
            name = str(p.get("name", "")).strip().casefold()
            if name in seen:
                issues.append(
                    Issue("error", f"pv_products[{i}].name", f"duplicate of pv_products[{seen[name]}]")
                )
            seen.setdefault(name, i)

    leads = raw.get("leads")
    if leads is not None:
        if not isinstance(leads, dict):
            issues.append(Issue("error", "leads", "must be a mapping"))
        else:
            for key in sorted(set(leads) - KNOWN_LEADS_KEYS):
                issues.append(Issue("error", f"leads.{key}", "unknown key, rejected by the API (typo?)"))
            ne = leads.get("notify_email")
            if ne and (not isinstance(ne, str) or not EMAIL_RE.fullmatch(ne)):
                issues.append(Issue("error", "leads.notify_email", f"{ne!r} is not an email address"))
            key = leads.get("api_key")
            if key is not None:
                if not isinstance(key, str):
                    issues.append(Issue("error", "leads.api_key", "must be a string"))
                elif len(key) < 16:
                    issues.append(Issue("error", "leads.api_key", "rejected by the API: min. 16 characters"))
                else:
                    issues.append(
                        Issue(
                            "warning",
                            "leads.api_key",
                            "plain-text key in config; store api_key_sha256 or api_key_env instead",
                        )
                    )
                    if "change-me" in key or len(key) < 20:
                        issues.append(
                            Issue(
                                "warning",
                                "leads.api_key",
                                "weak or placeholder key; use a random key of 20+ characters",
                            )
                        )
            digest = leads.get("api_key_sha256")
            if digest is not None and not (isinstance(digest, str) and SHA256_RE.fullmatch(digest)):
                issues.append(
                    Issue("error", "leads.api_key_sha256", "must be a 64-char lower-case hex SHA-256 digest")
                )
            env = leads.get("api_key_env")
            if env is not None and not (isinstance(env, str) and ENV_NAME_RE.fullmatch(env)):
                issues.append(
                    Issue("error", "leads.api_key_env", "must be an UPPER_SNAKE_CASE environment variable name")
                )
            if not ne:
                issues.append(
                    Issue("warning", "leads.notify_email", "not set; leads are stored but nobody is emailed")
                )

    # --- layer 1b: the API's full tenant model (only if nothing above failed,
    # to avoid reporting the same problem twice) ------------------------------
    if not any(i.severity == "error" for i in issues):
        try:
            TenantConfig.model_validate(raw)
        except ValidationError as exc:
            issues += _pydantic_issues(exc, "tenant")
    return issues


def load_tenant_file(path: Path) -> tuple[Any, list[Issue]]:
    try:
        with open(path, encoding="utf-8") as fh:
            return yaml.safe_load(fh), []
    except yaml.YAMLError as exc:
        return None, [Issue("error", "file", f"invalid YAML: {exc}")]
    except (OSError, UnicodeDecodeError) as exc:
        return None, [Issue("error", "file", f"cannot read: {exc}")]


def validate_tenant_file(path: Path) -> list[Issue]:
    raw, issues = load_tenant_file(path)
    if issues:
        return check_tenant_id(path.stem, new=False) + issues
    return validate_tenant_data(path.stem, raw, new=False)


def has_errors(issues: list[Issue]) -> bool:
    return any(i.severity == "error" for i in issues)
