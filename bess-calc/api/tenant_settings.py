"""Installer self-service tenant settings (opt-in feature "tenant-settings-ui").

Routes (mounted in main.create_app with one `include_router` hook line; the
leads-key guard is injected like the GDPR router to avoid a circular import):

    GET  /admin/settings                               static settings page
    GET  /api/v1/tenants/{tenant_id}/settings          (X-Leads-Key)
    PUT  /api/v1/tenants/{tenant_id}/settings          (X-Leads-Key)
         ?dry_run=true validates only (allowed in read-only mode too)

An installer can edit a small, safe subset of their own tenant YAML:
branding name / primary colour / logo URL, the battery product list, and the
top-level opt-in feature flags (plus `financing.offered` when a financing
block exists). Every other key (leads keys, GDPR, embed origins, ...) is
carried over untouched.

Writing is OFF unless BESSCALC_TENANT_EDIT=1: without it the page is
read-only and PUT (without dry_run) answers 403. A save:

1. merges the edit into the current raw YAML (optimistic concurrency: the
   client must send the `version` it loaded, else 409),
2. validates with the API's own `TenantConfig` (422 on failure) and, when
   the onboarding tools are present (repo checkout, not the Docker image),
   with `tools/tenant_schema.validate_tenant_data` (errors block, warnings
   are returned),
3. copies the previous file to `<tenants_dir>/.backups/<id>-<UTC>.yaml`
   (newest BACKUP_KEEP kept) and writes the new file atomically
   (temp file in the same directory + fsync + os.replace),
4. drops the in-process tenant caches so the next request sees the change.

Note: YAML comments in an edited tenant file are not preserved (the backup
keeps the original). Other worker processes keep their cached config until
restarted.
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import shutil
import sys
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated, Any, Callable

import yaml
from besscalc.models import BatterySpec
from fastapi import APIRouter, Header, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from . import tenant_config

logger = logging.getLogger("bess-calc.tenant-settings")

EDIT_ENV = "BESSCALC_TENANT_EDIT"
BACKUP_DIR_NAME = ".backups"
BACKUP_KEEP = 20
SETTINGS_HTML = Path(__file__).parent / "static" / "tenant-settings.html"
TOOLS_DIR = Path(__file__).resolve().parent.parent / "tools"

LeadsKeyGuard = Callable[[Request, str, "str | None"], Any]
KeyHeader = Annotated[str | None, Header(max_length=256)]

# (key, Danish label, Danish explanation). Order = order on the page.
FEATURES: list[tuple[str, str, str]] = [
    (
        "size_comparison",
        "Sammenlign batteristørrelser",
        "Viser det anbefalede batteri side om side med den nærmeste mindre og større model "
        "fra jeres produktliste, så kunden kan se, hvad en større eller mindre løsning giver.",
    ),
    (
        "day_view",
        "Et døgn med batteriet",
        "Viser 2–3 typiske døgn som graf: hvornår batteriet lader op, aflader, og hvad strømmen koster.",
    ),
    (
        "flex_alternatives",
        "Billigere alternativer",
        "Sammenligner batteriet med at flytte elbilopladning og varmepumpe til billige timer "
        "– en ærlig vurdering af, om batteriet stadig kan betale sig.",
    ),
    (
        "financing",
        "Finansiering",
        "Viser et låneeksempel med månedlig ydelse ud fra jeres finansieringsopsætning "
        "(rente, løbetider og partner).",
    ),
    (
        "meter_data_upload",
        "Eget forbrug fra Eloverblik",
        "Lader kunden uploade sit eget timeforbrug fra eloverblik.dk i stedet for en standardprofil, "
        "så beregningen bygger på det faktiske forbrug.",
    ),
    (
        "grid_services_offered",
        "Netydelser via aggregator (scenarie)",
        "Viser et ekstra scenarie, hvor en del af batteriet sælges som netydelser gennem en aggregator. "
        "Bygger på foreløbige, syntetiske priser.",
    ),
    (
        "capacity_tariff_scenarios",
        "Effektbetaling (scenarie)",
        "Viser et hypotetisk scenarie med en fremtidig effektbetaling, hvor batteriet sænker "
        "forbrugstoppe. Ingen sådan tarif gælder for husstande i dag.",
    ),
    (
        "optimal_dispatch",
        "Optimeret styring (avanceret)",
        "Tilføjer en tredje styringsstrategi, der planlægger batteriet dag for dag ud fra elpriserne. "
        "Gør hver beregning ca. 2 sekunder langsommere.",
    ),
    (
        "analytics",
        "Anonym statistik",
        "Tæller anonymt, hvor mange der åbner beregneren, får et resultat og sender en henvendelse. "
        "Ingen cookies og ingen personoplysninger.",
    ),
]
FEATURE_KEYS = {key for key, _, _ in FEATURES}
BRANDING_EDITABLE = ("name", "primary_color", "logo_url")
PRODUCT_FIELDS = set(BatterySpec.model_fields)

_write_lock = threading.Lock()


def edit_enabled() -> bool:
    raw = os.environ.get(EDIT_ENV, "")
    return raw.strip().lower() in {"1", "true", "yes", "on"}


# --- request models -----------------------------------------------------------


class BrandingEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    primary_color: str = Field(max_length=7)
    logo_url: str = Field(default="", max_length=2048)


class SettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: str = Field(min_length=64, max_length=64)
    branding: BrandingEdit
    products: list[dict[str, Any]] = Field(min_length=1, max_length=50)
    features: dict[str, bool] = {}


# --- helpers ------------------------------------------------------------------


def _path(tenant_id: str) -> Path:
    # Same slug + containment rules as the loader (raises TenantNotFound).
    return tenant_config._tenant_path(tenant_id)


def _version(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# Validator messages are English (shared with the CLI tools); the installer
# page is Danish. Known patterns are translated, anything else passes through.
_DANISH: list[tuple[re.Pattern[str], str]] = [
    (
        re.compile(r"contrast ([\d.]+):1"),
        "hvid tekst har for lav kontrast ({0}:1, anbefalet mindst 4,5:1) – vælg en mørkere farve",
    ),
    (re.compile(r"looks like a placeholder logo"), "ser ud som et pladsholder-logo"),
    (re.compile(r"no logo set"), "intet logo angivet – beregneren viser intet logo"),
    (re.compile(r"mixed content"), "http:// blokeres på https-sider – brug https://"),
    (
        re.compile(r"outside the plausible range ([\d.]+)-([\d.]+)"),
        "uden for det sandsynlige interval {0}–{1} – forkert enhed?",
    ),
    (
        re.compile(r"unusual for a home system \(typical ([\d.]+)-([\d.]+)\)"),
        "usædvanlig værdi for et hjemmebatteri (typisk {0}–{1})",
    ),
    (
        re.compile(r"DKK per kWh is unusual"),
        "usædvanlig pris pr. kWh – prisen skal være installeret pris inkl. moms",
    ),
    (
        re.compile(r"power/capacity ratio"),
        "usædvanligt forhold mellem effekt og kapacitet – er kW og kWh byttet om?",
    ),
    (re.compile(r"duplicate of"), "samme navn som et andet batteri"),
    (re.compile(r"should be greater than 0"), "skal være større end 0"),
    (re.compile(r"should be less than or equal to ([\d.]+)"), "må højst være {0}"),
    (re.compile(r"should match pattern"), "ugyldigt format"),
    (re.compile(r"must be an http\(s\)://"), "skal være en https://-adresse"),
    (re.compile(r"is not a hex colour"), "skal være en hex-farve som #1d7a5f"),
    (re.compile(r"at least 1 character"), "skal udfyldes"),
    (re.compile(r"must not be blank"), "skal udfyldes"),
    (re.compile(r"at least 1 item"), "mindst ét batteri er påkrævet"),
    (re.compile(r"should be a valid number"), "skal være et tal"),
]


def danish(message: str) -> str:
    for pattern, template in _DANISH:
        m = pattern.search(message)
        if m:
            return template.format(*m.groups())
    return message


def _issue(severity: str, where: str, message: str) -> dict[str, str]:
    return {"severity": severity, "where": where, "message": danish(message)}


def _feature_state(raw: dict) -> list[dict[str, Any]]:
    out = []
    for key, label, description in FEATURES:
        if key == "financing":
            block = raw.get("financing")
            available = isinstance(block, dict)
            enabled = bool(available and block.get("offered"))
        else:
            available = True
            enabled = bool(raw.get(key))
        out.append(
            {
                "key": key,
                "label": label,
                "description": description,
                "enabled": enabled,
                "available": available,
            }
        )
    return out


def settings_view(tenant_id: str) -> dict[str, Any]:
    path = _path(tenant_id)
    data = path.read_bytes()
    raw = yaml.safe_load(data) or {}
    branding = raw.get("branding") or {}
    return {
        "tenant_id": tenant_id,
        "editable": edit_enabled(),
        "version": _version(data),
        "branding": {k: branding.get(k) or "" for k in BRANDING_EDITABLE},
        "products": list(raw.get("products") or []),
        "features": _feature_state(raw),
        "preview_url": f"/embed/{tenant_id}",
    }


def merge_update(raw: dict, update: SettingsUpdate) -> tuple[dict, list[dict[str, str]]]:
    """New raw config = `raw` with only the editable parts replaced."""
    issues: list[dict[str, str]] = []
    new = dict(raw)
    branding = dict(raw.get("branding") or {})
    for key in BRANDING_EDITABLE:
        value = getattr(update.branding, key)
        value = value.strip() if isinstance(value, str) else value
        if key == "logo_url" and not value:
            branding.pop(key, None)
        else:
            branding[key] = value
    new["branding"] = branding

    products = []
    for i, product in enumerate(update.products):
        unknown = sorted(set(product) - PRODUCT_FIELDS)
        if unknown:
            issues.append(
                _issue("error", f"products[{i}]", f"ukendte felter: {', '.join(unknown)}")
            )
        products.append({k: v for k, v in product.items() if k in PRODUCT_FIELDS and v is not None})
    new["products"] = products

    for key, enabled in update.features.items():
        if key not in FEATURE_KEYS:
            issues.append(_issue("error", f"features.{key}", "ukendt funktion"))
            continue
        if key == "financing":
            block = raw.get("financing")
            if not isinstance(block, dict):
                if enabled:
                    issues.append(
                        _issue(
                            "error",
                            "features.financing",
                            "kræver en financing-blok i konfigurationen",
                        )
                    )
                continue
            new["financing"] = {**block, "offered": bool(enabled)}
        elif enabled:
            new[key] = True
        else:
            new.pop(key, None)  # absent == off; keeps unchanged tenants minimal
    return new, issues


def _schema_issues(tenant_id: str, data: dict) -> list[dict[str, str]]:
    """Sanity layer from tools/tenant_schema.py, when available (it is not
    shipped in the Docker image; TenantConfig alone is then authoritative)."""
    try:
        if str(TOOLS_DIR) not in sys.path:
            sys.path.insert(0, str(TOOLS_DIR))
        import tenant_schema  # type: ignore[import-not-found]
    except Exception:  # noqa: BLE001 - optional layer
        return []
    return [
        _issue(i.severity, i.where, i.message)
        for i in tenant_schema.validate_tenant_data(tenant_id, data, new=False)
    ]


def validate(tenant_id: str, data: dict) -> list[dict[str, str]]:
    issues: list[dict[str, str]] = []
    try:
        tenant_config.TenantConfig.model_validate(data)
    except ValidationError as exc:
        for err in exc.errors():
            loc = ".".join(str(p) for p in err["loc"]) or "<root>"
            issues.append(_issue("error", loc, err["msg"]))
    if not issues:
        issues += _schema_issues(tenant_id, data)
    return issues


def _dump(data: dict) -> str:
    header = (
        "# Edited via /admin/settings at "
        f"{datetime.now(timezone.utc):%Y-%m-%dT%H:%M:%SZ}. "
        f"Previous versions: {BACKUP_DIR_NAME}/\n"
    )
    return header + yaml.safe_dump(data, allow_unicode=True, sort_keys=False, width=100)


def _backup(path: Path) -> Path:
    backup_dir = path.parent / BACKUP_DIR_NAME
    backup_dir.mkdir(mode=0o750, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    target = backup_dir / f"{path.stem}-{stamp}.yaml"
    shutil.copy2(path, target)
    olds = sorted(backup_dir.glob(f"{path.stem}-*.yaml"))
    for old in olds[:-BACKUP_KEEP]:
        try:
            old.unlink()
        except OSError:  # pragma: no cover - best effort pruning
            pass
    return target


def atomic_write(path: Path, text: str) -> None:
    fd, tmp = tempfile.mkstemp(prefix=f".{path.stem}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        try:
            os.chmod(tmp, path.stat().st_mode & 0o777)
        except OSError:  # pragma: no cover
            pass
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _clear_caches() -> None:
    tenant_config.load_tenant_config.cache_clear()
    try:
        from . import embed

        embed._tenant_embed_info.cache_clear()
    except Exception:  # noqa: BLE001 - embed module optional
        pass


def _error(status: int, code: str, message: str, issues: list | None = None) -> JSONResponse:
    body: dict[str, Any] = {"error": {"code": code, "message": message}, "detail": message}
    if issues is not None:
        body["issues"] = issues
    return JSONResponse(body, status_code=status, headers={"Cache-Control": "no-store"})


def save_settings(tenant_id: str, update: SettingsUpdate, dry_run: bool) -> JSONResponse:
    if not dry_run and not edit_enabled():
        return _error(
            403,
            "tenant_edit_disabled",
            "Redigering er slået fra på denne server (skrivebeskyttet).",
        )
    with _write_lock:
        path = _path(tenant_id)
        current = path.read_bytes()
        if update.version != _version(current):
            return _error(
                409,
                "version_conflict",
                "Konfigurationen er ændret siden du hentede den. Genindlæs siden og prøv igen.",
            )
        raw = yaml.safe_load(current) or {}
        new, issues = merge_update(raw, update)
        if not any(i["severity"] == "error" for i in issues):
            issues += validate(tenant_id, new)
        if any(i["severity"] == "error" for i in issues):
            return _error(422, "tenant_invalid", "Indstillingerne er ikke gyldige.", issues)
        text = _dump(new)
        if yaml.safe_load(text) != new:  # pragma: no cover - defensive round-trip check
            return _error(500, "internal_error", "Kunne ikke gemme konfigurationen.")
        if dry_run:
            return JSONResponse(
                {"saved": False, "version": update.version, "issues": issues, "backup": None},
                headers={"Cache-Control": "no-store"},
            )
        backup = _backup(path)
        atomic_write(path, text)
        _clear_caches()
        logger.info("Tenant %s settings saved (backup %s)", tenant_id, backup.name)
        return JSONResponse(
            {
                "saved": True,
                "version": _version(text.encode("utf-8")),
                "issues": issues,
                "backup": backup.name,
            },
            headers={"Cache-Control": "no-store"},
        )


class TenantFileWatchMiddleware:
    """Only installed while editing is enabled: drops this process's tenant
    caches when any tenant file changed on disk (e.g. saved by another worker
    process), at the cost of one directory scan per HTTP request."""

    def __init__(self, app) -> None:
        self.app = app
        self._snapshot: tuple | None = None

    def _scan(self) -> tuple:
        try:
            return tuple(
                sorted(
                    (p.name, p.stat().st_mtime_ns)
                    for p in tenant_config.tenants_dir().glob("*.yaml")
                )
            )
        except OSError:
            return ()

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] == "http":
            snap = self._scan()
            if self._snapshot is not None and snap != self._snapshot:
                _clear_caches()
            self._snapshot = snap
        await self.app(scope, receive, send)


def install_tenant_settings(app, require_leads_key: LeadsKeyGuard) -> None:
    """Single hook called from main.create_app."""
    app.include_router(build_tenant_settings_router(require_leads_key))
    if edit_enabled():
        app.add_middleware(TenantFileWatchMiddleware)


# --- router -------------------------------------------------------------------


def build_tenant_settings_router(require_leads_key: LeadsKeyGuard) -> APIRouter:
    router = APIRouter(tags=["tenant-settings"])

    @router.get("/admin/settings", include_in_schema=False)
    def settings_page() -> FileResponse:
        return FileResponse(
            SETTINGS_HTML,
            media_type="text/html; charset=utf-8",
            headers={
                "Cache-Control": "no-store",
                "X-Frame-Options": "DENY",
                "Referrer-Policy": "no-referrer",
                "X-Content-Type-Options": "nosniff",
            },
        )

    @router.get("/api/v1/tenants/{tenant_id}/settings")
    def get_settings(
        tenant_id: str, request: Request, x_leads_key: KeyHeader = None
    ) -> JSONResponse:
        require_leads_key(request, tenant_id, x_leads_key)
        return JSONResponse(settings_view(tenant_id), headers={"Cache-Control": "no-store"})

    @router.put("/api/v1/tenants/{tenant_id}/settings")
    def put_settings(
        tenant_id: str,
        update: SettingsUpdate,
        request: Request,
        x_leads_key: KeyHeader = None,
        dry_run: Annotated[bool, Query()] = False,
    ) -> JSONResponse:
        require_leads_key(request, tenant_id, x_leads_key)
        return save_settings(tenant_id, update, dry_run)

    return router
