"""Regression tests for the findings in docs/security-review.md (one block
per finding, numbered like the document)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "engine" / "src"))

import api.installer as installer  # noqa: E402
from api import tenant_config  # noqa: E402
from api.main import create_app  # noqa: E402
from api.settings import Settings  # noqa: E402

TENANT = "installerdemo"
INSTALLER_KEY = "installer-key-for-tests-0001"
SECRET = "hardening-test-secret-0123456789"

ADVANCED_BLOCK = """
advanced_mode:
  enabled: true
  key_env: "BESSCALC_HARDENING_INSTALLER_KEY"
"""


@pytest.fixture
def advanced_tenant(tmp_path, monkeypatch):
    """Scratch tenant dir: demo + `installerdemo` (demo with advanced mode on)."""
    demo = (tenant_config.TENANTS_DIR / "demo.yaml").read_text(encoding="utf-8")
    (tmp_path / "demo.yaml").write_text(demo, encoding="utf-8")
    (tmp_path / f"{TENANT}.yaml").write_text(demo + ADVANCED_BLOCK, encoding="utf-8")
    monkeypatch.setenv("BESSCALC_TENANTS_DIR", str(tmp_path))
    monkeypatch.setenv(installer.SECRET_ENV, SECRET)
    monkeypatch.setenv("BESSCALC_HARDENING_INSTALLER_KEY", INSTALLER_KEY)
    tenant_config.load_tenant_config.cache_clear()
    installer.limiter.reset()
    yield
    installer.limiter.reset()
    tenant_config.load_tenant_config.cache_clear()


def _verify(client: TestClient, key: str, ip: str | None = None):
    headers = {"X-Forwarded-For": ip} if ip else {}
    return client.post(
        f"/api/v1/tenants/{TENANT}/installer/verify", json={"key": key}, headers=headers
    )


# --- S1: installer verify lockout keyed on the real client IP -----------------


def test_s1_installer_lockout_uses_forwarded_client_ip(advanced_tenant):
    client = TestClient(create_app(Settings(trust_proxy_headers=True)))
    for _ in range(installer.MAX_FAILURES):
        assert _verify(client, "wrong-key-wrong-key", ip="203.0.113.9").status_code == 403
    assert _verify(client, INSTALLER_KEY, ip="203.0.113.9").status_code == 429
    # Another client behind the same proxy is not locked out.
    assert _verify(client, INSTALLER_KEY, ip="198.51.100.7").status_code == 200


def test_s1_installer_lookups_do_not_grow_failure_table(advanced_tenant):
    client = TestClient(create_app(Settings(trust_proxy_headers=True)))
    for i in range(20):
        assert _verify(client, INSTALLER_KEY, ip=f"192.0.2.{i}").status_code == 200
    assert len(installer.limiter) == 0
    _verify(client, "wrong-key-wrong-key", ip="192.0.2.200")
    assert len(installer.limiter) == 1
