"""Read-only summaries based exclusively on active Lunch Orders."""

import calendar
import json
from datetime import date

import frappe
from food_order_app import person_names
from frappe.utils import cint, getdate, now_datetime

from food_order_app.lunch_extensions.feature_flags import require_lunch_extensions_enabled
from food_order_app.lunch_extensions.permissions import require_lunch_manager


def _session_is_closed_or_expired(session_doc):
    return session_doc.status != "Open" or bool(session_doc.end_date and now_datetime() >= session_doc.end_date)


def _after_cutoff_adjustments(session_doc):
    """Count successful adjustment servings once from immutable request results."""

    if not _session_is_closed_or_expired(session_doc):
        return None
    rows = frappe.db.sql(
        """
        SELECT source, request_type, quantity, processed_at, operation_result
        FROM `tabLunch Adjustment Request` request
        WHERE session = %s AND status = 'Approved'
          AND NOT EXISTS (
              SELECT 1 FROM `tabLunch Adjustment Undo` reversal
              WHERE request.source = 'Admin Direct' AND reversal.adjustment_request = request.name
          )
        """,
        (session_doc.name,),
        as_dict=True,
    )
    supplement = 0
    cancellation = 0
    for row in rows:
        try:
            result = json.loads(row.operation_result or "{}")
        except (TypeError, ValueError):
            result = {}
        # New records persist their timing at the financial transition.  The
        # narrow fallback keeps existing QA/legacy extension records readable
        # without inventing a financial record or counting Pending/Rejected.
        after_cutoff = result.get("after_cutoff")
        if after_cutoff is None:
            after_cutoff = (
                row.source == "User Request"
                or row.request_type == "Cancellation"
                or bool(session_doc.end_date and row.processed_at and row.processed_at >= session_doc.end_date)
            )
        if not after_cutoff:
            continue
        if row.request_type == "Supplement":
            supplement += cint(result.get("quantity") or row.quantity)
        elif row.request_type == "Cancellation":
            cancellation += len(result.get("orders") or []) or cint(row.quantity)
    return {
        "after_cutoff_supplement_servings": supplement,
        "after_cutoff_cancellation_servings": cancellation,
    }


def _session_summary(session):
    if not session or not frappe.db.exists("Lunch Session", session):
        frappe.throw("Không tìm thấy buổi ăn.")
    session_doc = frappe.get_doc("Lunch Session", session)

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
    result = {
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
    adjustments = _after_cutoff_adjustments(session_doc)
    result["show_after_cutoff_adjustments"] = bool(adjustments is not None)
    if adjustments:
        result.update(adjustments)
    return result


@frappe.whitelist(allow_guest=True)
def get_session_summary(session):
    """Return only aggregate, active-order statistics for a single session."""

    require_lunch_extensions_enabled()
    return {"success": True, "data": _session_summary(session)}


@frappe.whitelist(allow_guest=True)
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


def _legacy_admin_get_monthly_statistics(month):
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
    users_by_map = {}
    for row in details:
        key = row.zalo_user
        entry = users_by_map.setdefault(
            key,
            {
                "full_name": row.full_name or row.real_name or "Không rõ",**person_names.fields(row),
                "daily_servings": {},
                "total_servings": 0,
            },
        )
        meal_date = str(row.meal_date)
        servings = cint(row.servings)
        entry["daily_servings"][meal_date] = servings
        entry["total_servings"] += servings

    adjustment_rows = frappe.db.sql(
        f"""
        SELECT request.source, request.request_type, request.quantity, request.reason,
               request.processed_at, request.operation_result,
               session.date AS meal_date, session.session_name, session.end_date,
               target.full_name,target.real_name,
               {person_names.sql_actor("processor_zalo","processor","request.processed_zalo_user")} AS processor_name,
               {person_names.sql_actor_source("processor_zalo","processor","request.processed_zalo_user")} AS processor_name_source
        FROM `tabLunch Adjustment Request` request
        INNER JOIN `tabLunch Session` session ON session.name = request.session
        LEFT JOIN `tabZalo User Map` target ON target.name = request.target_zalo_user
        LEFT JOIN `tabUser` processor ON processor.name = request.processed_by
        LEFT JOIN `tabZalo User Map` processor_zalo ON processor_zalo.name=request.processed_zalo_user
        WHERE session.date BETWEEN %s AND %s
          AND request.status = 'Approved'
        ORDER BY session.date ASC, request.processed_at ASC, request.name ASC
        """,
        (start_date, end_date),
        as_dict=True,
    )
    adjustments = []
    adjustment_totals = {"supplement_servings": 0, "cancellation_servings": 0}
    for row in adjustment_rows:
        try:
            operation = json.loads(row.operation_result or "{}")
        except (TypeError, ValueError):
            operation = {}
        after_cutoff = operation.get("after_cutoff")
        if after_cutoff is None:
            after_cutoff = (
                row.source == "User Request"
                or row.request_type == "Cancellation"
                or bool(row.end_date and row.processed_at and row.processed_at >= row.end_date)
            )
        if not after_cutoff:
            continue
        servings = cint(operation.get("quantity") or row.quantity)
        if row.request_type == "Cancellation":
            servings = len(operation.get("orders") or []) or servings
            adjustment_totals["cancellation_servings"] += servings
        else:
            adjustment_totals["supplement_servings"] += servings
        adjustments.append(
            {
                "meal_date": str(row.meal_date),
                "session_name": row.session_name or "",
                "full_name": row.full_name or row.real_name or "Không rõ",**person_names.fields(row),
                "adjustment_type": "Bổ sung" if row.request_type == "Supplement" else "Hủy",
                "servings": servings,
                "method": "Duyệt yêu cầu" if row.source == "User Request" else "Quản trị thực hiện trực tiếp",
                "processor_name": row.processor_name or person_names.UNKNOWN_ACTOR,
                "processor_name_source":person_names.get(row,"processor_name_source","unknown"),
                "processed_at": str(row.processed_at or ""),
                "reason": row.reason or "",
            }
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
                "real_name": row.real_name,**person_names.fields(row),
                "servings": cint(row.servings),
                "sessions": row.sessions.split(",") if row.sessions else [],
            }
            for row in details
        ],
        "users": sorted(users_by_map.values(), key=lambda row: row["display_name"].casefold()),
        "monthly_total_servings": sum(cint(row["total_servings"]) for row in users_by_map.values()),
        "adjustments": adjustments,
        "adjustment_totals": adjustment_totals,
    }


@frappe.whitelist(allow_guest=True)
def admin_get_monthly_statistics(
    month=None,
    year=None,
    page=None,
    page_size=None,
    adjustment_page=None,
    adjustment_page_size=None,
):
    """Manager-only monthly report, always grouped by the meal date.

    ``month=YYYY-MM`` remains supported for existing callers.  The dedicated
    report page sends separate ``month`` and ``year`` controls.
    """

    require_lunch_extensions_enabled()
    require_lunch_manager()
    from food_order_app.lunch_extensions.monthly_statistics import get_monthly_statistics

    presentation = getattr(frappe.flags, "vptutq_presentation", None)
    report_scope = {}
    if presentation:
        if presentation.get("scope") != "daily" or not presentation.get("session"):
            frappe.throw("Không có phiên mẫu để thống kê.", frappe.PermissionError)
        report_scope["session_scope"] = presentation["session"]

    return get_monthly_statistics(
        month=month,
        year=year,
        page=page,
        page_size=page_size,
        adjustment_page=adjustment_page,
        adjustment_page_size=adjustment_page_size,
        **report_scope,
    )
