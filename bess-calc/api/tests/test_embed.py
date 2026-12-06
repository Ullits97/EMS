"""Embed options: /embed/{tenant}, resizer script, snippet page, WP plugin lint."""

import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from api import embed  # noqa: E402
from api.main import app  # noqa: E402

client = TestClient(app)


def test_embed_page_default():
    r = client.get("/embed/demo")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/html")
    body = r.text
    assert 'id="bess-calc"' in body
    assert 'data-tenant="demo"' in body
    assert 'data-api=""' in body  # same origin
    assert 'data-bess-embed="*"' in body
    assert '<script src="/widget.js"></script>' in body
    assert "Demo Energi ApS" in body
    assert "background: #ffffff" in body
    assert "data-lang" not in body
    # framable: no X-Frame-Options, no frame-ancestors unless configured
    assert "x-frame-options" not in r.headers
    assert "content-security-policy" not in r.headers


def test_embed_page_transparent_and_lang():
    r = client.get("/embed/demo", params={"bg": "transparent", "lang": "en"})
    assert "background: transparent" in r.text
    assert 'data-lang="en"' in r.text
    assert '<html lang="da">' in r.text  # passthrough only


def test_embed_page_rejects_bad_lang_and_tenant():
    r = client.get("/embed/demo", params={"lang": '"><script>x</script>'})
    assert r.status_code == 200
    assert "data-lang" not in r.text and "<script>x" not in r.text
    assert client.get("/embed/nope").status_code == 404
    assert client.get("/embed/..%2Fdemo").status_code == 404


def test_embed_allowed_origins(tmp_path, monkeypatch):
    (tmp_path / "acme.yaml").write_text(
        'branding: {name: "Acme <b>"}\n'
        "embed:\n  allowed_origins: ['https://www.acme.dk/', 'javascript:x', 'http://localhost:8191']\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(embed, "TENANTS_DIR", tmp_path)
    embed._tenant_embed_info.cache_clear()
    try:
        r = client.get("/embed/acme")
        assert r.status_code == 200
        assert (
            r.headers["content-security-policy"]
            == "frame-ancestors 'self' https://www.acme.dk http://localhost:8191"
        )
        assert 'data-bess-embed="https://www.acme.dk http://localhost:8191"' in r.text
        assert "Acme &lt;b&gt;" in r.text
    finally:
        embed._tenant_embed_info.cache_clear()


def test_embed_env_overrides(monkeypatch):
    monkeypatch.setenv("BESSCALC_EMBED_WIDGET_URL", "https://cdn.example.dk/widget.js")
    monkeypatch.setenv("BESSCALC_EMBED_API_BASE", "https://api.example.dk")
    r = client.get("/embed/demo")
    assert '<script src="https://cdn.example.dk/widget.js"></script>' in r.text
    assert 'data-api="https://api.example.dk"' in r.text


def test_resizer_script_served():
    r = client.get("/embed/iframe-resizer.js")
    assert r.status_code == 200
    assert "javascript" in r.headers["content-type"]
    assert "bess-calc:height" in r.text


def test_snippet_page_lists_tenants():
    r = client.get("/embed-snippet")
    assert r.status_code == 200
    assert '["demo"]' in r.text
    assert "/*__TENANTS__*/" not in r.text
    assert "Kopiér kode" in r.text


def test_existing_routes_untouched():
    assert client.get("/health").status_code == 200
    assert client.get("/api/v1/tenants/demo/catalog").status_code == 200


WP_DIR = ROOT / "integrations" / "wordpress"


@pytest.mark.skipif(shutil.which("php") is None, reason="php not installed")
def test_wordpress_plugin_php_lint_and_smoke():
    for f in sorted(WP_DIR.rglob("*.php")):
        res = subprocess.run(["php", "-l", str(f)], capture_output=True, text=True)
        assert res.returncode == 0, res.stdout + res.stderr
    res = subprocess.run(
        ["php", str(WP_DIR / "tests" / "shortcode_smoke.php")], capture_output=True, text=True
    )
    assert res.returncode == 0, res.stdout + res.stderr
