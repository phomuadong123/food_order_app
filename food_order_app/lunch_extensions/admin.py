"""Read-only lookup APIs used by the new administrator extension page."""

import frappe
from frappe.utils import getdate

from food_order_app.lunch_extensions.feature_flags import require_lunch_extensions_enabled
from food_order_app.lunch_extensions.permissions import require_lunch_manager


@frappe.whitelist()
def admin_get_sessions(order_date=None):
    require_lunch_extensions_enabled()
    require_lunch_manager()
    filters = {"status": ["in", ["Open", "Closed"]]}
    if order_date:
        filters["date"] = getdate(order_date)
    return frappe.get_all(
        "Lunch Session",
        filters=filters,
        fields=["name", "session_name", "date", "status", "start_date", "end_date"],
        order_by="date desc, start_date asc, creation asc",
        limit_page_length=100,
    )


@frappe.whitelist()
def admin_get_session_menu_items(session):
    require_lunch_extensions_enabled()
    require_lunch_manager()
    if not session or not frappe.db.exists("Lunch Session", session):
        frappe.throw("Không tìm thấy buổi ăn.")
    return frappe.db.sql(
        """
        SELECT mi.name, mi.item_name, mi.price
        FROM `tabLunch Session Menu` sm
        INNER JOIN `tabLunch Menu Item` mi ON mi.name = sm.menu_item
        WHERE sm.parent = %s
        ORDER BY mi.item_name ASC, mi.name ASC
        """,
        (session,),
        as_dict=True,
    )


@frappe.whitelist()
def admin_search_users(search_text=None):
    require_lunch_extensions_enabled()
    require_lunch_manager()
    search_text = (search_text or "").strip()
    where_clause = ""
    params = []
    if search_text:
        value = f"%{search_text}%"
        where_clause = """
            WHERE zum.full_name LIKE %s
               OR zum.real_name LIKE %s
               OR zum.zalo_id LIKE %s
               OR zum.department LIKE %s
        """
        params = [value, value, value, value]
    return frappe.db.sql(
        f"""
        SELECT zum.name, zum.full_name, zum.real_name, zum.department, zum.is_active,
               wallet.balance AS wallet_balance
        FROM `tabZalo User Map` zum
        LEFT JOIN `tabLunch Wallet` wallet ON wallet.zalo_user = zum.name
        {where_clause}
        ORDER BY zum.full_name ASC, zum.real_name ASC, zum.name ASC
        LIMIT 50
        """,
        tuple(params),
        as_dict=True,
    )


@frappe.whitelist()
def admin_get_active_orders(session, zalo_user):
    require_lunch_extensions_enabled()
    require_lunch_manager()
    if not session or not zalo_user:
        frappe.throw("Thiếu buổi ăn hoặc người dùng.")
    return frappe.db.sql(
        """
        SELECT lo.name, lo.menu_item, mi.item_name, lo.created_at,
               pay.name AS pay_transaction, pay.amount AS pay_amount
        FROM `tabLunch Order` lo
        LEFT JOIN `tabLunch Menu Item` mi ON mi.name = lo.menu_item
        LEFT JOIN `tabTransaction` pay
          ON pay.reference = lo.name
         AND pay.zalo_user = lo.zalo_user
         AND pay.type = 'Pay'
        WHERE lo.session = %s AND lo.zalo_user = %s AND lo.is_active = 1
        ORDER BY lo.created_at ASC, lo.name ASC, pay.creation ASC
        """,
        (session, zalo_user),
        as_dict=True,
    )
