"""Provision one private, disposable, local QA flow without customer demo data."""

import json
import secrets
from datetime import timedelta
from urllib.parse import urlencode

import frappe
from frappe.utils import get_datetime, now_datetime

from food_order_app import demo_access
from food_order_app.conference import access
from food_order_app.conference.demo import DEMO_IDENTITIES, _ensure


def prepare():
    if (not demo_access.enabled() or frappe.session.user != "Administrator"
            or getattr(frappe.local, "request", None)):
        demo_access._deny()
    registry = demo_access.get_registry()
    now = now_datetime()
    if not registry or get_datetime(registry["expires"]) <= now:
        demo_access._deny()
    if any(item.get("qa_only") and get_datetime(item["qa_until"]) > now
           for item in registry["grants"].values()):
        frappe.throw("Đã có bộ kiểm thử còn hạn. Không tạo trùng.")
    office = access.profile(frappe.db.get_value(access.MAP, {"zalo_id": DEMO_IDENTITIES["admin"]}, "name"))
    if (not access.eligible(office) or access.role(office) != "Admin"
            or not any(item.get("user") == office.name and item["audience"] == "office"
                       for item in registry["grants"].values())):
        demo_access._deny()

    case = secrets.token_hex(4)
    until = min(now + timedelta(hours=2), get_datetime(registry["expires"]))
    label = f"Kiểm thử nội bộ ({case})"
    zalo_id = f"vptutq-qa-wallet-{case}"
    user = _ensure(access.MAP, {"zalo_id": zalo_id}, zalo_id=zalo_id, is_active=1,
                   roles="User", full_name=label, real_name=label, department="Dữ liệu kiểm thử")
    _ensure("Lunch Wallet", {"zalo_user": user.name}, zalo_user=user.name, full_name_zalo=label,
            real_name=label, balance=0)
    _ensure("Transaction", {"zalo_user": user.name, "type": "Deposit", "description": label},
            zalo_user=user.name, type="Deposit", amount=120000, description=label)
    meal = _ensure("Lunch Menu Item", {"item_name": label}, item_name=label, price=30000, active=1)
    day = _ensure("Lunch Session", {"session_name": label}, session_name=label, date=now.date(),
                  start_date=now - timedelta(minutes=5), end_date=until, status="Open",
                  menu_items=[dict(menu_item=meal.name)])
    scope = dict(audience=f"qa-{case}", qa_only=True, qa_until=str(until), qa_wallet_user=user.name)
    entries = (
        dict(scope, scope="daily", user=user.name, role="User", account=label,
             session=day.name, title="QA đặt cơm và hủy",
             target="/vote?" + urlencode({"session": day.name})),
        dict(scope, scope="payment", user=user.name, role="User", account=label, session=None,
             target="/nap-tien-trai-nghiem", title="QA ví và yêu cầu nạp tiền"),
        dict(scope, scope="payment", user=office.name, role="Admin", account="Quản trị kiểm thử",
             session=None, approve=True, target="/nap-tien-trai-nghiem", title="QA xử lý yêu cầu nạp tiền"),
    )
    links = []
    for entry in entries:
        slot = secrets.token_hex(8)
        registry["grants"][slot] = entry
        links.append(dict(title=entry["title"], url=demo_access.entry_url(registry, slot)))
    frappe.db.set_default(demo_access.KEY, json.dumps(registry, ensure_ascii=False))
    return dict(expires=str(until), links=links)
