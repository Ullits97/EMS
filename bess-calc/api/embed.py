"""Embed options (opt-in feature "embed-options").

Routes (registered on the app with one `include_router` hook in main.py):

    GET /embed/iframe-resizer.js   host-page helper that auto-sizes the iframe
    GET /embed/{tenant_id}         minimal full page hosting the widget, for
                                   <iframe> embedding (?bg=transparent, ?lang=xx)
    GET /embed-snippet             installer snippet generator (Danish UI)

Nothing here changes existing endpoints or outputs. The tenant YAML may carry
an optional block, read only by this module:

    embed:
      allowed_origins: ["https://www.installer.dk"]

When set, /embed/{tenant} sends `Content-Security-Policy: frame-ancestors`
for those origins, and the in-widget resize bridge only answers handshakes
from them. When absent, any site may frame the page (the bridge then answers
any parent, but only ever posts the height back to that parent's origin).

Env (optional):
    BESSCALC_EMBED_WIDGET_URL  script URL used by /embed pages
                               (default: "<root_path>/widget.js", same origin)
    BESSCALC_EMBED_API_BASE    data-api used by /embed pages
                               (default: "<root_path>", i.e. same origin)
"""

from __future__ import annotations

import html
import json
import os
import re
from functools import lru_cache
from pathlib import Path

import yaml
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse

from . import tenant_config

# None = follow api.tenant_config.tenants_dir() (honours BESSCALC_TENANTS_DIR);
# tests may monkeypatch a directory here.
TENANTS_DIR: Path | None = None
RESIZER_JS = Path(__file__).parent.parent / "widget" / "embed" / "iframe-resizer.js"
SNIPPET_HTML = Path(__file__).parent / "static" / "embed-snippet.html"

_TENANT_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_LANG_RE = re.compile(r"^[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})?$")
_ORIGIN_RE = re.compile(r"^https?://[A-Za-z0-9.-]+(:\d{1,5})?$")
_COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{3,8}$")

NO_CACHE = {"Cache-Control": "no-store"}

router = APIRouter(include_in_schema=False)


def _tenants_dir() -> Path:
    return TENANTS_DIR if TENANTS_DIR is not None else tenant_config.tenants_dir()


@lru_cache(maxsize=32)
def _tenant_embed_info(tenant_id: str) -> dict:
    """Branding name/colour + optional embed.allowed_origins for a tenant.
    Reads the YAML directly (public fields only) so this module stays
    independent of how main.py models tenants."""
    path = _tenants_dir() / f"{tenant_id}.yaml"
    if not _TENANT_RE.match(tenant_id) or not path.exists():
        raise HTTPException(status_code=404, detail=f"Ukendt tenant: {tenant_id}")
    with open(path, encoding="utf-8") as fh:
        raw = yaml.safe_load(fh) or {}
    branding = raw.get("branding") or {}
    embed_cfg = raw.get("embed") or {}
    origins = [
        o.rstrip("/")
        for o in (embed_cfg.get("allowed_origins") or [])
        if isinstance(o, str) and _ORIGIN_RE.match(o.rstrip("/"))
    ]
    color = str(branding.get("primary_color") or "")
    return {
        "name": str(branding.get("name") or tenant_id),
        "primary_color": color if _COLOR_RE.match(color) else "#1d7a5f",
        "allowed_origins": tuple(origins),
    }


def list_tenant_ids() -> list[str]:
    return sorted(p.stem for p in _tenants_dir().glob("*.yaml") if _TENANT_RE.match(p.stem))


def render_embed_page(
    tenant_id: str,
    *,
    transparent: bool = False,
    lang: str | None = None,
    root_path: str = "",
) -> tuple[str, dict[str, str]]:
    """HTML for /embed/{tenant_id} plus response headers."""
    info = _tenant_embed_info(tenant_id)
    esc = lambda s: html.escape(s, quote=True)  # noqa: E731
    widget_url = os.environ.get("BESSCALC_EMBED_WIDGET_URL") or f"{root_path}/widget.js"
    api_base = os.environ.get("BESSCALC_EMBED_API_BASE")
    if api_base is None:
        api_base = root_path
    origins = info["allowed_origins"]
    attrs = [
        'id="bess-calc"',
        f'data-tenant="{esc(tenant_id)}"',
        f'data-api="{esc(api_base)}"',
        f'data-bess-embed="{esc(" ".join(origins) if origins else "*")}"',
    ]
    if lang and _LANG_RE.match(lang):
        attrs.append(f'data-lang="{esc(lang)}"')
    bg = "transparent" if transparent else "#ffffff"
    title = "Battery calculator" if (lang or "").lower().startswith("en") else "Batteriberegner"
    page = f"""<!doctype html>
<html lang="da">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <meta name="color-scheme" content="light" />
    <meta name="theme-color" content="{esc(info["primary_color"])}" />
    <title>{title} · {esc(info["name"])}</title>
    <style>
      html, body {{ margin: 0; padding: 0; background: {bg}; }}
      body {{ padding: 1px 0; }}
      #bess-calc .bc-root {{ margin: 0 auto; }}
    </style>
  </head>
  <body{' class="bc-embed-transparent"' if transparent else ""}>
    <div {" ".join(attrs)}></div>
    <script src="{esc(widget_url)}"></script>
  </body>
</html>
"""
    headers = {
        **NO_CACHE,
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "strict-origin-when-cross-origin",
    }
    if origins:
        headers["Content-Security-Policy"] = "frame-ancestors 'self' " + " ".join(origins)
    return page, headers


@router.get("/embed/iframe-resizer.js")
def iframe_resizer() -> FileResponse:
    return FileResponse(RESIZER_JS, media_type="application/javascript", headers=NO_CACHE)


@router.get("/embed/{tenant_id}", response_class=HTMLResponse)
def embed_page(
    tenant_id: str, request: Request, bg: str | None = None, lang: str | None = None
) -> HTMLResponse:
    page, headers = render_embed_page(
        tenant_id,
        transparent=(bg == "transparent"),
        lang=lang,
        root_path=request.scope.get("root_path", "").rstrip("/"),
    )
    return HTMLResponse(page, headers=headers)


@router.get("/embed-snippet", response_class=HTMLResponse)
def embed_snippet() -> HTMLResponse:
    page = SNIPPET_HTML.read_text(encoding="utf-8").replace(
        "/*__TENANTS__*/[]", json.dumps(list_tenant_ids()).replace("<", "\\u003c")
    )
    return HTMLResponse(page, headers={**NO_CACHE, "X-Content-Type-Options": "nosniff"})
