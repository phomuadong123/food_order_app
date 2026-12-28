"""Build concise Zalo messages from recorded lunch adjustment data."""

import logging
from urllib.parse import quote

import frappe
from frappe.utils import get_datetime, get_system_timezone, get_url, getdate
from pytz import timezone


def _vietnam_datetime(value):
    if not value:
        return ""
    try:
        dt = get_datetime(value)
        if dt.tzinfo is None:
            # Frappe's now() stores a naive datetime in the site's system timezone.
            dt = timezone(get_system_timezone()).localize(dt)
        return dt.astimezone(timezone("Asia/Ho_Chi_Minh")).strftime("%H:%M %d/%m/%Y")
    except (AttributeError, TypeError, ValueError, KeyError):
        logging.getLogger(__name__).warning("Cannot convert notification processing time to Vietnam timezone")
        return ""


def build_message_payload(*, event, request, payload, recipient_zalo_user=None):
    rows = frappe.db.sql(
        """
        SELECT r.request_type, r.status, r.source, r.reason, r.processed_at,
               r.rejection_reason, r.session, r.target_zalo_user,
               u.full_name, u.real_name, s.date AS meal_date,
               COALESCE(NULLIF(p.full_name, ''), NULLIF(p.real_name, ''), desk.full_name) AS processor_name
        FROM `tabLunch Adjustment Request` r
        LEFT JOIN `tabZalo User Map` u ON u.name = r.target_zalo_user
        LEFT JOIN `tabLunch Session` s ON s.name = r.session
        LEFT JOIN `tabZalo User Map` p ON p.name = r.processed_zalo_user
        LEFT JOIN `tabUser` desk ON desk.name = r.processed_by
        WHERE r.name = %s
        """,
        (request,), as_dict=True,
    )
    if not rows:
        frappe.throw("Không tìm thấy yêu cầu điều chỉnh để tạo thông báo.")
    row = rows[0]
    data = dict(payload or {})
    person = row.full_name or row.real_name or "Người dùng"
    manager = bool(recipient_zalo_user and recipient_zalo_user != row.target_zalo_user)
    subject = f"của {person}" if manager else "của bạn"
    meal_date = getdate(row.meal_date).strftime("%d/%m/%Y") if row.meal_date else "chưa xác định"
    meal = f"bữa ăn trưa ngày {meal_date}"
    vote_url = f"{get_url().rstrip('/')}/api/method/food_order_app.api.start_vote?session={quote(row.session or '', safe='')}"
    kind = "bổ sung suất ăn" if row.request_type == "Supplement" else "hủy suất ăn sau hạn"
    reason = ""

    if event == "lunch_adjustment_pending_reopened":
        message = f"Yêu cầu {kind} của {person} cho {meal} đã được mở lại, chờ xử lý."
        reason = (data.get("reason") or "").strip()
        link_label = "Chi tiết và duyệt yêu cầu tại:"
    elif event.startswith("lunch_adjustment_pending"):
        message = (f"Có yêu cầu bổ sung suất ăn mới của {person} cho {meal}."
                   if row.request_type == "Supplement"
                   else f"Có yêu cầu hủy suất ăn sau hạn của {person} cho {meal}.")
        link_label = "Chi tiết và duyệt yêu cầu tại:"
    elif event in ("lunch_adjustment_undone", "lunch_adjustment_manager_undone"):
        state = " Yêu cầu đã được mở lại, chờ xử lý." if row.status == "Pending" else ""
        message = f"Thao tác {kind} {subject} cho {meal} đã được hoàn tác.{state}"
        reason = (data.get("reason") or "").strip()
        link_label = "Chi tiết xem tại:"
    elif row.source == "Admin Direct":
        action = "bổ sung suất ăn" if row.request_type == "Supplement" else "hủy suất ăn"
        message = f"Quản trị đã {action} trực tiếp {subject} cho {meal}."
        reason = (row.reason or "").strip()
        link_label = "Chi tiết xem tại:"
    elif row.status in ("Approved", "Rejected"):
        decision = "duyệt" if row.status == "Approved" else "từ chối"
        processor = row.processor_name or "quản trị"
        processed = _vietnam_datetime(row.processed_at)
        at = f" vào lúc {processed}" if processed else " vào thời gian chưa xác định"
        message = f"Yêu cầu {kind} {subject} cho {meal} đã được {processor} {decision}{at}."
        reason = (row.rejection_reason if row.status == "Rejected" else row.reason) or ""
        reason = reason.strip()
        link_label = "Chi tiết xem tại:"
    else:
        message = f"Yêu cầu {kind} {subject} cho {meal} không còn hiệu lực."
        link_label = "Chi tiết xem tại:"

    parts = [message]
    if reason:
        parts.append(f"Lý do: {reason}" + ("" if reason.endswith((".", "!", "?", "…")) else "."))
    parts.append(f"{link_label}\n{vote_url}")
    data["message"] = "\n\n".join(parts)
    return data
