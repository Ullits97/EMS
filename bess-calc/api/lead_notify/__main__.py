"""Send a test lead notification for a tenant.

Run from the bess-calc directory:

    PYTHONPATH=engine/src python -m api.lead_notify test --tenant demo
    PYTHONPATH=engine/src python -m api.lead_notify test --tenant demo --dry-run
    PYTHONPATH=engine/src python -m api.lead_notify test --tenant demo --only webhook

The test lead is fictitious and the payload carries "test": true. Exit code
is 0 when every attempted channel succeeded, 1 otherwise, 2 on bad config.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time

from .config import NotifyConfigError, config_path, email_recipients, load_notify_config
from .dispatch import notify_new_lead
from .email_sender import SmtpSettings, build_message
from .payload import build_payload, sample_lead
from .webhook import build_headers, encode_body


def _dry_run(tenant_id: str, cfg, channels: tuple[str, ...]) -> int:
    lead_id, contact, summary = sample_lead()
    if cfg.webhook is not None and "webhook" in channels:
        payload = build_payload(
            tenant_id, lead_id, contact, summary, include_contact=cfg.include_contact, test=True
        )
        body = encode_body(payload)
        secret = cfg.webhook.secret()
        print(f"== Webhook (POST {cfg.webhook.url})")
        if secret:
            headers = build_headers(payload, body, secret, int(time.time()))
            for key, value in headers.items():
                print(f"{key}: {value}")
        else:
            print(f"!! {cfg.webhook.secret_env} is not set — a real send would be skipped")
        print()
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        print()
    if cfg.email is not None and "email" in channels:
        settings = SmtpSettings.from_env()
        sender = settings.sender if settings else "noreply@bess-calc.local"
        recipients = email_recipients(tenant_id, cfg)
        print("== Email" + ("" if settings else " (!! SMTP_HOST is not set — a real send would be skipped)"))
        if not recipients:
            print("!! no recipients (set email.to or leads.notify_email)")
        else:
            print(build_message(sender, recipients, lead_id, contact, summary, test=True).as_string())
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m api.lead_notify", description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    test = sub.add_parser("test", help="send a test notification with a fictitious lead")
    test.add_argument("--tenant", required=True, help="tenant id (api/notify_config/<tenant>.yaml)")
    test.add_argument("--only", choices=["webhook", "email"], help="limit to one channel")
    test.add_argument("--dry-run", action="store_true", help="print payload/email instead of sending")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    channels = (args.only,) if args.only else ("webhook", "email")

    try:
        cfg = load_notify_config(args.tenant)
    except NotifyConfigError as exc:
        print(f"Invalid config: {exc}", file=sys.stderr)
        return 2
    if cfg is None:
        print(
            f"No (enabled) lead-notification config for tenant {args.tenant!r} "
            f"(expected {config_path(args.tenant)})",
            file=sys.stderr,
        )
        return 2

    if args.dry_run:
        return _dry_run(args.tenant, cfg, channels)

    lead_id, contact, summary = sample_lead()
    report = notify_new_lead(args.tenant, lead_id, contact, summary, cfg=cfg, test=True, channels=channels)
    if report.webhook is not None:
        r = report.webhook
        print(f"webhook: {'OK' if r.ok else 'FAILED'} (attempts={r.attempts}, status={r.status}"
              + (f", error={r.error}" if r.error else "") + ")")
    if report.email is not None:
        r = report.email
        print(f"email: {'OK' if r.ok else 'FAILED'} (attempts={r.attempts}"
              + (f", error={r.error}" if r.error else "") + ")")
    for err in report.errors:
        print(f"error: {err}", file=sys.stderr)
    if report.webhook is None and report.email is None and not report.errors:
        print("Nothing to send for the selected channel(s).", file=sys.stderr)
        return 1
    return 0 if report.ok else 1


if __name__ == "__main__":
    sys.exit(main())
