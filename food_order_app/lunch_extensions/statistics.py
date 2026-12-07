"""Read-only summaries based exclusively on active Lunch Orders."""

import calendar
from datetime import date

import frappe
from frappe.utils import cint, getdate

from food_order_app.lunch_extensions.feature_flags import require_lunch_extensions_enabled
from food_order_app.lunch_extensions.permissions import require_lunch_manager


def _session_summary(session):
    if not session or not frappe.db.exists("Lunch Session", session):
        frappe.throw("Không tìm thấy buổi ăn.")

    per_user = frappe.db.sql(
        """
        SELECT lo.zalo_user, COUNT(*) AS servings
        FROM `tabLunch Order` lo
        WHERE lo.session = %s AND lo.is_active = 1
        GROUP BY lo.zalo_user
        """,
        (session,),
        as_dict=True,
    )
    menu_totals = frappe.db.sql(
        """
        SELECT lo.menu_item, COUNT(*) AS servings
        FROM `tabLunch Order` lo
        WHERE lo.session = %s AND lo.is_active = 1
        GROUP BY lo.menu_item
        ORDER BY lo.menu_item ASC
        """,
        (session,),
        as_dict=True,
    )
    return {
        "session": session,
        "total_servings": sum(cint(row.servings) for row in per_user),
        "distinct_users": len(per_user),
        "one_serving_users": sum(1 for row in per_user if cint(row.servings) == 1),
        "two_or_more_serving_users": sum(1 for row in per_user if cint(row.servings) >= 2),
        # These are stable document IDs, not display names.  No personal data is
        # returned in this guest-safe aggregate endpoint.
        "menu_groups": [
            {"menu_item": row.menu_item, "servings": cint(row.servings)} for row in menu_totals
        ],
    }


@frappe.whitelist(allow_guest=True)
def get_session_summary(session):
    """Return only aggregate, active-order statistics for a single session."""

    require_lunch_extensions_enabled()
    return {"success": True, "data": _session_summary(session)}


@frappe.whitelist()
def admin_get_session_summary(session):
    require_lunch_extensions_enabled()
    require_lunch_manager()
    return {"success": True, "data": _session_summary(session)}


def _month_bounds(month):
    value = (month or "").strip()
    try:
        year, month_number = [int(part) for part in value.split("-", 1)]
        if not 1 <= month_number <= 12:
            raise ValueError
        first = date(year, month_number, 1)
    except (TypeError, ValueError):
        frappe.throw("Tháng phải có định dạng YYYY-MM.")
    last = date(year, month_number, calendar.monthrange(year, month_number)[1])
    return first, last


@frappe.whitelist()
def admin_get_monthly_statistics(month):
    """Admin-only monthly report by meal date, never order creation timestamp."""

    require_lunch_extensions_enabled()
    require_lunch_manager()
    start_date, end_date = _month_bounds(month)

    # User counts are grouped by meal date, so a user appearing in two sessions
    # on one day is counted once.  Serving totals remain the sum of every active
    # order for the day.
    daily_servings = frappe.db.sql(
        """
        SELECT
            ls.date AS meal_date,
            COUNT(lo.name) AS total_servings,
            COUNT(DISTINCT lo.zalo_user) AS distinct_users
        FROM `tabLunch Session` ls
        LEFT JOIN `tabLunch Order` lo ON lo.session = ls.name AND lo.is_active = 1
        WHERE ls.date BETWEEN %s AND %s
        GROUP BY ls.date
        ORDER BY ls.date ASC
        """,
        (start_date, end_date),
        as_dict=True,
    )
    user_counts = frappe.db.sql(
        """
        SELECT meal_date,
            SUM(CASE WHEN servings = 1 THEN 1 ELSE 0 END) AS one_serving_users,
            SUM(CASE WHEN servings >= 2 THEN 1 ELSE 0 END) AS two_or_more_serving_users
        FROM (
            SELECT ls.date AS meal_date, lo.zalo_user, COUNT(*) AS servings
            FROM `tabLunch Session` ls
            INNER JOIN `tabLunch Order` lo ON lo.session = ls.name AND lo.is_active = 1
            WHERE ls.date BETWEEN %s AND %s
            GROUP BY ls.date, lo.zalo_user
        ) grouped_users
        GROUP BY meal_date
        ORDER BY meal_date ASC
        """,
        (start_date, end_date),
        as_dict=True,
    )
    user_counts_by_date = {str(row.meal_date): row for row in user_counts}
    daily = []
    for row in daily_servings:
        counts = user_counts_by_date.get(str(row.meal_date), {})
        daily.append(
            {
                "meal_date": str(row.meal_date),
                "total_servings": cint(row.total_servings),
                "distinct_users": cint(row.distinct_users),
                "one_serving_users": cint(counts.get("one_serving_users", 0)),
                "two_or_more_serving_users": cint(counts.get("two_or_more_serving_users", 0)),
            }
        )

    details = frappe.db.sql(
        """
        SELECT
            ls.date AS meal_date,
            lo.zalo_user,
            zum.full_name,
            zum.real_name,
            COUNT(lo.name) AS servings,
            GROUP_CONCAT(DISTINCT lo.session ORDER BY lo.session SEPARATOR ',') AS sessions
        FROM `tabLunch Session` ls
        INNER JOIN `tabLunch Order` lo ON lo.session = ls.name AND lo.is_active = 1
        LEFT JOIN `tabZalo User Map` zum ON zum.name = lo.zalo_user
        WHERE ls.date BETWEEN %s AND %s
        GROUP BY ls.date, lo.zalo_user, zum.full_name, zum.real_name
        ORDER BY ls.date ASC, zum.full_name ASC, lo.zalo_user ASC
        """,
        (start_date, end_date),
        as_dict=True,
    )
    return {
        "success": True,
        "month": month,
        "daily": daily,
        "details": [
            {
                "meal_date": str(row.meal_date),
                "zalo_user": row.zalo_user,
                "full_name": row.full_name,
                "real_name": row.real_name,
                "servings": cint(row.servings),
                "sessions": row.sessions.split(",") if row.sessions else [],
            }
            for row in details
        ],
    }
