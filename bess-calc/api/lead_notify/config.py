"""Per-tenant lead-notification config.

Lives in its own directory (`api/notify_config/<tenant_id>.yaml`, overridable
via BESSCALC_LEAD_NOTIFY_DIR) rather than inside the tenant YAML, so the
tenant schema is untouched and the feature is off unless such a file exists.

No secrets in config: the webhook signing secret is named by an environment
variable (`secret_env`) and SMTP credentials come from SMTP_* env vars.
"""

from __future__ import annotations

import os
import re
from ipaddress import ip_address
from pathlib import Path
from urllib.parse import urlsplit

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

DEFAULT_CONFIG_DIR = Path(__file__).resolve().parent.parent / "notify_config"
DEFAULT_TENANTS_DIR = Path(__file__).resolve().parent.parent / "tenants"

_TENANT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
_ENV_NAME_RE = re.compile(r"^[A-Z][A-Z0-9_]{1,127}$")
_ADDRESS_RE = re.compile(r"^[A-Za-z0-9._%+'-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")


class NotifyConfigError(ValueError):
    """The tenant's notification file exists but is invalid."""


def config_dir() -> Path:
    override = os.environ.get("BESSCALC_LEAD_NOTIFY_DIR")
    return Path(override) if override else DEFAULT_CONFIG_DIR


def tenants_dir() -> Path:
    # Same env var name the hardened tenant loader uses on other branches.
    override = os.environ.get("BESSCALC_TENANTS_DIR")
    return Path(override) if override else DEFAULT_TENANTS_DIR


def _is_local_host(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ip_address(host).is_loopback
    except ValueError:
        return False


class WebhookConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str
    # Name of the env var holding the HMAC-SHA256 signing secret.
    secret_env: str
    timeout_s: float = Field(default=5.0, gt=0, le=30)
    max_attempts: int = Field(default=4, ge=1, le=10)
    backoff_s: float = Field(default=1.0, ge=0, le=60)

    @field_validator("url")
    @classmethod
    def _valid_url(cls, value: str) -> str:
        parts = urlsplit(value)
        if not parts.hostname:
            raise ValueError("url must be absolute (https://...)")
        if parts.scheme == "https":
            return value
        if parts.scheme == "http" and _is_local_host(parts.hostname):
            return value  # local testing only
        raise ValueError("url must use https (plain http is allowed only for localhost)")

    @field_validator("secret_env")
    @classmethod
    def _valid_env_name(cls, value: str) -> str:
        if not _ENV_NAME_RE.match(value):
            raise ValueError("secret_env must be an UPPER_SNAKE_CASE environment variable name")
        return value

    def secret(self) -> str | None:
        return os.environ.get(self.secret_env) or None


class EmailConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Recipients. Empty = fall back to the tenant's `leads.notify_email`.
    to: list[str] = []
    max_attempts: int = Field(default=3, ge=1, le=10)
    backoff_s: float = Field(default=2.0, ge=0, le=60)

    @field_validator("to", mode="before")
    @classmethod
    def _coerce_list(cls, value):
        if isinstance(value, str):
            return [value]
        return value or []

    @field_validator("to")
    @classmethod
    def _valid_addresses(cls, value: list[str]) -> list[str]:
        for addr in value:
            if any(ch in addr for ch in "\r\n\0") or not _ADDRESS_RE.match(addr):
                raise ValueError(f"invalid email address {addr!r}")
        return value


class NotifyConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool = True
    webhook: WebhookConfig | None = None
    email: EmailConfig | None = None
    # Include name/phone/email in the webhook payload (email always has them).
    include_contact: bool = True

    @model_validator(mode="after")
    def _at_least_one_channel(self) -> "NotifyConfig":
        if self.webhook is None and self.email is None:
            raise ValueError("configure at least one of `webhook` or `email`")
        return self


def config_path(tenant_id: str) -> Path | None:
    if not _TENANT_ID_RE.match(tenant_id):
        return None
    base = config_dir().resolve()
    path = (base / f"{tenant_id}.yaml").resolve()
    if path.parent != base:
        return None
    return path


def load_notify_config(tenant_id: str) -> NotifyConfig | None:
    """The tenant's config, or None when the feature is off for it.

    Raises NotifyConfigError if a file exists but is invalid."""
    path = config_path(tenant_id)
    if path is None or not path.is_file():
        return None
    try:
        with open(path, encoding="utf-8") as fh:
            raw = yaml.safe_load(fh)
    except yaml.YAMLError as exc:
        raise NotifyConfigError(f"{path.name}: invalid YAML: {exc}") from exc
    if not isinstance(raw, dict):
        raise NotifyConfigError(f"{path.name}: top level must be a mapping")
    try:
        cfg = NotifyConfig.model_validate(raw)
    except ValidationError as exc:
        raise NotifyConfigError(f"{path.name}: {exc}") from None
    return cfg if cfg.enabled else None


def fallback_notify_email(tenant_id: str) -> str | None:
    """`leads.notify_email` from the tenant YAML, if any."""
    if not _TENANT_ID_RE.match(tenant_id):
        return None
    path = tenants_dir() / f"{tenant_id}.yaml"
    if not path.is_file():
        return None
    try:
        with open(path, encoding="utf-8") as fh:
            raw = yaml.safe_load(fh) or {}
    except (OSError, yaml.YAMLError):
        return None
    leads = raw.get("leads") if isinstance(raw, dict) else None
    addr = leads.get("notify_email") if isinstance(leads, dict) else None
    if isinstance(addr, str) and _ADDRESS_RE.match(addr):
        return addr
    return None


def email_recipients(tenant_id: str, cfg: NotifyConfig) -> list[str]:
    if cfg.email is None:
        return []
    if cfg.email.to:
        return list(cfg.email.to)
    fallback = fallback_notify_email(tenant_id)
    return [fallback] if fallback else []
