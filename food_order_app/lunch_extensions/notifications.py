"""Local-only notification outbox.

No real Zalo API is invoked from the extension.  The stored outbox record is a
testable hand-off point for a future, separately approved delivery service.
"""

import json

import frappe
from frappe.utils import now

from food_order_app.lunch_extensions.feature_flags import require_lunch_extensions_enabled


def enqueue_mock_notification(
    *,
    event,
    request,
    payload,
    recipient_zalo_user=None,
    recipient_role=None,
    dedupe_key=None,
):
    """Persist a deduplicated local outbox event; never deliver externally.

    A role target is resolved later from server-side roles/identity mappings,
    not from a client-provided Zalo ID. This lets pending user requests notify
    the kitchen role without hard-coding any personal recipient.
    """

    require_lunch_extensions_enabled()

    if bool(recipient_zalo_user) == bool(recipient_role):
        frappe.throw("Mock notification must target exactly one Zalo user or server-side role.")

    recipient_type = "Zalo User" if recipient_zalo_user else "Role"
    recipient_value = recipient_zalo_user or recipient_role
    dedupe_key = dedupe_key or f"{request}:{event}:{recipient_type}:{recipient_value}"
    existing = frappe.db.get_value(
        "Lunch Adjustment Notification", {"dedupe_key": dedupe_key}, "name"
    )
    if existing:
        return frappe.get_doc("Lunch Adjustment Notification", existing)

    document = frappe.get_doc(
        {
            "doctype": "Lunch Adjustment Notification",
            "event": event,
            "adjustment_request": request,
            "recipient_type": recipient_type,
            "recipient_zalo_user": recipient_zalo_user,
            "recipient_role": recipient_role,
            "dedupe_key": dedupe_key,
            "payload": json.dumps(payload, ensure_ascii=False, sort_keys=True),
            "status": "Mocked",
            "created_at": now(),
        }
    )
    try:
        document.insert(ignore_permissions=True)
        return document
    except (frappe.DuplicateEntryError, frappe.UniqueValidationError):
        existing = frappe.db.get_value(
            "Lunch Adjustment Notification", {"dedupe_key": dedupe_key}, "name", for_update=True
        )
        if existing:
            return frappe.get_doc("Lunch Adjustment Notification", existing)
        raise


def enqueue_kitchen_manager_notification(*, event, request, payload):
    """Queue a role-targeted event without hard-coding a Zalo recipient."""

    return enqueue_mock_notification(
        event=event,
        request=request,
        recipient_role="Lunch Management",
        payload=payload,
    )
