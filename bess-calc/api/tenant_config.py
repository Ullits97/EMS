"""Tenant configuration: loading, schema validation and secret resolution.

One YAML file per tenant in TENANTS_DIR (overridable via
BESSCALC_TENANTS_DIR). Tenant ids are restricted to a strict slug pattern
and the resolved file path must stay inside TENANTS_DIR, so a tenant id can
never address a file elsewhere on disk.

Leads API keys are never stored in plain text in committed config: a tenant
names an environment variable (`api_key_env`) or stores a SHA-256 digest
(`api_key_sha256`). A plain `api_key` is still accepted for backwards
compatibility but logged as a startup warning (the value itself is never
logged).
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import os
import re
from functools import lru_cache
from pathlib import Path

import yaml
from besscalc.models import BatterySpec
from besscalc.texts import DEFAULT_LANGUAGE, Language
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from .financing_config import FinancingOffer  # financing hook
from .installer import AdvancedModeConfig  # advanced-mode hook

logger = logging.getLogger("bess-calc.tenants")

TENANTS_DIR = Path(__file__).parent / "tenants"

TENANT_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+'-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
_ORIGIN_RE = re.compile(r"^https?://[A-Za-z0-9.-]+(:[0-9]{1,5})?$")
_ENV_NAME_RE = re.compile(r"^[A-Z][A-Z0-9_]{0,127}$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_COLOR_RE = r"^#[0-9a-fA-F]{6}$"


class TenantNotFound(LookupError):
    pass


class TenantConfigError(ValueError):
    pass


def tenants_dir() -> Path:
    override = os.environ.get("BESSCALC_TENANTS_DIR")
    return Path(override) if override else TENANTS_DIR


class Branding(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    logo_url: str = Field(default="", max_length=2048)
    primary_color: str = Field(default="#1d7a5f", pattern=_COLOR_RE)
    secondary_color: str = Field(default="#123f31", pattern=_COLOR_RE)
    contact_phone: str | None = Field(default=None, max_length=40)
    contact_email: str | None = Field(default=None, max_length=254)
    cta_text: str | None = Field(default=None, max_length=120)
    cta_url: str | None = Field(default=None, max_length=2048)

    @field_validator("logo_url", "cta_url")
    @classmethod
    def _safe_url(cls, value: str | None) -> str | None:
        if value and not value.lower().startswith(("https://", "http://", "mailto:", "tel:")):
            raise ValueError("must be an http(s)://, mailto: or tel: URL")
        return value


class PVProduct(BaseModel):
    name: str
    kwp: float = Field(gt=0)
    price_dkk_installed: float = Field(gt=0)


class LeadsConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    notify_email: str | None = None
    api_key_env: str | None = None
    api_key_sha256: str | None = None
    api_key: str | None = Field(default=None, repr=False)

    @field_validator("notify_email")
    @classmethod
    def _valid_email(cls, value: str | None) -> str | None:
        if value is not None and (len(value) > 254 or not _EMAIL_RE.match(value)):
            raise ValueError("notify_email must be a single plain email address")
        return value

    @field_validator("api_key_env")
    @classmethod
    def _valid_env_name(cls, value: str | None) -> str | None:
        if value is not None and not _ENV_NAME_RE.match(value):
            raise ValueError("api_key_env must be an UPPER_SNAKE_CASE environment variable name")
        return value

    @field_validator("api_key_sha256")
    @classmethod
    def _valid_digest(cls, value: str | None) -> str | None:
        if value is not None and not _SHA256_RE.match(value.lower()):
            raise ValueError("api_key_sha256 must be a 64-char hex SHA-256 digest")
        return value.lower() if value else value

    @field_validator("api_key")
    @classmethod
    def _min_key_length(cls, value: str | None) -> str | None:
        if value is not None and len(value) < 16:
            raise ValueError("api_key must be at least 16 characters")
        return value

    @property
    def access_configured(self) -> bool:
        return bool(self.api_key_env or self.api_key_sha256 or self.api_key)

    def expected_key_digest(self) -> bytes | None:
        """SHA-256 of the configured key, or None if lead access is disabled."""
        if self.api_key_sha256:
            return bytes.fromhex(self.api_key_sha256)
        if self.api_key_env:
            secret = os.environ.get(self.api_key_env, "")
            if len(secret) < 16:
                return None
            return hashlib.sha256(secret.encode("utf-8")).digest()
        if self.api_key:
            return hashlib.sha256(self.api_key.encode("utf-8")).digest()
        return None

    def check_key(self, presented: str | None) -> bool:
        expected = self.expected_key_digest()
        if expected is None or not presented:
            return False
        presented_digest = hashlib.sha256(presented.encode("utf-8")).digest()
        return hmac.compare_digest(presented_digest, expected)


class EmbedConfig(BaseModel):
    """embed-options: origins allowed to frame /embed/{tenant} (read by api/embed.py)."""

    model_config = ConfigDict(extra="forbid")

    allowed_origins: list[str] = []


class GdprConfig(BaseModel):
    """GDPR hook: internal per-tenant settings (`gdpr:` block, see api/gdpr.py)."""

    model_config = ConfigDict(extra="forbid")

    require_consent: bool = False
    retention_days: int | None = Field(default=None, ge=1)


class TenantConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    branding: Branding
    products: list[BatterySpec] = Field(min_length=1)
    pv_products: list[PVProduct] = []
    leads: LeadsConfig | None = None
    allowed_origins: list[str] = []
    # End-user UI language: the widget uses `default_language` unless the embed
    # div sets data-lang, and offers a toggle when more than one is allowed.
    default_language: Language = DEFAULT_LANGUAGE
    languages: list[Language] = []
    # embed-options hook: optional frame-ancestors allowlist for /embed/{tenant}
    embed: EmbedConfig | None = None
    # observability hook: anonymous widget funnel counts (api/observability.py)
    analytics: bool = False
    # GDPR hook: consent checkbox / retention (api/gdpr.py) + policy link
    gdpr: GdprConfig | None = None
    privacy_policy_url: str | None = Field(default=None, max_length=2048)
    # financing hook: public loan-example defaults (api/financing_config.py)
    financing: FinancingOffer | None = None
    # grid-services hook: offer the aggregator scenario opt-in in the widget
    grid_services_offered: bool = False
    # size-comparison hook: neighbour battery sizes side by side in the widget
    size_comparison: bool = False
    # capacity-tariff hook: offer the hypothetical effektbetaling scenario
    capacity_tariff_scenarios: bool = False
    capacity_tariff_design: str | None = None  # default: config meta.default_design
    # meter-data hook: let homeowners upload their own Eloverblik meter data
    meter_data_upload: bool = False
    # day-view hook: "Se et døgn med batteriet" sample days in the widget
    day_view: bool = False
    # flex-alternatives hook: "Billigere alternativer" (price-smart EV/heat pump)
    flex_alternatives: bool = False
    # advanced-mode hook: installer key for the "Avanceret" tab (api/installer.py);
    # internal only, never part of GET /catalog
    advanced_mode: AdvancedModeConfig | None = None
    # optimal-dispatch hook: offer strategy C ("Optimeret styring (avanceret)")
    optimal_dispatch: bool = False
    # quotes hook: "Send tilbud" customer links from the advanced tab (api/quotes.py)
    quotes: bool = False
    quote_terms: list[str] = Field(default=[], max_length=12)  # extra Danish conditions

    @field_validator("allowed_origins")
    @classmethod
    def _valid_origins(cls, value: list[str]) -> list[str]:
        cleaned = []
        for origin in value:
            origin = origin.rstrip("/")
            if not _ORIGIN_RE.match(origin):
                raise ValueError(f"invalid origin {origin!r} (expected scheme://host[:port])")
            cleaned.append(origin)
        return cleaned

    @field_validator("capacity_tariff_design")
    @classmethod
    def _known_capacity_design(cls, value: str | None) -> str | None:
        from .capacity_tariff import check_design  # capacity-tariff hook

        return check_design(value)

    @field_validator("privacy_policy_url")
    @classmethod
    def _safe_policy_url(cls, value: str | None) -> str | None:
        if value and not value.lower().startswith(("https://", "http://")):
            raise ValueError("privacy_policy_url must be an http(s):// URL")
        return value or None

    @property
    def ui_languages(self) -> list[Language]:
        """Allowed languages, default first and always included."""
        langs = [lang for lang in self.languages if lang != self.default_language]
        return [self.default_language, *dict.fromkeys(langs)]

    @property
    def leads_enabled(self) -> bool:
        return bool(self.leads and (self.leads.notify_email or self.leads.access_configured))


def is_valid_tenant_id(tenant_id: str) -> bool:
    return bool(TENANT_ID_RE.match(tenant_id))


def _tenant_path(tenant_id: str) -> Path:
    if not is_valid_tenant_id(tenant_id):
        raise TenantNotFound(tenant_id)
    base = tenants_dir().resolve()
    path = (base / f"{tenant_id}.yaml").resolve()
    if path.parent != base or not path.is_file():
        raise TenantNotFound(tenant_id)
    return path


def _format_validation_error(path: Path, exc: ValidationError) -> str:
    lines = [f"{path.name}: {exc.error_count()} validation error(s)"]
    for err in exc.errors():
        loc = ".".join(str(p) for p in err["loc"]) or "<root>"
        lines.append(f"  - {loc}: {err['msg']}")
    return "\n".join(lines)


def parse_tenant_file(path: Path) -> TenantConfig:
    try:
        with open(path, encoding="utf-8") as fh:
            raw = yaml.safe_load(fh)
    except yaml.YAMLError as exc:
        raise TenantConfigError(f"{path.name}: invalid YAML: {exc}") from exc
    if not isinstance(raw, dict):
        raise TenantConfigError(f"{path.name}: top level must be a mapping")
    try:
        return TenantConfig.model_validate(raw)
    except ValidationError as exc:
        raise TenantConfigError(_format_validation_error(path, exc)) from None


@lru_cache(maxsize=64)
def load_tenant_config(tenant_id: str) -> TenantConfig:
    """Validated tenant config. Raises TenantNotFound / TenantConfigError."""
    return parse_tenant_file(_tenant_path(tenant_id))


def validate_all_tenants(warn: bool = False) -> dict[str, TenantConfig]:
    """Parse every tenant file; raise one TenantConfigError listing all problems."""
    base = tenants_dir()
    configs: dict[str, TenantConfig] = {}
    problems: list[str] = []
    for path in sorted(base.glob("*.yaml")):
        tenant_id = path.stem
        if not is_valid_tenant_id(tenant_id):
            problems.append(f"{path.name}: tenant id must match {TENANT_ID_RE.pattern}")
            continue
        try:
            configs[tenant_id] = parse_tenant_file(path)
        except TenantConfigError as exc:
            problems.append(str(exc))
    if problems:
        raise TenantConfigError("Invalid tenant configuration:\n" + "\n".join(problems))
    if warn:
        _warn_insecure(configs)
    return configs


def _warn_insecure(configs: dict[str, TenantConfig]) -> None:
    for tenant_id, cfg in configs.items():
        if cfg.leads and cfg.leads.api_key:
            logger.warning(
                "Tenant %s stores a plain-text leads api_key; use api_key_env or api_key_sha256",
                tenant_id,
            )
        if cfg.leads and cfg.leads.api_key_env and cfg.leads.expected_key_digest() is None:
            logger.warning(
                "Tenant %s: env var %s is unset or shorter than 16 chars; lead listing disabled",
                tenant_id,
                cfg.leads.api_key_env,
            )


def all_allowed_origins() -> list[str]:
    origins: list[str] = []
    for path in sorted(tenants_dir().glob("*.yaml")):
        if not is_valid_tenant_id(path.stem):
            continue
        try:
            cfg = load_tenant_config(path.stem)
        except (TenantConfigError, TenantNotFound):
            continue
        origins.extend(o for o in cfg.allowed_origins if o not in origins)
    return origins
