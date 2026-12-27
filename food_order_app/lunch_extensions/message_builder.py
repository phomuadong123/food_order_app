"""Build Zalo messages from recorded lunch adjustment data."""

import json
from urllib.parse import quote

import frappe
from frappe.utils import format_datetime, get_url, getdate


def build_message_payload(*, event, request, payload, recipient_zalo_user=None):
    rows = frappe.db.sql(
        """
        SELECT r.request_type, r.status, r.source, r.quantity, r.reason,
               r.requested_at, r.processed_at, r.rejection_reason, r.operation_result,
               r.session, r.target_zalo_user, u.full_name, u.real_name, u.department,
               s.date AS meal_date, s.session_name,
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
    manager = bool(recipient_zalo_user and recipient_zalo_user != row.target_zalo_user)
    person = row.full_name or row.real_name or "Người dùng"
    kind = "bổ sung" if row.request_type == "Supplement" else "hủy"
    is_undo = event in ("lunch_adjustment_undone", "lunch_adjustment_manager_undone")
    is_pending = event.startswith("lunch_adjustment_pending")
    lines = ["BẾP ĂN VNPT TUYÊN QUANG"]
    if is_undo:
        lines.append(f"Đã hoàn tác thao tác {kind} suất ăn.")
    elif event == "lunch_adjustment_pending_reopened":
        lines.append(f"Yêu cầu {kind} suất ăn đã được mở lại, chờ xử lý.")
    elif is_pending:
        lines.append(f"Có yêu cầu {kind} suất ăn mới.")
    elif row.status == "Approved":
        action = "điều chỉnh trực tiếp" if row.source == "Admin Direct" else "yêu cầu"
        lines.append(f"{action.capitalize()} {kind} suất ăn đã được duyệt.")
    elif row.status == "Rejected":
        lines.append(f"Yêu cầu {kind} suất ăn đã bị từ chối.")
    else:
        lines.append(f"Yêu cầu {kind} suất ăn không còn hiệu lực.")
    if manager or is_pending:
        lines.append(f"Người dùng: {person}")
        if row.department:
            lines.append(f"Phòng ban: {row.department}")
    lines.extend([
        f"Ngày ăn: {getdate(row.meal_date).strftime('%d/%m/%Y') if row.meal_date else '—'}",
        f"Phiên ăn: {row.session_name or 'Buổi ăn'}",
        f"Số suất: {int(row.quantity or 0)}",
    ])
    if is_undo:
        original = data.get("original_status")
        if original in ("Approved", "Rejected"):
            lines.append("Quyết định ban đầu: " + ("Đã duyệt" if original == "Approved" else "Đã từ chối"))
        if data.get("servings_delta"):
            lines.append(f"Thay đổi số suất: {int(data['servings_delta']):+d}")
        delta = data.get("wallet_delta") or 0
        if delta:
            lines.append(f"{'Hoàn vào ví' if delta > 0 else 'Trừ ví'}: {abs(delta):,.0f} VNĐ")
        lines.append("Trạng thái: Chờ duyệt" if row.status == "Pending" else "Trạng thái: Đã hoàn tác")
        if data.get("reason"):
            lines.append(f"Lý do hoàn tác: {data['reason']}")
    elif is_pending:
        if event == "lunch_adjustment_pending_reopened" and data.get("reason"):
            lines.append(f"Lý do hoàn tác: {data['reason']}")
        if row.reason:
            lines.append(f"Nội dung yêu cầu: {row.reason}")
        if row.requested_at:
            lines.append(f"Thời gian yêu cầu: {format_datetime(row.requested_at, 'dd/MM/yyyy HH:mm')}")
    else:
        lines.append("Trạng thái: " + ("Đã duyệt" if row.status == "Approved" else "Đã từ chối" if row.status == "Rejected" else "Không còn hiệu lực"))
        if row.status == "Approved":
            try:
                result = json.loads(row.operation_result or "{}") if isinstance(row.operation_result, str) else (row.operation_result or {})
            except (TypeError, ValueError):
                result = {}
            transactions = result.get("transactions") or []
            if transactions:
                entries = frappe.get_all("Transaction", filters={"name": ["in", transactions], "zalo_user": row.target_zalo_user}, fields=["amount"], limit_page_length=0)
                if len(entries) == len(transactions):
                    amount = sum(float(entry.amount or 0) for entry in entries)
                    lines.append(f"{'Hoàn vào ví' if amount > 0 else 'Đã trừ ví'}: {abs(amount):,.0f} VNĐ")
        if row.rejection_reason:
            lines.append(f"Lý do từ chối: {row.rejection_reason}")
        if row.processor_name:
            lines.append(f"Người xử lý: {row.processor_name}")
        if row.processed_at:
            lines.append(f"Thời gian xử lý: {format_datetime(row.processed_at, 'dd/MM/yyyy HH:mm')}")
    lines.append(f"Mở Vote: {get_url().rstrip('/')}/api/method/food_order_app.api.start_vote?session={quote(row.session or '')}")
    data["message"] = "\n".join(lines)
    return data
