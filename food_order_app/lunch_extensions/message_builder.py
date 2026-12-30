"""Vietnamese daily-meal notices. All inputs are persisted server-side facts."""

import re
from zoneinfo import ZoneInfo

from frappe.utils import get_datetime, get_system_timezone, getdate
from food_order_app import person_names


def _when(value):
    if not value:
        return ""
    try:
        dt = get_datetime(value)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=ZoneInfo(get_system_timezone()))
        return dt.astimezone(ZoneInfo("Asia/Ho_Chi_Minh")).strftime(" vào lúc %H:%M ngày %d/%m/%Y")
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
        return ""


def display_date(value):
    if value:
        try:
            return getdate(value).strftime("%d/%m/%Y")
        except (ValueError, TypeError, AttributeError, OverflowError):
            pass
    return ""


def _meal_label(session_name, date):
    # Lunch Session has a display name, not a separate meal-type field.
    name = (session_name or "").casefold()
    period = re.search(r"\b(sáng|trưa|chiều|tối|khuya)\b", name)
    label = "bữa ăn " + period.group(1) if period else (session_name or "").strip() or "buổi ăn"
    day = display_date(date)
    return label + (" ngày " + day if day else "")


def render_message(row, *, event, recipient, vote_url, undo=None):
    person=person_names.value({"real_name":row.requester_real_name,"full_name":row.requester_name})
    subject = "của bạn" if recipient == row.target_zalo_user else "của " + person
    meal = _meal_label(row.session_name, row.meal_date)
    add = row.request_type == "Supplement"
    kind = "bổ sung suất ăn" if add else "hủy suất ăn sau hạn"
    direct = "bổ sung suất ăn" if add else "hủy suất ăn"
    label = "Chi tiết xem tại:"
    reason = ""
    if undo:
        if row.source == "Admin Direct":
            original = direct + " trực tiếp"
        else:
            decision = "duyệt" if undo.original_status == "Approved" else "từ chối"
            original = decision + " yêu cầu " + kind
        actor = " Người thực hiện: " + undo.actor_name if undo.actor_name else ""
        time = _when(undo.created_at)
        message = f"Đã hoàn tác thao tác {original} {subject} cho {meal}."
        if actor:
            message += actor + time + "."
        elif time:
            message += " Thời điểm hoàn tác:" + time.removeprefix(" vào lúc") + "."
        if row.status == "Pending":
            message += " Yêu cầu đã được mở lại, chờ xử lý."
        if event == "lunch_adjustment_pending_reopened":
            label = "Chi tiết và duyệt yêu cầu tại:"
        reason = undo.reason
    elif event.startswith("lunch_adjustment_pending"):
        new = "bổ sung suất ăn mới" if add else kind
        message = f"Có yêu cầu {new} của {person} cho {meal}."
        label = "Chi tiết và duyệt yêu cầu tại:"
    elif row.source == "Admin Direct":
        processor = row.processor_name or person_names.UNKNOWN_ACTOR
        message = f"{processor} đã {direct} trực tiếp {subject} cho {meal}{_when(row.processed_at)}."
        reason = row.reason
    elif row.status in ("Approved", "Rejected"):
        decision = "duyệt" if row.status == "Approved" else "từ chối"
        processor = row.processor_name or person_names.UNKNOWN_ACTOR
        message = f"Yêu cầu {kind} {subject} cho {meal} đã được {processor} {decision}{_when(row.processed_at)}."
        reason = row.rejection_reason if row.status == "Rejected" else row.reason
    else:
        message = f"Yêu cầu {kind} {subject} cho {meal} không còn hiệu lực."
    parts = [message]
    if reason and reason.strip():
        reason = reason.strip()
        parts.append(f"Lý do: {reason}" + ("" if reason.endswith((".", "!", "?", "…")) else "."))
    parts.append(label + "\n" + vote_url)
    return "\n\n".join(parts)
