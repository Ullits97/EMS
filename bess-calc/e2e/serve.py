"""Start the API for the Playwright suite with throwaway state.

Run from bess-calc/ (playwright.config.ts does this):
    python e2e/serve.py --port 8980 --state-dir /tmp/bess-e2e-xyz

The tenant YAMLs in e2e/tenants/ are copied into <state-dir>/tenants and the
API's tenants directory is pointed there, so the real api/tenants/ is never
read; leads go to <state-dir>/leads.db. Outbound mail is disabled.
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


INSTALLER_SITE = """<!doctype html>
<html lang="da">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <title>E2E installatørside</title>
    <style>
      body {{ margin: 0; font-family: sans-serif; }}
      main {{ max-width: 900px; margin: 0 auto; padding: 16px; }}
    </style>
  </head>
  <body>
    <main>
      <h1>E2E installatørside</h1>
      <div id="bess-calc" data-tenant="{tenant}" data-api="{api}"></div>
      <script src="{api}/widget.js"></script>
    </main>
  </body>
</html>
"""


def _add_installer_site(app, api_url: str) -> None:
    """GET /e2e-installer-site?tenant=<id>: a fake installer page embedding
    the widget via the script-tag contract. Tests open it as
    http://localhost:<port>/... while the widget talks to
    http://127.0.0.1:<port>, so the embed runs cross-origin (CORS) like on a
    real customer site. Test-only; added here, not in api/main.py."""
    from fastapi.responses import HTMLResponse

    @app.get("/e2e-installer-site", include_in_schema=False)
    def installer_site(tenant: str = "e2e-plain") -> HTMLResponse:
        safe = "".join(c for c in tenant if c.isalnum() or c in "-_")
        return HTMLResponse(INSTALLER_SITE.format(tenant=safe, api=api_url))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--state-dir", type=Path, required=True)
    args = parser.parse_args()

    tenants = args.state_dir / "tenants"
    tenants.mkdir(parents=True, exist_ok=True)
    for src in (HERE / "tenants").glob("*.yaml"):
        shutil.copy(src, tenants / src.name)

    os.environ["BESSCALC_LEADS_DB"] = str(args.state_dir / "leads.db")
    os.environ.pop("SMTP_HOST", None)  # never send lead emails
    # Installer mode for e2e-installer.yaml: throwaway token secret and key
    # (the key must match INSTALLER_KEY in tests/fixtures.ts).
    os.environ.setdefault("BESSCALC_INSTALLER_SECRET", "e2e-installer-secret-0123456789")
    os.environ.setdefault("E2E_INSTALLER_KEY", "e2e-installer-key-0123")
    sys.path[:0] = [str(ROOT), str(ROOT / "engine" / "src")]

    import api.main
    import uvicorn

    api.main.TENANTS_DIR = tenants
    _add_installer_site(api.main.app, f"http://127.0.0.1:{args.port}")
    uvicorn.run(api.main.app, host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
