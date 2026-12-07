"""Opt-in lead notifications (signed webhook and/or Danish email).

Off unless `api/notify_config/<tenant_id>.yaml` exists. See PAYLOAD.md and the
"Optional: Lead notifications" section of bess-calc/README.md.
"""

from .dispatch import notify_new_lead, schedule_lead_notifications

__all__ = ["notify_new_lead", "schedule_lead_notifications"]
