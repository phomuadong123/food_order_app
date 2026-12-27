"""Persist adjustment notifications and deliver them after commit."""

import json

import frappe
from frappe.utils import now

from food_order_app.lunch_extensions.feature_flags import require_lunch_extensions_enabled
from food_order_app.lunch_extensions.message_builder import build_message_payload
from food_order_app.lunch_extensions.zalo_sender import DeliveryRejected, DeliveryUnknown, send_zalo_message


def _transport_mode():
    """Return the explicitly configured delivery mode.

    Sites ending in .localhost are mock-only. A separately configured extension
    transport is enabled only after the site owner opts in with
    ``lunch_extensions_notification_transport = \"zalo\"``. A
    missing/unknown value remains safely mocked.
    """

    site = (getattr(frappe.local, "site", "") or "").lower()
    if site.endswith(".localhost"):
        return "mock"
    mode = str(frappe.conf.get("lunch_extensions_notification_transport") or "mock").strip().lower()
    return "zalo" if mode == "zalo" else "mock"


def enqueue_mock_notification(
    *,
    event,
    request,
    payload,
    recipient_zalo_user=None,
    recipient_role=None,
    dedupe_key=None,
):
    """Persist a deduplicated outbox event, scheduling delivery after commit.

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

    payload = build_message_payload(event=event, request=request, payload=payload, recipient_zalo_user=recipient_zalo_user)
    mode = _transport_mode()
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
            "status": "Queued" if mode == "zalo" else "Mocked",
            "created_at": now(),
        }
    )
    try:
        document.insert(ignore_permissions=True)
        if mode == "zalo":
            # Delivery is deliberately asynchronous and after commit: a
            # network problem cannot roll back or repeat Order/Pay/Refund.
            frappe.enqueue(
                "food_order_app.lunch_extensions.notifications.deliver_outbox_notification",
                queue="short",
                enqueue_after_commit=True,
                notification=document.name,
            )
        return document
    except (frappe.DuplicateEntryError, frappe.UniqueValidationError):
        existing = frappe.db.get_value(
            "Lunch Adjustment Notification", {"dedupe_key": dedupe_key}, "name", for_update=True
        )
        if existing:
            return frappe.get_doc("Lunch Adjustment Notification", existing)
        raise


def _recipient_is_deliverable(notification):
    """Re-check recipient eligibility immediately before external delivery."""

    rows = frappe.db.sql(
        """
        SELECT map.zalo_id, map.roles
        FROM `tabZalo User Map` map
        WHERE map.name = %s AND map.is_active = 1
        FOR UPDATE
        """,
        (notification.recipient_zalo_user,),
        as_dict=True,
    )
    if not rows or not (rows[0].zalo_id or "").strip():
        return None
    if notification.event.startswith(("lunch_adjustment_pending", "lunch_adjustment_manager_")):
        if (rows[0].roles or "").strip() not in {"Admin", "Quản trị bếp"}:
            return None
    return rows[0].zalo_id.strip()


def deliver_outbox_notification(notification):
    """Claim once, then deliver outside the committed business transaction.

    A durable claim uses the existing Failed state: if a worker dies after
    sending, another worker must not blindly retry an ambiguous outcome.
    """
    rows = frappe.db.sql(
        "SELECT status FROM `tabLunch Adjustment Notification` WHERE name = %s FOR UPDATE",
        (notification,), as_dict=True,
    )
    if not rows or rows[0].status != "Queued" or _transport_mode() != "zalo":
        return {"delivered": False, "reason": "not queued for Zalo"}
    document = frappe.get_doc("Lunch Adjustment Notification", notification)
    try:
        payload = json.loads(document.payload or "{}")
        recipient = _recipient_is_deliverable(document)
        if not recipient or not payload.get("message"):
            payload["delivery"] = {"outcome": "rejected", "reason": "recipient or message unavailable"}
            frappe.db.set_value("Lunch Adjustment Notification", notification,
                                {"status": "Failed", "payload": json.dumps(payload, ensure_ascii=False)}, update_modified=False)
            frappe.db.commit()
            return {"delivered": False, "reason": "recipient unavailable"}
        payload["delivery"] = {"outcome": "unknown", "reason": "delivery started"}
        frappe.db.set_value("Lunch Adjustment Notification", notification,
                            {"status": "Failed", "payload": json.dumps(payload, ensure_ascii=False)}, update_modified=False)
        frappe.db.commit()
    except Exception:
        frappe.db.rollback()
        frappe.log_error(title="Lunch extension Zalo notification delivery", message="Could not claim notification before sending.")
        return {"delivered": False, "reason": "claim failed"}

    try:
        send_zalo_message(recipient, payload["message"], timeout=15)
        outcome, reason, status = "confirmed", "provider confirmed", "Delivered"
    except DeliveryRejected as exc:
        outcome, reason, status = "rejected", str(exc), "Failed"
    except DeliveryUnknown as exc:
        outcome, reason, status = "unknown", str(exc), "Failed"
    except Exception:
        outcome, reason, status = "unknown", "unexpected transport error", "Failed"
    payload["delivery"] = {"outcome": outcome, "reason": reason}
    frappe.db.set_value("Lunch Adjustment Notification", notification,
                        {"status": status, "payload": json.dumps(payload, ensure_ascii=False)}, update_modified=False)
    if outcome != "confirmed":
        frappe.log_error(title="Lunch extension Zalo notification delivery", message=f"Delivery outcome: {outcome}; {reason}")
    return {"delivered": outcome == "confirmed", "outcome": outcome}


def _active_manager_recipients():
    """Return active Admin/Kitchen recipients from the authoritative map role."""

    rows = frappe.db.sql(
        """
        SELECT map.name AS zalo_user
        FROM `tabZalo User Map` map
        WHERE map.is_active = 1
          AND map.roles IN ('Admin', 'Quản trị bếp')
          AND NULLIF(TRIM(map.zalo_id), '') IS NOT NULL
        ORDER BY map.name ASC
        """,
        as_dict=True,
    )
    return [row.zalo_user for row in rows]


def enqueue_kitchen_manager_notification(*, event, request, payload, dedupe_prefix=None, exclude_recipient=None):
    """Create one outbox message per currently eligible manager.

    Delivery follows the configured transport; eligibility is checked again
    before sending.
    """

    return [
        enqueue_mock_notification(
            event=event,
            request=request,
            recipient_zalo_user=recipient,
            payload=payload,
            dedupe_key=f"{dedupe_prefix or request}:{event}:Zalo User:{recipient}",
        )
        for recipient in _active_manager_recipients()
        if recipient != exclude_recipient
    ]
