"""Persist adjustment notifications and deliver them after commit."""

import json
from urllib.parse import quote

import frappe
from frappe.utils import format_datetime, get_url, getdate, now

from food_order_app.lunch_extensions.feature_flags import require_lunch_extensions_enabled
from food_order_app.payment import send_zalo_message


def _transport_mode():
    """Return the explicitly configured delivery mode.

    QA/localhost is permanently mock-only. A separately configured extension
    transport is enabled only after the site owner opts in with
    ``lunch_extensions_notification_transport = \"zalo\"``. A
    missing/unknown value remains safely mocked.
    """

    from food_order_app.release_policy import isolated_demo, production_origin, strict_web_enabled

    if isolated_demo() or (strict_web_enabled() and not production_origin()):
        return "mock"
    mode = str(frappe.conf.get("lunch_extensions_notification_transport") or "mock").strip().lower()
    return "zalo" if mode == "zalo" else "mock"


def _request_context(request):
    """Read all message fields from server records, never caller payload."""

    rows = frappe.db.sql(
        """
        SELECT request.name, request.request_type, request.status, request.quantity,
               request.reason, request.requested_at, request.processed_at,
               request.rejection_reason, request.operation_result, request.session,
               requester.full_name AS requester_name, requester.real_name AS requester_real_name,
               session.date AS meal_date,
               COALESCE(
                   NULLIF(processor_zalo.full_name, ''),
                   NULLIF(processor_zalo.real_name, ''),
                   CASE WHEN request.processed_by != 'Guest'
                        THEN NULLIF(processor.full_name, '') END
               ) AS processor_name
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
    """Mirror the legacy payment notification's deep-link pattern safely."""

    return f"{get_url().rstrip('/')}/api/method/food_order_app.api.start_vote?session={quote(session or '')}"


def _request_label(request_type):
    return "bổ sung suất ăn" if request_type == "Supplement" else "hủy suất ăn"


def _status_label(status):
    return {"Pending": "Chờ duyệt", "Approved": "Đã duyệt", "Rejected": "Đã từ chối"}.get(status, status)


def _display_meal_date(value):
    """Format an extension meal day without changing its database value."""

    if not value:
        return ""
    try:
        return getdate(value).strftime("%d/%m/%Y")
    except (TypeError, ValueError):
        return str(value)


def _message_payload(*, event, request, payload):
    """Build readable Vietnamese message content from the authoritative request."""

    context = _request_context(request)
    data = dict(payload or {})
    requester = context.requester_real_name or context.requester_name or "Người dùng"
    meal_date = _display_meal_date(context.meal_date)
    action = _request_label(context.request_type)
    vote_url = _vote_url(context.session)
    requested_at = format_datetime(context.requested_at, "dd/MM/yyyy HH:mm") if context.requested_at else ""
    processed_at = format_datetime(context.processed_at, "dd/MM/yyyy HH:mm") if context.processed_at else ""

    lines = []
    if event in ("lunch_adjustment_undone", "lunch_adjustment_pending_reopened"):
        delta = data.get("wallet_delta", 0)
        lines = [
            f"Đã hoàn tác xử lý {action}.",
            f"Ngày ăn: {meal_date}",
            f"Số suất: {context.quantity or 0}",
        ]
        if delta:
            lines.append(f"{'Hoàn vào ví' if delta > 0 else 'Trừ ví'}: {abs(delta):,.0f} VNĐ")
        if context.status == "Pending":
            lines.append("Trạng thái: Chờ duyệt")
        lines.extend([f"Lý do: {data['reason']}", f"Mở Vote: {vote_url}"])
    elif event.startswith("lunch_adjustment_pending"):
        lines = [
            f"Yêu cầu {action} mới.",
            f"Người yêu cầu: {requester}",
            f"Ngày ăn: {meal_date}",
            f"Số suất: {context.quantity or 0}",
        ]
        if context.request_type == "Cancellation" and context.reason:
            lines.append(f"Lý do: {context.reason}")
        if requested_at:
            lines.append(f"Thời gian yêu cầu: {requested_at}")
        lines.append(f"Mở Vote để xử lý: {vote_url}")
    elif context.status == "Approved":
        lines = [
            f"Yêu cầu {action} của bạn đã được duyệt.",
            f"Ngày ăn: {meal_date}",
            f"Số suất xử lý: {context.quantity or 0}",
        ]
        if context.processor_name:
            lines.append(f"Người xử lý: {context.processor_name}")
        if processed_at:
            lines.append(f"Thời gian xử lý: {processed_at}")
        lines.append(f"Xem lại trên Vote: {vote_url}")
    elif context.status == "Rejected":
        lines = [
            f"Yêu cầu {action} của bạn đã bị từ chối.",
            f"Ngày ăn: {meal_date}",
            f"Số suất yêu cầu: {context.quantity or 0}",
        ]
        if context.rejection_reason:
            lines.append(f"Lý do từ chối: {context.rejection_reason}")
        if context.processor_name:
            lines.append(f"Người xử lý: {context.processor_name}")
        if processed_at:
            lines.append(f"Thời gian xử lý: {processed_at}")
        lines.append(f"Xem lại trên Vote: {vote_url}")

    data.update(
        {
            "request": context.name,
            "session": context.session,
            "request_type": context.request_type,
            "request_status": context.status,
            "requester_name": requester,
            "meal_date": meal_date,
            "quantity": int(context.quantity or 0),
            "requested_at": str(context.requested_at or ""),
            "processed_at": str(context.processed_at or ""),
            "processor_name": context.processor_name or "",
            "rejection_reason": context.rejection_reason or "",
            "vote_url": vote_url,
            "message": "\n".join(lines),
        }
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

    payload = _message_payload(event=event, request=request, payload=payload)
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
        SELECT map.zalo_id
        FROM `tabZalo User Map` map
        WHERE map.name = %s AND map.is_active = 1
        """,
        (notification.recipient_zalo_user,),
        as_dict=True,
    )
    if not rows or not rows[0].zalo_id:
        return None
    if notification.event.startswith("lunch_adjustment_pending"):
        if notification.recipient_zalo_user not in active_manager_recipients():
            return None
    return rows[0].zalo_id


def deliver_outbox_notification(notification):
    """Deliver through the existing Zalo OA sender after commit."""

    try:
        document = frappe.get_doc("Lunch Adjustment Notification", notification)
        if document.status != "Queued" or _transport_mode() != "zalo":
            return {"delivered": False, "reason": "not queued for Zalo"}
        recipient_zalo_id = _recipient_is_deliverable(document)
        payload = json.loads(document.payload or "{}")
        if not recipient_zalo_id or not payload.get("message"):
            document.db_set("status", "Failed", update_modified=False)
            return {"delivered": False, "reason": "recipient unavailable"}

        result = send_zalo_message(recipient_zalo_id, payload["message"], timeout=15)
        delivered = isinstance(result, dict) and (
            result.get("error") in (0, "0") or result.get("success") is True
        )
        document.db_set("status", "Delivered" if delivered else "Failed", update_modified=False)
        return {"delivered": delivered}
    except Exception:
        frappe.log_error(frappe.get_traceback(), "Lunch extension Zalo notification delivery")
        try:
            frappe.db.set_value("Lunch Adjustment Notification", notification, "status", "Failed", update_modified=False)
        except Exception:
            pass
        return {"delivered": False, "reason": "transport error"}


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


def enqueue_kitchen_manager_notification(*, event, request, payload, dedupe_prefix=None):
    """Create one mocked message per currently eligible manager.

    This intentionally models the recipient-selection discipline of the legacy
    payment flow without inheriting its URL-role authorization or sending a
    real Zalo message in QA.
    """

    return [
        enqueue_mock_notification(
            event=event,
            request=request,
            recipient_zalo_user=recipient,
            payload=payload,
            dedupe_key=f"{dedupe_prefix or request}:{event}:Zalo User:{recipient}",
        )
        for recipient in active_manager_recipients()
    ]
