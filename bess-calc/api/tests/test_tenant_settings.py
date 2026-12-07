"""Installer tenant settings (api/tenant_settings.py, /admin/settings).

Every test works on a copy of demo.yaml in tmp_path (BESSCALC_TENANTS_DIR);
the real api/tenants/ directory is never written.
"""

import os
import shutil
import sys
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from api import embed, tenant_settings  # noqa: E402
from api.main import app  # noqa: E402

KEY = "settings-test-key-1234567890"
REAL_DEMO = ROOT / "api" / "tenants" / "demo.yaml"

client = TestClient(app)


@pytest.fixture()
def tenants(tmp_path, monkeypatch):
    shutil.copy(REAL_DEMO, tmp_path / "demo.yaml")
    monkeypatch.setenv("BESSCALC_TENANTS_DIR", str(tmp_path))
    monkeypatch.setenv("BESSCALC_LEADS_KEY_DEMO", KEY)
    monkeypatch.delenv("BESSCALC_TENANT_EDIT", raising=False)
    embed._tenant_embed_info.cache_clear()
    yield tmp_path
    embed._tenant_embed_info.cache_clear()


@pytest.fixture()
def editable(tenants, monkeypatch):
    monkeypatch.setenv("BESSCALC_TENANT_EDIT", "1")
    return tenants


H = {"X-Leads-Key": KEY}


def _get():
    r = client.get("/api/v1/tenants/demo/settings", headers=H)
    assert r.status_code == 200, r.text
    return r.json()


def _update(view, **changes):
    body = {
        "version": view["version"],
        "branding": dict(view["branding"]),
        "products": [dict(p) for p in view["products"]],
        "features": {f["key"]: f["enabled"] for f in view["features"] if f["available"]},
    }
    body.update(changes)
    return body


def _put(body, **params):
    return client.put("/api/v1/tenants/demo/settings", headers=H, json=body, params=params)


def test_settings_page_served():
    r = client.get("/admin/settings")
    assert r.status_code == 200
    assert "Indstillinger" in r.text
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["cache-control"] == "no-store"


def test_admin_links_to_settings():
    assert 'href="/admin/settings"' in client.get("/admin").text


def test_get_requires_key(tenants):
    assert client.get("/api/v1/tenants/demo/settings").status_code == 403
    r = client.get("/api/v1/tenants/demo/settings", headers={"X-Leads-Key": "wrong-key-wrong-key"})
    assert r.status_code == 403
    assert client.get("/api/v1/tenants/nope/settings", headers=H).status_code == 404


def test_get_view_read_only_by_default(tenants):
    view = _get()
    assert view["editable"] is False
    assert view["branding"]["name"] == "Demo Energi ApS"
    assert view["branding"]["primary_color"] == "#1d7a5f"
    assert len(view["products"]) == 3
    feats = {f["key"]: f for f in view["features"]}
    assert feats["size_comparison"]["enabled"] is True
    assert feats["financing"]["enabled"] is True and feats["financing"]["available"]
    assert feats["optimal_dispatch"]["enabled"] is False
    assert all(f["description"] and f["label"] for f in view["features"])
    assert view["preview_url"] == "/embed/demo"
    # secrets never leave the server
    assert "leads" not in view and "BESSCALC_LEADS_KEY_DEMO" not in str(view)


def test_put_forbidden_when_read_only(tenants):
    before = (tenants / "demo.yaml").read_bytes()
    r = _put(_update(_get()))
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "tenant_edit_disabled"
    assert (tenants / "demo.yaml").read_bytes() == before
    assert not (tenants / ".backups").exists()


def test_dry_run_allowed_when_read_only(tenants):
    view = _get()
    r = _put(_update(view), dry_run="true")
    assert r.status_code == 200, r.text
    assert r.json()["saved"] is False


def test_save_writes_backup_and_updates_catalog(editable):
    original = (editable / "demo.yaml").read_bytes()
    view = _get()
    assert view["editable"] is True
    products = [dict(p) for p in view["products"]]
    products[0]["price_dkk_installed"] = 33500
    products.append(
        {
            "name": "Ekstra 20 kWh",
            "capacity_kwh": 20,
            "power_kw": 10,
            "price_dkk_installed": 95000,
            "roundtrip_efficiency": 0.92,
            "depth_of_discharge": 0.9,
        }
    )
    body = _update(
        view,
        branding={
            "name": "Nyt Navn ApS",
            "primary_color": "#0b4f8a",
            "logo_url": "https://example.com/logo.png",
        },
        products=products,
        features={"size_comparison": False, "optimal_dispatch": True, "financing": False},
    )
    r = _put(body)
    assert r.status_code == 200, r.text
    res = r.json()
    assert res["saved"] is True and res["version"] != view["version"]

    backups = list((editable / ".backups").glob("demo-*.yaml"))
    assert len(backups) == 1 and backups[0].read_bytes() == original
    assert not list(editable.glob(".demo.*.tmp"))

    raw = yaml.safe_load((editable / "demo.yaml").read_text(encoding="utf-8"))
    assert raw["branding"]["name"] == "Nyt Navn ApS"
    assert raw["branding"]["contact_email"] == "kontakt@demoenergi.dk"  # untouched field kept
    assert raw["leads"] == {
        "notify_email": "leads@demoenergi.dk",
        "api_key_env": "BESSCALC_LEADS_KEY_DEMO",
    }
    assert "size_comparison" not in raw
    assert raw["optimal_dispatch"] is True
    assert (
        raw["financing"]["offered"] is False
        and raw["financing"]["partner_name"] == "Demo Finans A/S"
    )
    assert raw["products"][0]["cycle_life"] == 6000  # technical fields kept

    cat = client.get("/api/v1/tenants/demo/catalog").json()  # caches dropped
    assert cat["branding"]["name"] == "Nyt Navn ApS"
    assert cat["branding"]["primary_color"] == "#0b4f8a"
    assert [p["price_dkk_installed"] for p in cat["products"]][0] == 33500
    assert len(cat["products"]) == 4
    assert cat.get("optimal_dispatch") is True
    assert "size_comparison" not in cat and "financing" not in cat
    assert "Nyt Navn ApS" in client.get("/embed/demo").text

    assert _get()["version"] == res["version"]


def test_unchanged_save_keeps_catalog(editable):
    before = client.get("/api/v1/tenants/demo/catalog").json()
    r = _put(_update(_get()))
    assert r.status_code == 200, r.text
    assert client.get("/api/v1/tenants/demo/catalog").json() == before


def test_version_conflict(editable):
    view = _get()
    assert _put(_update(view)).status_code == 200
    r = _put(_update(view))  # stale version
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "version_conflict"


@pytest.mark.parametrize(
    "mutate, where",
    [
        (lambda b: b["branding"].update(primary_color="green"), "branding.primary_color"),
        (lambda b: b["branding"].update(logo_url="javascript:alert(1)"), "branding.logo_url"),
        (
            lambda b: b["products"][0].update(price_dkk_installed=-5),
            "products.0.price_dkk_installed",
        ),
        (lambda b: b["products"][0].update(evil="x"), "products[0]"),
        (lambda b: b["features"].update(made_up=True), "features.made_up"),
    ],
)
def test_invalid_rejected_without_writing(editable, mutate, where):
    before = (editable / "demo.yaml").read_bytes()
    body = _update(_get())
    mutate(body)
    r = _put(body)
    assert r.status_code == 422, r.text
    assert r.json()["error"]["code"] == "tenant_invalid"
    assert any(i["where"].endswith(where) and i["severity"] == "error" for i in r.json()["issues"])
    assert (editable / "demo.yaml").read_bytes() == before
    assert not (editable / ".backups").exists()


def test_empty_products_rejected(editable):
    r = _put(_update(_get(), products=[]))
    assert r.status_code == 422


def test_financing_needs_existing_block(editable):
    path = editable / "demo.yaml"
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    del raw["financing"]
    path.write_text(yaml.safe_dump(raw, allow_unicode=True), encoding="utf-8")
    view = _get()
    fin = next(f for f in view["features"] if f["key"] == "financing")
    assert fin["available"] is False
    r = _put(_update(view, features={"financing": True}))
    assert r.status_code == 422


def test_sanity_warnings_returned(editable):
    # light yellow: valid hex but poor contrast with white text -> warning, still saved
    r = _put(_update(_get(), branding={"name": "X", "primary_color": "#ffff99", "logo_url": ""}))
    assert r.status_code == 200, r.text
    assert any(
        i["severity"] == "warning" and "primary_color" in i["where"] for i in r.json()["issues"]
    )


def test_backups_pruned(editable, monkeypatch):
    monkeypatch.setattr(tenant_settings, "BACKUP_KEEP", 2)
    for _ in range(4):
        assert _put(_update(_get())).status_code == 200
    assert len(list((editable / ".backups").glob("demo-*.yaml"))) == 2


def test_backup_dir_not_loaded_as_tenant(editable):
    assert _put(_update(_get())).status_code == 200
    assert client.get("/health").json()["tenants"] == 1


def test_atomic_write_failure_keeps_original(editable, monkeypatch):
    before = (editable / "demo.yaml").read_bytes()

    def boom(*a, **k):
        raise OSError("disk full")

    monkeypatch.setattr(tenant_settings.os, "replace", boom)
    with pytest.raises(OSError):
        tenant_settings.atomic_write(editable / "demo.yaml", "x: 1\n")
    assert (editable / "demo.yaml").read_bytes() == before
    assert not list(editable.glob(".demo.*.tmp"))


def test_other_process_write_picked_up_when_editing(editable):
    from api.main import create_app

    with TestClient(create_app()) as c2:
        assert (
            c2.get("/api/v1/tenants/demo/catalog").json()["branding"]["name"] == "Demo Energi ApS"
        )
        # simulate a save by another worker: edit the file behind this app's back
        path = editable / "demo.yaml"
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        raw["branding"]["name"] = "Anden Proces ApS"
        path.write_text(yaml.safe_dump(raw, allow_unicode=True), encoding="utf-8")
        os.utime(path, ns=(1, 10**18))
        assert (
            c2.get("/api/v1/tenants/demo/catalog").json()["branding"]["name"] == "Anden Proces ApS"
        )


def test_danish_messages():
    assert tenant_settings.danish("Input should be greater than 0") == "skal være større end 0"
    assert "kontrast" in tenant_settings.danish("white text on #ffff99 has contrast 1.10:1, below")
    assert tenant_settings.danish("something new") == "something new"
