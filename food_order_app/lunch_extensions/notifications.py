"""Persist adjustment notifications and deliver them after commit."""

import json
import os
from urllib.parse import quote, urlsplit

import frappe
from food_order_app import person_names
from frappe.utils import now

from food_order_app.lunch_extensions.feature_flags import require_lunch_extensions_enabled
from food_order_app.lunch_extensions.message_builder import display_date, render_message
from food_order_app.lunch_extensions.zalo_sender import DeliveryRejected, DeliveryUnknown, send_zalo_message
from food_order_app.release_policy import production_origin


def _transport_mode():
    """Return the explicitly configured delivery mode.

    QA/localhost is permanently mock-only. A separately configured extension
    transport is enabled only after the site owner opts in with
    ``lunch_extensions_notification_transport = \"zalo\"``. A
    missing/unknown value remains safely mocked.
    """

    from food_order_app.release_policy import isolated_demo

    origin = production_origin()
    host = (urlsplit(origin).hostname or "").lower().rstrip(".") if origin else ""
    local_scope = (
        any(frappe.conf.get(key) for key in ("vptutq_local_acceptance_enabled", "vptutq_production_staging", "vptutq_disposable_test_scope", "vptutq_qa_site"))
        or getattr(getattr(frappe, "flags", None), "in_test", False)
        or any(os.environ.get(key, "") not in ("", "0") for key in
               ("VPTUTQ_COMBINED_TEST_SCOPE", "VPTUTQ_TEST_SCOPE", "VPTUTQ_QA_SCOPE"))
    )
    from food_order_app import secure_oa
    secure = secure_oa.required(frappe.conf)
    if local_scope or isolated_demo() or not host or host.endswith((".localhost", ".local", ".test", ".example", ".invalid", ".internal")):
        return "held" if secure else "mock"
    mode = str(frappe.conf.get("lunch_extensions_notification_transport") or "mock").strip().lower()
    return "zalo" if mode == "zalo" else "held" if secure else "mock"


def _request_context(request):
    """Read all message fields from server records, never caller payload."""

    rows = frappe.db.sql(
        f"""
        SELECT request.name, request.request_type, request.status, request.quantity,
               request.reason, request.requested_at, request.processed_at,
               request.rejection_reason, request.source, request.session, request.target_zalo_user,
               requester.full_name AS requester_name, requester.real_name AS requester_real_name,
               session.date AS meal_date, session.session_name,
               CASE WHEN request.processed_at IS NULL THEN NULL ELSE {person_names.sql_actor("processor_zalo","processor","request.processed_zalo_user")} END AS processor_name
        FROM `tabLunch Adjustment Request` request
        LEFT JOIN `tabZalo User Map` requester ON requester.name = request.target_zalo_user
        LEFT JOIN `tabLunch Session` session ON session.name = request.session
        LEFT JOIN `tabUser` processor ON processor.name = request.processed_by
        LEFT JOIN `tabZalo User Map` processor_zalo ON processor_zalo.name = request.processed_zalo_user
        WHERE request.name = %s
        """,
        (request,),
        as_dict=True,
    )
    if not rows:
        frappe.throw("Không tìm thấy yêu cầu điều chỉnh để tạo thông báo.")
    return rows[0]


def _vote_url(session):
    """Use only the configured VPTUTQ OAuth origin; mock rows may carry a relative URL."""
    return (production_origin() or "") + "/api/method/food_order_app.api.start_vote?session=" + quote(session or "", safe="")


def _undo_context(name, request):
    rows = frappe.db.sql(
        f"""SELECT u.original_status, u.reason, u.creation AS created_at,
                  {person_names.sql_display("m",unknown=person_names.UNKNOWN_ACTOR)} AS actor_name
             FROM `tabLunch Adjustment Undo` u
             LEFT JOIN `tabZalo User Map` m ON m.name = u.actor_zalo_user
            WHERE u.name = %s AND u.adjustment_request = %s""",
        (name, request), as_dict=True,
    )
    if not rows:
        frappe.throw("Không tìm thấy thông tin hoàn tác cho yêu cầu này.")
    return rows[0]


def _message_payload(*, event, request, payload, recipient_zalo_user):
    context = _request_context(request)
    data = dict(payload or {})
    vote_url = _vote_url(context.session)
    undo = _undo_context(data.get("undo"), request) if event in {
        "lunch_adjustment_undone", "lunch_adjustment_manager_undone", "lunch_adjustment_pending_reopened"
    } else None
    data.update(
        request=context.name, session=context.session, request_type=context.request_type,
        request_status=context.status, requester_name=person_names.value({"real_name":context.requester_real_name,"full_name":context.requester_name}),
        quantity=int(context.quantity or 0), meal_date=display_date(context.meal_date),
        requested_at=str(context.requested_at or ""), processed_at=str(context.processed_at or ""),
        processor_name=context.processor_name or "", rejection_reason=context.rejection_reason or "",
        vote_url=vote_url, daily_notice_version=1,
        message=render_message(context, event=event, recipient=recipient_zalo_user, vote_url=vote_url, undo=undo),
    )
    return data


def enqueue_mock_notification(
    *,
    event,
    request,
    payload,
    recipient_zalo_user=None,
    recipient_role=None,
    dedupe_key=None,
):
    """Persist one deduplicated daily event. External delivery is after commit only.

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

    payload = _message_payload(event=event, request=request, payload=payload, recipient_zalo_user=recipient_zalo_user)
    mode = _transport_mode()
    if mode == "held":
        payload["delivery"] = {"outcome":"held","reason":"provider_unconfigured","attempted":False,"verified_delivery":False}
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
            "status": "Queued" if mode == "zalo" else "Failed" if mode == "held" else "Mocked",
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
          AND NOT EXISTS (
              SELECT 1 FROM `tabZalo User Map` other_map
               WHERE other_map.is_active = 1 AND other_map.name != map.name
                 AND TRIM(other_map.zalo_id) = TRIM(map.zalo_id)
          )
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
        if payload.get("daily_notice_version") != 1:
            return {"delivered": False, "reason": "historical notice: manual review"}
        recipient = _recipient_is_deliverable(document)
        if not recipient or not payload.get("session") or not payload.get("message") or payload.get("vote_url") != _vote_url(payload["session"]):
            payload["delivery"] = {"outcome": "rejected", "reason": "recipient, message or origin unavailable", "attempted": False}
            frappe.db.set_value("Lunch Adjustment Notification", notification,
                                {"status": "Failed", "payload": json.dumps(payload, ensure_ascii=False)}, update_modified=False)
            frappe.db.commit()
            return {"delivered": False, "reason": "recipient unavailable"}
        payload["delivery"] = {"outcome": "unknown", "reason": "worker claimed notice", "claimed_at": str(now())}
        frappe.db.set_value("Lunch Adjustment Notification", notification,
                            {"status": "Failed", "payload": json.dumps(payload, ensure_ascii=False)}, update_modified=False)
        frappe.db.commit()
    except Exception:
        frappe.db.rollback()
        frappe.log_error(title="Lunch extension Zalo notification delivery", message="Could not claim notification before sending.")
        return {"delivered": False, "reason": "claim failed"}

    verified = False
    try:
        def current_recipient():
            if _transport_mode() == "zalo" and _vote_url(payload["session"]) == payload["vote_url"]:
                return _recipient_is_deliverable(document)
            return None

        response = send_zalo_message(recipient, payload["message"], timeout=15,
                                     profile_name=document.recipient_zalo_user, current_recipient=current_recipient)
        from food_order_app import secure_oa
        secure = secure_oa.required(frappe.conf)
        if secure:
            verified = response.get("verified") is True and response.get("state") == "verified"
            outcome, reason = response["state"], response["reason"]
            active_accepted = response.get("transport")=="zalo-v2-government-active-text" and outcome=="acknowledged"
            status = "Delivered" if verified else "Accepted" if active_accepted else "Failed"
            payload["delivery"].update(response)
        else:
            # Historical enum Delivered means OA accepted submission, not receipt.
            verified = False
            outcome, reason, status = "oa_accepted", "provider accepted submission; receipt not verified", "Delivered"
            receipt = response.get("data")
            if isinstance(receipt, dict) and isinstance(receipt.get("message_id"), str):
                payload["delivery"]["provider_message_id"] = receipt["message_id"]
    except DeliveryRejected as exc:
        outcome, reason, status = "rejected", str(exc), "Failed"
    except DeliveryUnknown as exc:
        outcome, reason, status = "unknown", str(exc), "Failed"
    except Exception:
        outcome, reason, status = "unknown", "unexpected transport error", "Failed"
    payload["delivery"].update(outcome=outcome, reason=reason, verified_delivery=verified, finished_at=str(now()))
    frappe.db.set_value("Lunch Adjustment Notification", notification,
                        {"status": status, "payload": json.dumps(payload, ensure_ascii=False)}, update_modified=False)
    if outcome not in ("oa_accepted","verified") and not (status=="Accepted" and outcome=="acknowledged"):
        frappe.log_error(title="Lunch extension Zalo notification delivery", message=f"Delivery outcome: {outcome}; {reason}")
    return {"accepted": outcome in ("oa_accepted","acknowledged","verified"), "delivered": verified, "outcome": outcome}


def active_manager_recipients():
    """Return active Admin/Kitchen recipients from the authoritative map role."""

    rows = frappe.db.sql(
        """
        SELECT map.name AS zalo_user
        FROM `tabZalo User Map` map
        WHERE map.is_active = 1
          AND map.roles IN ('Admin', 'Quản trị bếp')
        ORDER BY map.name ASC
        """,
        as_dict=True,
    )
    return [row.zalo_user for row in rows]


def _daily_manager_recipients():
    """Return active Admin/Kitchen recipients from the authoritative map role."""

    rows = frappe.db.sql(
        """
        SELECT map.name AS zalo_user
        FROM `tabZalo User Map` map
        WHERE map.is_active = 1
          AND TRIM(map.roles) IN ('Admin', 'Quản trị bếp')
          AND NULLIF(TRIM(map.zalo_id), '') IS NOT NULL
        ORDER BY map.name ASC
        """,
        as_dict=True,
    )
    return [row.zalo_user for row in rows]


def enqueue_kitchen_manager_notification(*, event, request, payload, dedupe_prefix=None, exclude_recipients=()):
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
        for recipient in _daily_manager_recipients()
        if recipient not in exclude_recipients
    ]
