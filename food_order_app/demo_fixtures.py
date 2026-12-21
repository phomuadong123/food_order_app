"""Synthetic records for the local walk-through."""

from datetime import timedelta
from urllib.parse import urlencode

import frappe
from frappe.utils import get_datetime, now_datetime

from food_order_app import api
from food_order_app.conference import access
from food_order_app.conference.demo import DEMO_IDENTITIES, _ensure

PEOPLE = (
    ("nhung", "Nguyễn Thu Nhung", "User", "Phòng Tổng hợp"),
    ("lam", "Trần Hoàng Lâm", "User", "Phòng Hành chính"),
    ("ha", "Lê Minh Hà", "Quản trị bếp", "Nhà ăn Văn phòng"),
)
SESSION_NAMES = {"open": "Bữa trưa Văn phòng", "single": "Bữa trưa tổ phục vụ", "closed": "Bữa trưa công tác tuần"}


def synthetic_daily_participant_ids():
    return tuple(f"vptutq-tn-com-{key}" for key, _, role, _ in PEOPLE if role == "User")


def prepare_daily():
    instant = now_datetime()
    users = {}
    for key, title, role, unit in PEOPLE:
        zalo_id = f"vptutq-tn-com-{key}"
        user = _ensure(access.MAP, {"zalo_id": zalo_id}, zalo_id=zalo_id, full_name=title,
                       real_name=title, is_active=1, department=unit, roles=role)
        users[key] = user
        _ensure("Lunch Wallet", {"zalo_user": user.name}, zalo_user=user.name, real_name=title,
                full_name_zalo=title, balance=0)
        _ensure("Transaction", {"zalo_user": user.name, "type": "Deposit", "description": "Số dư đầu kỳ"},
                zalo_user=user.name, type="Deposit", amount=300000, description="Số dư đầu kỳ")
    meals = []
    for title, price in (("Cơm gà kho gừng", 30000), ("Cơm cá sốt cà chua", 32000), ("Cơm đậu phụ sốt nấm", 27000)):
        meal = _ensure("Lunch Menu Item", {"item_name": title}, item_name=title, price=price, active=1)
        meals.append(meal.name)
    sessions = {}
    for key, title, menu in (
        ("open", SESSION_NAMES["open"], meals),
        ("single", SESSION_NAMES["single"], meals[:1]),
        ("closed", SESSION_NAMES["closed"], meals),
    ):
        session = _ensure("Lunch Session", {"session_name": title}, session_name=title, date=instant.date(),
                          start_date=instant - timedelta(days=1), end_date=instant + timedelta(days=21),
                          status="Open", menu_items=[dict(menu_item=item) for item in menu])
        sessions[key] = session
        if key in ("open", "closed"):
            user = users["lam"]
            if not frappe.db.exists("Lunch Order", {"session": session.name, "zalo_user": user.name}):
                result = api.vote(session.name, menu[0], user.zalo_id)
                if not result.get("success"):
                    frappe.throw("Không tạo được lượt đăng ký mẫu.")
        if key == "closed":
            session.db_set({"end_date": instant - timedelta(hours=1), "status": "Closed"})
    return users, sessions


def daily_grants(data):
    users, sessions = data
    for person, session, title, group, audience in (
        ("nhung", "open", "Bữa trưa đang mở · Chưa đăng ký", "A. Đăng ký cơm hằng ngày", "daily"),
        ("lam", "open", "Bữa trưa đang mở · Đã đăng ký", "A. Đăng ký cơm hằng ngày", "daily-second"),
        ("nhung", "single", "Đăng ký phiên một món", "A. Đăng ký cơm hằng ngày", "daily"),
        ("nhung", "closed", "Phiên đã đóng · Yêu cầu bổ sung", "B. Điều chỉnh đăng ký", "daily"),
        ("lam", "closed", "Phiên đã đóng · Yêu cầu hủy", "B. Điều chỉnh đăng ký", "daily-second"),
        ("ha", "closed", "Theo dõi phiên đã đóng", "D. Quản trị bếp", "kitchen"),
    ):
        user = users[person]
        session_id = sessions[session].name
        yield dict(scope="daily", user=user.name, role=user.roles, account=user.real_name,
                   session=session_id, audience=audience, title=title, group=group,
                   target="/vote?" + urlencode({"session": session_id}))


def manager_daily_grants(entries):
    allowed_sessions = {entry["session"] for entry in entries if entry.get("scope") == "daily"}
    rows = frappe.get_all("Lunch Session", filters={"session_name": ["in", [
        SESSION_NAMES["open"], SESSION_NAMES["closed"],
    ]]}, fields=["name", "session_name", "status", "start_date", "end_date"])
    sessions = {row.session_name: row for row in rows if row.name in allowed_sessions}
    opened = sessions.get(SESSION_NAMES["open"])
    closed = sessions.get(SESSION_NAMES["closed"])
    now = now_datetime()
    if (not opened or not closed or opened.status != "Open" or closed.status != "Closed"
            or not opened.start_date or not opened.end_date
            or not get_datetime(opened.start_date) <= now < get_datetime(opened.end_date)):
        frappe.throw("Phiên thử đang mở hoặc đã đóng không còn đúng trạng thái. Kiểm tra trước khi cấp link.")
    for identity, role, audience, group, cases in (
        ("vptutq-tn-com-ha", "Quản trị bếp", "kitchen", "D. Quản trị bếp", (opened,)),
        (DEMO_IDENTITIES["admin"], "Admin", "office", "E. Quản trị", (opened, closed)),
    ):
        user = access.profile(frappe.db.get_value(access.MAP, {"zalo_id": identity}, "name"))
        if not access.eligible(user) or access.role(user) != role or not any(
                entry.get("user") == user.name and entry.get("audience") == audience for entry in entries):
            frappe.throw("Không tìm thấy tài khoản trình diễn đúng vai trò.")
        for row in cases:
            title = "Phiên đang mở" if row.name == opened.name else "Phiên đã đóng"
            yield dict(scope="daily", user=user.name, role=role,
                       account=access.name_of(user), session=row.name, audience=audience,
                       title=f"{title} · {role}", group=group,
                       target="/vote?" + urlencode({"session": row.name}))
        yield dict(scope="daily", user=user.name, role=role,
                   account=access.name_of(user), session=closed.name, audience=audience,
                   title=f"Thống kê tháng của phiên mẫu · {role}", group=group,
                   target="/lunch_extension_statistics?" + urlencode(
                       {"session": closed.name}))
