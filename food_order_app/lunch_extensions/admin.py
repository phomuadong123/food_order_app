"""Read-only lookup APIs used by the new administrator extension page.

The functions here deliberately remain read-only.  The direct-adjustment
workflows have their own mutation boundary in ``requests.py``; the manager UI
uses these lookups only to make an informed, explicit selection before it
submits that isolated workflow.
"""

import unicodedata

import frappe
from frappe.utils import cint, getdate

from food_order_app.lunch_extensions.feature_flags import require_lunch_extensions_enabled
from food_order_app.lunch_extensions.orders import session_is_closed_or_expired
from food_order_app.lunch_extensions.permissions import require_lunch_manager
from food_order_app.lunch_extensions.references import (
    issue_reference,
    resolve_reference,
    resolve_session_reference,
)


PAGE_SIZES = (10, 20, 50, 100, 200, 500)


def _normalise_search(value):
    """Compare Vietnamese names with or without accents on the server.

    Browser-side filtering would expose a partial, stale list and would make
    the default manager picker dependent on whatever happens to be loaded.
    Normalising here keeps the result authoritative while preserving the
    existing database collation for the normal fast path.
    """

    value = unicodedata.normalize("NFD", str(value or "").casefold())
    return "".join(char for char in value if unicodedata.category(char) != "Mn").replace("đ", "d")


def _page_arguments(page, page_size, total_records):
    page_size = cint(page_size) or 20
    if page_size not in PAGE_SIZES:
        frappe.throw("Kích thước trang không hợp lệ.")
    total_pages = max(1, (total_records + page_size - 1) // page_size)
    page = max(1, min(cint(page) or 1, total_pages))
    start = (page - 1) * page_size
    return page, page_size, total_pages, start


def _page_result(rows, page, page_size):
    current, size, total_pages, start = _page_arguments(page, page_size, len(rows))
    return {
        "data": rows[start:start + size],
        "pagination": {
            "page": current,
            "page_size": size,
            "total_records": len(rows),
            "total_pages": total_pages,
            "has_previous": current > 1,
            "has_next": current < total_pages,
        },
    }


@frappe.whitelist(allow_guest=True)
def admin_get_sessions(order_date=None):
    require_lunch_extensions_enabled()
    manager = require_lunch_manager()
    filters = {"status": ["in", ["Open", "Closed"]]}
    if order_date:
        filters["date"] = getdate(order_date)
    rows = frappe.get_all(
        "Lunch Session",
        filters=filters,
        fields=["name", "session_name", "date", "status", "start_date", "end_date"],
        order_by="date desc, start_date asc, creation asc",
        limit_page_length=100,
    )
    return [
        {
            "session_ref": issue_reference("session", row.name, manager),
            "session_name": row.session_name or "Buổi ăn",
            "date": str(row.date or ""),
            "status": row.status or "",
            "start_date": str(row.start_date or ""),
            "end_date": str(row.end_date or ""),
        }
        for row in rows
    ]


@frappe.whitelist(allow_guest=True)
def admin_get_session_menu_items(session):
    require_lunch_extensions_enabled()
    manager = require_lunch_manager()
    session = resolve_session_reference(session, manager)
    if not frappe.db.exists("Lunch Session", session):
        frappe.throw("Không tìm thấy buổi ăn.")
    rows = frappe.db.sql(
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
    return [
        {
            "menu_ref": issue_reference("menu", row.name, manager, session=session),
            "item_name": row.item_name or "Suất ăn",
            "price": row.price,
        }
        for row in rows
    ]


@frappe.whitelist(allow_guest=True)
def admin_get_session_context(session):
    """Return presentation-only context for a manager direct-action dialog."""

    require_lunch_extensions_enabled()
    manager = require_lunch_manager()
    if not session:
        frappe.throw("Thiếu buổi ăn.")
    session = resolve_session_reference(session, manager)
    row = frappe.db.get_value(
        "Lunch Session",
        session,
        ["name", "session_name", "date", "status", "end_date"],
        as_dict=True,
    )
    if not row:
        frappe.throw("Không tìm thấy buổi ăn.")
    return {
        "session_name": row.session_name or "Buổi ăn",
        "meal_date": str(row.date or ""),
        "status": row.status or "",
        "end_date": str(row.end_date or ""),
        "is_closed_or_expired": session_is_closed_or_expired(row),
    }


@frappe.whitelist(allow_guest=True)
def admin_search_users(search_text=None, page=1, page_size=20):
    """List eligible users, including the empty-search default manager list.

    The browser never receives an unbounded list merely to filter it locally.
    Accent-insensitive matching is done before the selected backend page is
    returned.  Only active maps are eligible for a financial extension action.
    """

    require_lunch_extensions_enabled()
    manager = require_lunch_manager()
    search_text = (search_text or "").strip()
    rows = frappe.db.sql(
        """
        SELECT zum.name, zum.full_name, zum.real_name, zum.department
        FROM `tabZalo User Map` zum
        WHERE zum.is_active = 1
        ORDER BY zum.full_name ASC, zum.real_name ASC, zum.name ASC
        """,
        as_dict=True,
    )
    needle = _normalise_search(search_text)
    if needle:
        rows = [
            row
            for row in rows
            if needle in _normalise_search(" ".join(
                str(row.get(field) or "")
                for field in ("full_name", "real_name", "department")
            ))
        ]
    return _page_result([
        {
            "user_ref": issue_reference("user", row.name, manager),
            "full_name": row.full_name or "",
            "real_name": row.real_name or "",
            "department": row.department or "",
        }
        for row in rows
    ], page, page_size)


@frappe.whitelist(allow_guest=True)
def admin_get_active_orders(session, user_ref):
    require_lunch_extensions_enabled()
    manager = require_lunch_manager()
    session = resolve_session_reference(session, manager)
    zalo_user = resolve_reference(user_ref, "user", manager)
    if not frappe.db.exists("Zalo User Map", zalo_user):
        frappe.throw("Thiếu buổi ăn hoặc người dùng.")
    rows = frappe.db.sql(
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
    return [
        {
            "order_ref": issue_reference("order", row.name, manager, session=session),
            "item_name": row.item_name or "Suất ăn",
            "created_at": str(row.created_at or ""),
            "pay_amount": row.pay_amount,
        }
        for row in rows
    ]


@frappe.whitelist(allow_guest=True)
def admin_list_active_orders(session, search_text=None, page=1, page_size=20):
    """Return the current session's eligible active orders for direct cancel.

    This is intentionally separate from ``admin_get_active_orders`` because
    the existing per-user helper is still useful to older extension callers.
    The UI may show all eligible orders immediately, but the mutation keeps
    its established same-user contract and validates every selected order.
    """

    require_lunch_extensions_enabled()
    manager = require_lunch_manager()
    session = resolve_session_reference(session, manager)
    if not frappe.db.exists("Lunch Session", session):
        frappe.throw("Không tìm thấy buổi ăn.")
    rows = frappe.db.sql(
        """
        SELECT
            lo.name, lo.zalo_user, mi.item_name, lo.created_at,
            session.date AS meal_date, session.session_name,
            zum.full_name, zum.real_name, zum.department,
            pay.amount AS pay_amount
        FROM `tabLunch Order` lo
        INNER JOIN `tabLunch Session` session ON session.name = lo.session
        LEFT JOIN `tabLunch Menu Item` mi ON mi.name = lo.menu_item
        LEFT JOIN `tabZalo User Map` zum ON zum.name = lo.zalo_user
        LEFT JOIN (
            SELECT reference, zalo_user, MIN(amount) AS amount
            FROM `tabTransaction`
            WHERE type = 'Pay'
            GROUP BY reference, zalo_user
        ) pay ON pay.reference = lo.name AND pay.zalo_user = lo.zalo_user
        WHERE lo.session = %s AND lo.is_active = 1
        ORDER BY lo.created_at ASC, lo.name ASC
        """,
        (session,),
        as_dict=True,
    )
    needle = _normalise_search(search_text)
    if needle:
        rows = [
            row
            for row in rows
            if needle in _normalise_search(" ".join(
                str(row.get(field) or "")
                for field in ("full_name", "real_name", "department", "item_name", "session_name")
            ))
        ]
    return _page_result([
        {
            "order_ref": issue_reference("order", row.name, manager, session=session),
            "user_ref": issue_reference("user", row.zalo_user, manager),
            "full_name": row.full_name or "",
            "real_name": row.real_name or "",
            "department": row.department or "",
            "item_name": row.item_name or "Suất ăn",
            "created_at": str(row.created_at or ""),
            "meal_date": str(row.meal_date or ""),
            "session_name": row.session_name or "",
            "pay_amount": row.pay_amount,
        }
        for row in rows
    ], page, page_size)
