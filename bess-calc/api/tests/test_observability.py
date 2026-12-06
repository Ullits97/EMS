"""Observability + anonymous funnel analytics (api/observability.py,
api/analytics.py, tools/stats.py): opt-in behavior, no PII in logs,
Prometheus text format, aggregation and the X-Leads-Key guard."""

import io
import json
import logging
import re
import shutil
import sys
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import api.main as main  # noqa: E402
from api import analytics, observability, tenant_config  # noqa: E402

client = TestClient(main.app)
LEADS_KEY = "demo-leads-key-change-me"
SOURCE_TENANTS_DIR = tenant_config.TENANTS_DIR
ENV_VARS = (
    "BESSCALC_ACCESS_LOG",
    "BESSCALC_LOG_IPS",
    "BESSCALC_METRICS",
    "BESSCALC_METRICS_TOKEN",
)

SIM_BODY = {
    "tenant_id": "demo",
    "request": {
        "battery": {
            "name": "Standard 10 kWh",
            "capacity_kwh": 10,
            "power_kw": 5,
            "roundtrip_efficiency": 0.92,
            "depth_of_discharge": 0.9,
            "price_dkk_installed": 52000,
        },
        "pv": {"kwp": 6, "orientation": "S"},
        "consumption": {"annual_kwh": 5500, "profile": "base_ev"},
        "site": {"price_area": "DK1", "dso": "n1"},
        "scenario": {"tax_scenario": "low_2026_27"},
    },
}


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    for name in ENV_VARS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.delenv("SMTP_HOST", raising=False)
    monkeypatch.setenv("BESSCALC_ANALYTICS_DB", str(tmp_path / "analytics.db"))
    monkeypatch.setenv("BESSCALC_LEADS_DB", str(tmp_path / "leads.db"))

    # Leads key comes from the env var named in demo.yaml (api_key_env).
    monkeypatch.setenv("BESSCALC_LEADS_KEY_DEMO", LEADS_KEY)

    tenants = tmp_path / "tenants"
    tenants.mkdir()
    shutil.copy(SOURCE_TENANTS_DIR / "demo.yaml", tenants / "demo.yaml")
    text = (SOURCE_TENANTS_DIR / "demo.yaml").read_text(encoding="utf-8")
    (tenants / "insight.yaml").write_text("analytics: true\n" + text, encoding="utf-8")
    monkeypatch.setenv("BESSCALC_TENANTS_DIR", str(tenants))
    tenant_config.load_tenant_config.cache_clear()
    main.app.state.limiter.reset()
    observability.METRICS.reset()
    observability.EVENTS_PER_CLIENT.reset()
    observability.EVENTS_PER_TENANT.reset()
    yield
    tenant_config.load_tenant_config.cache_clear()
    main.app.state.limiter.reset()


@pytest.fixture
def access_log():
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(logging.Formatter("%(message)s"))
    logger = observability.access_logger
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    yield stream
    logger.removeHandler(handler)


def _records(stream: io.StringIO) -> list[dict]:
    return [json.loads(line) for line in stream.getvalue().splitlines() if line.strip()]


# --- defaults: nothing changes ----------------------------------------------


def test_off_by_default_no_header_no_log_no_metrics(access_log):
    resp = client.get("/health")
    assert resp.status_code == 200
    assert "x-request-id" not in resp.headers
    assert access_log.getvalue() == ""
    assert client.get("/metrics").status_code == 404


def test_catalog_has_no_analytics_field_by_default():
    body = client.get("/api/v1/tenants/demo/catalog").json()
    assert "analytics" not in body


def test_catalog_announces_analytics_when_enabled():
    assert client.get("/api/v1/tenants/insight/catalog").json()["analytics"] is True


# --- access log --------------------------------------------------------------


def test_access_log_is_json_without_pii(monkeypatch, access_log):
    monkeypatch.setenv("BESSCALC_ACCESS_LOG", "1")
    contact = {"name": "Hemmelig Hansen", "phone": "+4512345678", "email": "hemmelig@example.dk"}
    result = client.post("/api/v1/simulate", json=SIM_BODY).json()
    resp = client.post(
        "/api/v1/tenants/demo/leads?ref=nyhedsbrev-hansen",
        json={"contact": contact, "request": result["input_echo"], "result": result},
    )
    assert resp.status_code == 200

    text = access_log.getvalue()
    for secret in (*contact.values(), "nyhedsbrev-hansen", "testclient", "5500"):
        assert secret not in text
    records = _records(access_log)
    assert [r["route"] for r in records] == [
        "/api/v1/simulate",
        "/api/v1/tenants/{tenant_id}/leads",
    ]
    for rec in records:
        assert set(rec) == {"ts", "type", "request_id", "method", "route", "status", "duration_ms", "tenant"}
        assert rec["tenant"] == "demo"
        assert rec["status"] == 200
        assert rec["duration_ms"] >= 0


def test_access_log_ip_only_when_opted_in(monkeypatch, access_log):
    monkeypatch.setenv("BESSCALC_ACCESS_LOG", "1")
    client.get("/health")
    monkeypatch.setenv("BESSCALC_LOG_IPS", "1")
    client.get("/health")
    first, second = _records(access_log)
    assert "ip" not in first
    assert second["ip"] == "testclient"
    assert first["tenant"] == "-"


def test_unknown_tenant_and_unmatched_paths_are_not_echoed(monkeypatch, access_log):
    monkeypatch.setenv("BESSCALC_ACCESS_LOG", "1")
    client.get("/api/v1/tenants/kunde-jens@example.dk/catalog")
    client.get("/private/jens-hansen")
    text = access_log.getvalue()
    assert "jens" not in text
    first, second = _records(access_log)
    assert first["tenant"] == "unknown" and first["status"] == 404
    assert second["route"] == "<unmatched>"


def test_request_id_accepted_or_generated(monkeypatch):
    monkeypatch.setenv("BESSCALC_ACCESS_LOG", "1")
    assert client.get("/health", headers={"X-Request-ID": "abc-123"}).headers["x-request-id"] == "abc-123"
    generated = client.get("/health", headers={"X-Request-ID": "bad id\twith spaces"}).headers["x-request-id"]
    assert re.fullmatch(r"[0-9a-f]{32}", generated)
    assert re.fullmatch(r"[0-9a-f]{32}", client.get("/health").headers["x-request-id"])


# --- metrics -----------------------------------------------------------------

SAMPLE_RE = re.compile(
    r'^(?P<name>[a-zA-Z_:][a-zA-Z0-9_:]*)'
    r'(?:\{(?P<labels>(?:[a-zA-Z_][a-zA-Z0-9_]*="(?:[^"\\\n]|\\.)*",?)*)\})?'
    r" (?P<value>[-+]?(?:[0-9.]+(?:e[-+]?[0-9]+)?|\+Inf|NaN))$"
)


def parse_prometheus(text: str) -> dict[str, list[tuple[dict, float]]]:
    assert text.endswith("\n")
    samples: dict[str, list[tuple[dict, float]]] = {}
    types: dict[str, str] = {}
    for line in text.splitlines():
        if line.startswith("# TYPE "):
            _, _, name, kind = line.split(" ", 3)
            assert kind in {"counter", "gauge", "histogram", "summary", "untyped"}
            types[name] = kind
            continue
        if line.startswith("#"):
            assert line.startswith("# HELP ")
            continue
        m = SAMPLE_RE.match(line)
        assert m, f"unparseable metrics line: {line!r}"
        labels = dict(re.findall(r'([a-zA-Z_][a-zA-Z0-9_]*)="((?:[^"\\]|\\.)*)"', m["labels"] or ""))
        name = m["name"]
        base = re.sub(r"_(bucket|sum|count)$", "", name)
        assert name in types or base in types, f"sample without TYPE: {name}"
        samples.setdefault(name, []).append((labels, float(m["value"])))
    return samples


def test_metrics_format_counters_and_histogram(monkeypatch):
    monkeypatch.setenv("BESSCALC_METRICS", "1")
    assert client.post("/api/v1/simulate", json=SIM_BODY).status_code == 200
    client.get("/health")
    client.get("/health")
    client.get("/api/v1/tenants/demo/catalog")

    resp = client.get("/metrics")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/plain; version=0.0.4")
    samples = parse_prometheus(resp.text)

    reqs = {
        (lab["route"], lab["status"], lab["tenant"]): v
        for lab, v in samples["besscalc_http_requests_total"]
    }
    assert reqs[("/health", "200", "-")] == 2
    assert reqs[("/api/v1/tenants/{tenant_id}/catalog", "200", "demo")] == 1
    assert reqs[("/api/v1/simulate", "200", "demo")] == 1

    buckets = samples["besscalc_simulate_duration_seconds_bucket"]
    values = [v for _, v in buckets]
    assert values == sorted(values)  # cumulative
    assert buckets[-1][0]["le"] == "+Inf" and buckets[-1][1] == 1
    assert samples["besscalc_simulate_duration_seconds_count"][0][1] == 1
    assert samples["besscalc_simulate_duration_seconds_sum"][0][1] > 0


def test_metrics_token(monkeypatch):
    monkeypatch.setenv("BESSCALC_METRICS", "1")
    monkeypatch.setenv("BESSCALC_METRICS_TOKEN", "s3cret")
    assert client.get("/metrics").status_code == 401
    assert client.get("/metrics", headers={"Authorization": "Bearer nope"}).status_code == 401
    assert client.get("/metrics", headers={"Authorization": "Bearer s3cret"}).status_code == 200


def test_metrics_label_escaping():
    m = observability.Metrics()
    m.observe_request("GET", 'we"ird\\route\n', 200, "-", 0.01)
    parse_prometheus(m.render())


# --- events ------------------------------------------------------------------


def test_events_rejected_when_tenant_has_analytics_off():
    resp = client.post("/api/v1/tenants/demo/events", json={"event": "widget_loaded"})
    assert resp.status_code == 404
    assert not analytics.db_path().exists()
    assert client.post("/api/v1/tenants/nope/events", json={"event": "widget_loaded"}).status_code == 404


def test_events_counted_and_validated(monkeypatch):
    monkeypatch.setenv("BESSCALC_METRICS", "1")
    url = "/api/v1/tenants/insight/events"
    assert client.post(url, json={"event": "widget_loaded"}).status_code == 204
    # text/plain body (what the widget sends to avoid a CORS preflight)
    resp = client.post(url, content='{"event":"widget_loaded"}', headers={"Content-Type": "text/plain"})
    assert resp.status_code == 204
    assert client.post(url, json={"event": "result_shown", "email": "x@y.dk"}).status_code == 204
    assert client.post(url, json={"event": "evil"}).status_code == 422
    assert client.post(url, content="not json").status_code == 422
    assert client.post(url, content="x" * 5000).status_code == 413

    assert "/api/v1/tenants/{tenant_id}/events" in client.get("/metrics").text
    stats = analytics.tenant_stats("insight")["windows"]["30d"]["counts"]
    assert stats["widget_loaded"] == 2 and stats["result_shown"] == 1
    assert "insight" in client.get("/metrics").text

    # Only aggregate columns exist — nothing that could identify a visitor.
    conn = analytics._connect()
    cols = [r[1] for r in conn.execute("PRAGMA table_info(event_counts)")]
    conn.close()
    assert cols == ["tenant_id", "day", "event", "count"]
    assert b"x@y.dk" not in analytics.db_path().read_bytes()


def test_events_rate_limited(monkeypatch):
    monkeypatch.setattr(observability, "EVENTS_PER_CLIENT", observability.FixedWindowLimiter(3))
    url = "/api/v1/tenants/insight/events"
    codes = [client.post(url, json={"event": "widget_loaded"}).status_code for _ in range(5)]
    assert codes == [204, 204, 204, 429, 429]


# --- aggregation -------------------------------------------------------------


def test_aggregation_windows_and_conversion():
    end = date(2026, 6, 30)
    for _ in range(10):
        analytics.record_event("insight", "widget_loaded", date(2026, 6, 29))
    for _ in range(4):
        analytics.record_event("insight", "calculation_started", date(2026, 6, 1))
    for _ in range(2):
        analytics.record_event("insight", "result_shown", date(2026, 6, 1))
    analytics.record_event("insight", "lead_submitted", date(2026, 6, 1))
    analytics.record_event("insight", "widget_loaded", date(2026, 4, 15))  # 90d only
    analytics.record_event("insight", "widget_loaded", date(2026, 1, 1))  # outside both
    analytics.record_event("other", "widget_loaded", date(2026, 6, 29))  # other tenant

    stats = analytics.tenant_stats("insight", end=end)
    w30, w90 = stats["windows"]["30d"], stats["windows"]["90d"]
    assert w30["from"] == "2026-06-01" and w30["to"] == "2026-06-30"
    assert w30["counts"] == {
        "widget_loaded": 10,
        "calculation_started": 4,
        "result_shown": 2,
        "lead_form_opened": 0,
        "lead_submitted": 1,
    }
    assert w90["counts"]["widget_loaded"] == 11
    conv = w30["conversion"]
    assert conv["calculation_per_load"] == 0.4
    assert conv["result_per_calculation"] == 0.5
    assert conv["lead_per_result"] == 0.5
    assert conv["form_open_per_result"] == 0.0
    assert analytics.tenant_stats("empty", end=end)["windows"]["30d"]["conversion"]["lead_per_load"] is None
    with pytest.raises(ValueError):
        analytics.record_event("insight", "bogus")


# --- stats guard ---------------------------------------------------------------


def test_stats_guard():
    url = "/api/v1/tenants/insight/stats"
    assert client.get(url).status_code == 403
    assert client.get(url, headers={"X-Leads-Key": "wrong"}).status_code == 403
    assert client.get("/api/v1/tenants/nope/stats", headers={"X-Leads-Key": LEADS_KEY}).status_code == 404

    client.post("/api/v1/tenants/insight/events", json={"event": "widget_loaded"})
    resp = client.get(url, headers={"X-Leads-Key": LEADS_KEY})
    assert resp.status_code == 200
    body = resp.json()
    assert body["analytics_enabled"] is True
    assert set(body["windows"]) == {"30d", "90d"}
    assert body["windows"]["30d"]["counts"]["widget_loaded"] == 1


def test_stats_guard_requires_configured_key(tmp_path):
    tenants = tenant_config.tenants_dir()
    text = (tenants / "demo.yaml").read_text(encoding="utf-8")
    no_key = text.replace('  api_key_env: "BESSCALC_LEADS_KEY_DEMO"\n', "")
    assert no_key != text
    (tenants / "nokey.yaml").write_text(no_key, encoding="utf-8")
    resp = client.get("/api/v1/tenants/nokey/stats", headers={"X-Leads-Key": ""})
    assert resp.status_code == 403


# --- CLI -----------------------------------------------------------------------


def test_cli_json_and_table(capsys):
    sys.path.insert(0, str(ROOT / "tools"))
    import stats as stats_cli

    assert stats_cli.main([]) == 1  # no DB yet
    analytics.record_event("insight", "widget_loaded")
    analytics.record_event("insight", "calculation_started")
    capsys.readouterr()

    assert stats_cli.main(["--json", "--days", "7"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data[0]["tenant_id"] == "insight"
    assert data[0]["windows"]["7d"]["conversion"]["calculation_per_load"] == 1.0

    assert stats_cli.main(["--tenant", "insight"]) == 0
    out = capsys.readouterr().out
    assert "Beregner vist" in out and "100.0 %" in out


# --- widget --------------------------------------------------------------------


def test_widget_only_sends_events_when_catalog_opts_in():
    """Static guard on the widget source: every event goes through
    `send`, which bails unless the catalog said `analytics === true`."""
    src = (ROOT / "widget" / "src" / "analytics.ts").read_text(encoding="utf-8")
    assert src.count("fetch(") == 1
    assert "catalog?.analytics === true" in src
    assert 'credentials: "omit"' in src
