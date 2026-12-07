"""Opt-in lead notifications (api/lead_notify). All network/SMTP is mocked:
webhook POSTs go through a patched `_post`, SMTP through a fake smtplib
class, and backoff sleeps are recorded instead of slept."""

import json
import smtplib
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from api.lead_notify import __main__ as cli  # noqa: E402
from api.lead_notify import config as notify_config  # noqa: E402
from api.lead_notify import email_sender, webhook  # noqa: E402
from api.lead_notify.config import WebhookConfig, load_notify_config  # noqa: E402
from api.lead_notify.dispatch import notify_new_lead  # noqa: E402
from api.lead_notify.payload import build_payload, sample_lead  # noqa: E402
from api.main import app  # noqa: E402

client = TestClient(app)
SECRET = "s3cret-for-tests"
SCHEMA_PATH = Path(__file__).resolve().parents[1] / "lead_notify" / "payload.schema.json"

VALID_REQUEST = {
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
}


class FakePoster:
    """Stands in for webhook._post; replays a scripted list of outcomes."""

    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.calls = []

    def __call__(self, url, body, headers, timeout):
        self.calls.append({"url": url, "body": body, "headers": headers, "timeout": timeout})
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        if isinstance(outcome, tuple):
            return outcome
        return outcome, {}


class FakeSMTP:
    instances: list["FakeSMTP"] = []
    fail_times = 0

    def __init__(self, host, port, timeout=None):
        self.host, self.port, self.timeout = host, port, timeout
        self.sent = []
        self.started_tls = False
        self.logged_in = None
        FakeSMTP.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def starttls(self):
        self.started_tls = True

    def login(self, user, password):
        self.logged_in = (user, password)

    def send_message(self, msg):
        if FakeSMTP.fail_times > 0:
            FakeSMTP.fail_times -= 1
            raise smtplib.SMTPServerDisconnected("boom")
        self.sent.append(msg)


@pytest.fixture(autouse=True)
def isolated_env(tmp_path, monkeypatch):
    notify_dir = tmp_path / "notify"
    notify_dir.mkdir()
    monkeypatch.setenv("BESSCALC_LEAD_NOTIFY_DIR", str(notify_dir))
    monkeypatch.setenv("BESSCALC_LEADS_DB", str(tmp_path / "leads.db"))
    for var in ("SMTP_HOST", "SMTP_PORT", "SMTP_USER", "SMTP_PASSWORD", "SMTP_FROM", "SMTP_SSL",
                "SMTP_STARTTLS", "BESSCALC_TENANTS_DIR"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("TEST_WEBHOOK_SECRET", SECRET)
    FakeSMTP.instances = []
    FakeSMTP.fail_times = 0
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(smtplib, "SMTP_SSL", FakeSMTP)
    sleeps: list[float] = []
    monkeypatch.setattr(webhook.time, "sleep", sleeps.append)
    monkeypatch.setattr(email_sender.time, "sleep", sleeps.append)
    return {"dir": notify_dir, "sleeps": sleeps}


@pytest.fixture
def poster(monkeypatch):
    fake = FakePoster([200] * 10)
    monkeypatch.setattr(webhook, "_post", fake)
    return fake


def _write_cfg(notify_dir: Path, tenant: str, text: str) -> None:
    (notify_dir / f"{tenant}.yaml").write_text(text, encoding="utf-8")


WEBHOOK_CFG = """
webhook:
  url: "https://hooks.example.com/catch/1"
  secret_env: TEST_WEBHOOK_SECRET
  max_attempts: 4
  backoff_s: 1
"""


def _submit_lead(contact=None) -> int:
    sim = client.post("/api/v1/simulate", json={"tenant_id": "demo", "request": VALID_REQUEST})
    assert sim.status_code == 200
    result = sim.json()
    body = {
        "contact": contact or {"name": "Jens Hansen", "phone": "12345678", "email": "jens@example.dk"},
        "request": result["input_echo"],
        "result": result,
    }
    resp = client.post("/api/v1/tenants/demo/leads", json=body)
    assert resp.status_code == 200
    return resp.json()["id"]


# --- config ---------------------------------------------------------------------


def test_no_config_file_means_off(isolated_env):
    assert load_notify_config("demo") is None


def test_disabled_flag_means_off(isolated_env):
    _write_cfg(isolated_env["dir"], "demo", WEBHOOK_CFG + "enabled: false\n")
    assert load_notify_config("demo") is None


@pytest.mark.parametrize(
    "text",
    [
        "include_contact: true\n",  # no channel
        "webhook:\n  url: http://example.com/x\n  secret_env: TEST_WEBHOOK_SECRET\n",  # plain http
        "webhook:\n  url: https://x.example.com\n  secret_env: lower_case\n",
        "webhook:\n  url: https://x.example.com\n  secret: inline-secret\n  secret_env: A_B\n",
        "email:\n  to: ['bad\\r\\nBcc: x@y.dk']\n",
    ],
)
def test_invalid_config_rejected(isolated_env, text):
    _write_cfg(isolated_env["dir"], "demo", text)
    with pytest.raises(notify_config.NotifyConfigError):
        load_notify_config("demo")


def test_path_traversal_tenant_ignored(isolated_env):
    assert load_notify_config("../demo") is None


def test_http_allowed_for_localhost():
    cfg = WebhookConfig(url="http://127.0.0.1:8801/hook", secret_env="TEST_WEBHOOK_SECRET")
    assert cfg.url.startswith("http://")


# --- endpoint integration -------------------------------------------------------


def test_off_by_default_uses_legacy_path(isolated_env, poster, monkeypatch):
    import api.main as main

    legacy_calls = []
    monkeypatch.setattr(main, "send_lead_notification", lambda *a: legacy_calls.append(a))
    _submit_lead()
    assert poster.calls == []
    assert len(legacy_calls) == 1  # demo tenant has leads.notify_email


def test_lead_triggers_signed_webhook(isolated_env, poster, monkeypatch):
    import api.main as main

    legacy_calls = []
    monkeypatch.setattr(main, "send_lead_notification", lambda *a: legacy_calls.append(a))
    _write_cfg(isolated_env["dir"], "demo", WEBHOOK_CFG)

    lead_id = _submit_lead()

    assert legacy_calls == []  # superseded when opted in
    assert len(poster.calls) == 1
    call = poster.calls[0]
    assert call["url"] == "https://hooks.example.com/catch/1"
    headers = call["headers"]
    assert webhook.verify(SECRET, headers["X-BessCalc-Timestamp"], call["body"], headers["X-BessCalc-Signature"])
    assert not webhook.verify("wrong", headers["X-BessCalc-Timestamp"], call["body"], headers["X-BessCalc-Signature"])
    payload = json.loads(call["body"])
    assert payload["event"] == "lead.created"
    assert payload["lead_id"] == lead_id
    assert payload["contact_name"] == "Jens Hansen"
    assert payload["battery_name"] == "Standard 10 kWh"
    assert payload["test"] is False
    assert headers["X-BessCalc-Delivery"] == payload["delivery_id"]


def test_webhook_failure_does_not_affect_response(isolated_env, monkeypatch):
    _write_cfg(isolated_env["dir"], "demo", WEBHOOK_CFG)

    def explode(*a, **k):
        raise RuntimeError("unexpected")

    monkeypatch.setattr(webhook, "deliver", explode)
    _submit_lead()  # asserts 200 inside


def test_response_returned_before_notification_runs(isolated_env, monkeypatch):
    """The hook only queues a background task; nothing is sent inline."""
    from starlette.background import BackgroundTasks

    from api.lead_notify.dispatch import schedule_lead_notifications

    _write_cfg(isolated_env["dir"], "demo", WEBHOOK_CFG)
    sent = []
    monkeypatch.setattr(webhook, "deliver", lambda *a, **k: sent.append(a))
    tasks = BackgroundTasks()
    lead_id, contact, summary = sample_lead()
    assert schedule_lead_notifications(tasks, "demo", lead_id, contact, summary) is True
    assert sent == [] and len(tasks.tasks) == 1


def test_invalid_config_falls_back_to_legacy(isolated_env, poster, monkeypatch):
    import api.main as main

    legacy_calls = []
    monkeypatch.setattr(main, "send_lead_notification", lambda *a: legacy_calls.append(a))
    _write_cfg(isolated_env["dir"], "demo", "webhook: [not, a, mapping]\n")
    _submit_lead()
    assert len(legacy_calls) == 1 and poster.calls == []


def test_include_contact_false_strips_pii(isolated_env, poster):
    _write_cfg(isolated_env["dir"], "demo", WEBHOOK_CFG + "include_contact: false\n")
    _submit_lead()
    payload = json.loads(poster.calls[0]["body"])
    assert payload["contact_name"] is None and payload["contact_email"] is None
    assert "Jens" not in payload["summary_da"]


# --- webhook retries ------------------------------------------------------------


def _cfg(**kw) -> WebhookConfig:
    return WebhookConfig(url="https://hooks.example.com/x", secret_env="TEST_WEBHOOK_SECRET", **kw)


def _payload():
    lead_id, contact, summary = sample_lead()
    return build_payload("demo", lead_id, contact, summary, test=True)


def test_retries_with_exponential_backoff(isolated_env):
    fake = FakePoster([OSError("conn refused"), 503, 502, 200])
    result = webhook.deliver(_cfg(max_attempts=4, backoff_s=1), _payload(), post=fake,
                             sleep=isolated_env["sleeps"].append)
    assert result.ok and result.attempts == 4 and result.status == 200
    assert isolated_env["sleeps"] == [1, 2, 4]
    # Same delivery id on every attempt.
    ids = {c["headers"]["X-BessCalc-Delivery"] for c in fake.calls}
    assert len(ids) == 1


def test_gives_up_after_max_attempts(isolated_env):
    fake = FakePoster([500, 500, 500])
    result = webhook.deliver(_cfg(max_attempts=3, backoff_s=0.5), _payload(), post=fake,
                             sleep=isolated_env["sleeps"].append)
    assert not result.ok and result.attempts == 3 and result.status == 500
    assert isolated_env["sleeps"] == [0.5, 1.0]


def test_permanent_4xx_not_retried(isolated_env):
    fake = FakePoster([404])
    result = webhook.deliver(_cfg(max_attempts=5), _payload(), post=fake, sleep=isolated_env["sleeps"].append)
    assert not result.ok and result.attempts == 1 and isolated_env["sleeps"] == []


def test_retry_after_honoured(isolated_env):
    fake = FakePoster([(429, {"Retry-After": "7"}), 200])
    result = webhook.deliver(_cfg(), _payload(), post=fake, sleep=isolated_env["sleeps"].append)
    assert result.ok and isolated_env["sleeps"] == [7.0]


def test_timeout_passed_and_timeout_error_retried(isolated_env):
    fake = FakePoster([TimeoutError("timed out"), 204])
    result = webhook.deliver(_cfg(timeout_s=2.5), _payload(), post=fake, sleep=isolated_env["sleeps"].append)
    assert result.ok and all(c["timeout"] == 2.5 for c in fake.calls)


def test_missing_secret_skips_send(isolated_env, monkeypatch):
    monkeypatch.delenv("TEST_WEBHOOK_SECRET")
    fake = FakePoster([200])
    result = webhook.deliver(_cfg(), _payload(), post=fake)
    assert not result.ok and result.attempts == 0 and fake.calls == []


def test_signature_is_hmac_of_timestamp_and_body():
    import hashlib
    import hmac

    body = b'{"a":1}'
    expected = hmac.new(SECRET.encode(), b"1700000000." + body, hashlib.sha256).hexdigest()
    assert webhook.sign(SECRET, 1700000000, body) == "sha256=" + expected
    assert webhook.verify(SECRET, "1700000000", body, "sha256=" + expected, now=1700000100)
    assert not webhook.verify(SECRET, "1700000000", body, "sha256=" + expected, now=1700009999)


def test_post_maps_http_error_to_status(monkeypatch):
    """_post handles HTTPError as a status, not an exception."""
    import io
    import urllib.error

    def fake_urlopen(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 503, "busy", {"Retry-After": "1"}, io.BytesIO())

    monkeypatch.setattr(webhook.urllib.request, "urlopen", fake_urlopen)
    status, headers = webhook._post("https://x.example.com", b"{}", {}, 1.0)
    assert status == 503 and headers["Retry-After"] == "1"


# --- payload schema -------------------------------------------------------------


def test_payload_matches_documented_schema():
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    payload = _payload()
    assert set(schema["required"]) == set(payload)
    jsonschema = pytest.importorskip("jsonschema")
    jsonschema.validate(payload, schema)


def test_payload_is_flat():
    assert all(not isinstance(v, (dict, list)) for v in _payload().values())


# --- email ------------------------------------------------------------------------


EMAIL_CFG = "email:\n  to: ['salg@demoenergi.dk']\n"


def test_email_sent_in_danish_with_smtp_env(isolated_env, monkeypatch):
    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("SMTP_USER", "user")
    monkeypatch.setenv("SMTP_PASSWORD", "pw")
    monkeypatch.setenv("SMTP_FROM", "beregner@example.com")
    _write_cfg(isolated_env["dir"], "demo", EMAIL_CFG)

    lead_id = _submit_lead()

    sent = [m for inst in FakeSMTP.instances for m in inst.sent]
    assert len(sent) == 1
    msg = sent[0]
    assert msg["To"] == "salg@demoenergi.dk"
    assert msg["From"] == "beregner@example.com"
    assert msg["Reply-To"] == "jens@example.dk"
    assert msg["Subject"] == f"Nyt lead fra batteriberegneren (nr. {lead_id})"
    body = msg.get_content()
    for needle in ("Kontaktoplysninger", "Jens Hansen", "Årligt forbrug: 5.500 kWh", "Batteri: Standard 10 kWh",
                   "kr. om året", "Tilbagebetalingstid"):
        assert needle in body
    inst = FakeSMTP.instances[0]
    assert inst.started_tls and inst.logged_in == ("user", "pw") and inst.port == 587


def test_email_falls_back_to_tenant_notify_email(isolated_env, monkeypatch):
    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")
    _write_cfg(isolated_env["dir"], "demo", "email: {}\n")
    _submit_lead()
    sent = [m for inst in FakeSMTP.instances for m in inst.sent]
    assert sent[0]["To"] == "leads@demoenergi.dk"  # from api/tenants/demo.yaml


def test_email_retries_then_succeeds(isolated_env, monkeypatch):
    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")
    FakeSMTP.fail_times = 2
    lead_id, contact, summary = sample_lead()
    result = email_sender.send(["a@example.dk"], lead_id, contact, summary, max_attempts=3, backoff_s=2,
                               sleep=isolated_env["sleeps"].append)
    assert result.ok and result.attempts == 3 and isolated_env["sleeps"] == [2, 4]


def test_email_without_smtp_host_is_skipped(isolated_env):
    lead_id, contact, summary = sample_lead()
    result = email_sender.send(["a@example.dk"], lead_id, contact, summary)
    assert not result.ok and result.attempts == 0 and FakeSMTP.instances == []


def test_email_ssl_mode(isolated_env, monkeypatch):
    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("SMTP_SSL", "1")
    lead_id, contact, summary = sample_lead()
    assert email_sender.send(["a@example.dk"], lead_id, contact, summary).ok
    assert FakeSMTP.instances[0].port == 465 and not FakeSMTP.instances[0].started_tls


def test_both_channels(isolated_env, poster, monkeypatch):
    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")
    _write_cfg(isolated_env["dir"], "demo", WEBHOOK_CFG + EMAIL_CFG)
    lead_id, contact, summary = sample_lead()
    report = notify_new_lead("demo", lead_id, contact, summary)
    assert report.ok and report.webhook.ok and report.email.ok


# --- CLI ----------------------------------------------------------------------------


def test_cli_sends_test_webhook(isolated_env, poster, capsys):
    _write_cfg(isolated_env["dir"], "demo", WEBHOOK_CFG)
    assert cli.main(["test", "--tenant", "demo", "--only", "webhook"]) == 0
    payload = json.loads(poster.calls[0]["body"])
    assert payload["test"] is True
    assert "webhook: OK" in capsys.readouterr().out


def test_cli_dry_run_sends_nothing(isolated_env, poster, capsys, monkeypatch):
    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")
    _write_cfg(isolated_env["dir"], "demo", WEBHOOK_CFG + EMAIL_CFG)
    assert cli.main(["test", "--tenant", "demo", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert poster.calls == [] and FakeSMTP.instances == []
    assert "X-BessCalc-Signature: sha256=" in out and "[TEST] Nyt lead" in out


def test_cli_reports_failure_exit_code(isolated_env, monkeypatch, capsys):
    _write_cfg(isolated_env["dir"], "demo", WEBHOOK_CFG)
    fake = FakePoster([500, 500, 500, 500])
    monkeypatch.setattr(webhook, "_post", fake)
    assert cli.main(["test", "--tenant", "demo"]) == 1
    assert "webhook: FAILED" in capsys.readouterr().out


def test_cli_missing_config(isolated_env, capsys):
    assert cli.main(["test", "--tenant", "demo"]) == 2
