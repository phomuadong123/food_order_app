"""Monthly, meal-date statistics for the extension-only manager page.

This deliberately does not call the frozen Excel export.  It uses the same
business grain (active Lunch Orders grouped by Lunch Session.date) while
returning only the fields a Kitchen Manager may view on Vote.
"""

import calendar
import json
from datetime import date, timedelta

import frappe
from food_order_app import person_names
from frappe.utils import cint, now_datetime


PAGE_SIZES = (10, 20, 50, 100, 200, 500)


def month_bounds(month=None, year=None):
    """Validate either ``YYYY-MM`` or distinct month/year filter values."""

    value = str(month or "").strip()
    year_value = str(year or "").strip()
    try:
        if "-" in value:
            parsed_year, parsed_month = [int(part) for part in value.split("-", 1)]
            if year_value and int(year_value) != parsed_year:
                raise ValueError
        else:
            parsed_year, parsed_month = int(year_value), int(value)
        if not 1 <= parsed_month <= 12:
            raise ValueError
        first = date(parsed_year, parsed_month, 1)
    except (TypeError, ValueError):
        frappe.throw("Tháng và năm không hợp lệ.")
    return first, date(parsed_year, parsed_month, calendar.monthrange(parsed_year, parsed_month)[1])


def _operation_result(row):
    try:
        result = json.loads(row.operation_result or "{}")
    except (TypeError, ValueError):
        result = {}
    return result if isinstance(result, dict) else {}


def _pagination(page, page_size, total_records):
    """Normalize and describe a backend report page without client slicing."""

    page_size = cint(page_size) or 20
    if page_size not in PAGE_SIZES:
        frappe.throw("Kích thước trang báo cáo không hợp lệ.")
    total_pages = max(1, (total_records + page_size - 1) // page_size)
    page = max(1, min(cint(page) or 1, total_pages))
    return page, page_size, total_pages


def get_monthly_statistics(
    month=None,
    year=None,
    page=None,
    page_size=None,
    adjustment_page=None,
    adjustment_page_size=None,
    *,
    session_scope=None,
):
    """Return a complete registration matrix plus one backend adjustment page.

    The daily-registration matrix is intentionally *not* paginated: it is a
    month view and must not silently omit a person after row 20.  ``page`` and
    ``page_size`` are accepted only as compatibility aliases for the separate
    after-cutoff adjustment table; no caller can page the registration matrix.
    """

    start_date, end_date = month_bounds(month, year)
    period_where = "session.date BETWEEN %s AND %s"
    period_values = (start_date, end_date)
    if session_scope is not None:
        period_where += " AND session.name = %s"
        period_values += (session_scope,)
    date_headers = [start_date + timedelta(days=offset) for offset in range((end_date - start_date).days + 1)]
    daily_by_date = {
        str(day): {
            "meal_date": str(day),
            "total_servings": 0,
            "distinct_users": 0,
            "one_serving_users": 0,
            "two_or_more_serving_users": 0,
        }
        for day in date_headers
    }

    daily_rows = frappe.db.sql(
        """
        SELECT
            session.date AS meal_date,
            COUNT(`order`.name) AS total_servings,
            COUNT(DISTINCT `order`.zalo_user) AS distinct_users
        FROM `tabLunch Session` session
        LEFT JOIN `tabLunch Order` `order`
            ON `order`.session = session.name AND `order`.is_active = 1
        WHERE """ + period_where + """
        GROUP BY session.date
        """,
        period_values,
        as_dict=True,
    )
    for row in daily_rows:
        daily_by_date[str(row.meal_date)].update(
            total_servings=cint(row.total_servings), distinct_users=cint(row.distinct_users)
        )

    distribution_rows = frappe.db.sql(
        """
        SELECT meal_date,
            SUM(CASE WHEN servings = 1 THEN 1 ELSE 0 END) AS one_serving_users,
            SUM(CASE WHEN servings >= 2 THEN 1 ELSE 0 END) AS two_or_more_serving_users
        FROM (
            SELECT session.date AS meal_date, `order`.zalo_user, COUNT(*) AS servings
            FROM `tabLunch Session` session
            INNER JOIN `tabLunch Order` `order`
                ON `order`.session = session.name AND `order`.is_active = 1
            WHERE """ + period_where + """
            GROUP BY session.date, `order`.zalo_user
        ) per_user
        GROUP BY meal_date
        """,
        period_values,
        as_dict=True,
    )
    for row in distribution_rows:
        daily_by_date[str(row.meal_date)].update(
            one_serving_users=cint(row.one_serving_users),
            two_or_more_serving_users=cint(row.two_or_more_serving_users),
        )

    detail_rows = frappe.db.sql(
        """
        SELECT
            session.date AS meal_date,
            `order`.zalo_user,
            user_map.full_name,
            user_map.real_name,
            COUNT(`order`.name) AS servings,
            GROUP_CONCAT(DISTINCT `order`.session ORDER BY `order`.session SEPARATOR ',') AS sessions
        FROM `tabLunch Session` session
        INNER JOIN `tabLunch Order` `order`
            ON `order`.session = session.name AND `order`.is_active = 1
        LEFT JOIN `tabZalo User Map` user_map ON user_map.name = `order`.zalo_user
        WHERE """ + period_where + """
        GROUP BY session.date, `order`.zalo_user, user_map.full_name, user_map.real_name
        ORDER BY session.date ASC, user_map.full_name ASC, `order`.zalo_user ASC
        """,
        period_values,
        as_dict=True,
    )
    users_by_map = {}
    for row in detail_rows:
        entry = users_by_map.setdefault(
            row.zalo_user,
            {
                "zalo_user": row.zalo_user,
                "full_name": row.full_name or row.real_name or "Không rõ",**person_names.fields(row),
                "daily_servings": {},
                "total_servings": 0,
            },
        )
        servings = cint(row.servings)
        entry["daily_servings"][str(row.meal_date)] = servings
        entry["total_servings"] += servings

    if adjustment_page is None:
        adjustment_page = page
    if adjustment_page_size is None:
        adjustment_page_size = page_size
    adjustment_page = adjustment_page or 1
    adjustment_page_size = adjustment_page_size or 20
    # New decisions store their cutoff flag at the actual financial transition.
    # A later session edit (including early close) must not change that history.
    # Keep the previous narrow inference only for legacy rows without a saved
    # flag (missing/null/unreadable JSON). Invalid present non-boolean flags
    # are not counted. Use this identical SQL predicate for count, page and sums.
    adjustment_where = period_where + """
        AND (
            (request.status = 'Approved' AND COALESCE(
                CASE WHEN JSON_VALID(request.operation_result) THEN
                    CASE
                        WHEN JSON_TYPE(JSON_EXTRACT(request.operation_result, '$.after_cutoff')) = 'BOOLEAN'
                            THEN JSON_UNQUOTE(JSON_EXTRACT(request.operation_result, '$.after_cutoff')) = 'true'
                        WHEN JSON_TYPE(JSON_EXTRACT(request.operation_result, '$.after_cutoff')) IS NULL
                            OR JSON_TYPE(JSON_EXTRACT(request.operation_result, '$.after_cutoff')) = 'NULL'
                            THEN NULL
                        ELSE 0
                    END
                END,
                (request.source = 'User Request'
                 OR request.request_type = 'Cancellation'
                 OR (session.end_date IS NOT NULL AND request.processed_at >= session.end_date))
            ))
            OR (request.status = 'Undo' AND request.after_cutoff = 1)
        )
    """
    adjustments_cte = """
        WITH adjustment_entries AS (
            SELECT r.name, r.session, r.target_zalo_user, r.source, r.request_type,
                   r.status, r.quantity, r.reason, r.processed_at, r.operation_result, r.processed_by,
                   r.processed_zalo_user, 0 AS after_cutoff, 0 AS wallet_delta, 0 AS servings_delta,
                   (r.source = 'Admin Direct' AND EXISTS (
                       SELECT 1 FROM `tabLunch Adjustment Undo` u WHERE u.adjustment_request = r.name
                   )) AS undone
            FROM `tabLunch Adjustment Request` r
            WHERE r.status = 'Approved'
            UNION ALL
            SELECT u.name, r.session, r.target_zalo_user, r.source, r.request_type,
                   u.original_status, r.quantity, r.reason, u.original_processed_at, u.original_result, NULL,
                   u.original_actor, u.after_cutoff, 0, 0, 1
            FROM `tabLunch Adjustment Undo` u
            JOIN `tabLunch Adjustment Request` r ON r.name = u.adjustment_request
            WHERE r.source = 'User Request' AND u.original_status = 'Approved'
            UNION ALL
            SELECT u.name, r.session, r.target_zalo_user, r.source, r.request_type,
                   'Undo', r.quantity, u.reason, u.creation, NULL, NULL,
                   u.actor_zalo_user, u.after_cutoff, u.wallet_delta, u.servings_delta, 0
            FROM `tabLunch Adjustment Undo` u
            JOIN `tabLunch Adjustment Request` r ON r.name = u.adjustment_request
        )
    """
    adjustment_total = cint(
        frappe.db.sql(
            adjustments_cte + """
            SELECT COUNT(*)
            FROM adjustment_entries request
            INNER JOIN `tabLunch Session` session ON session.name = request.session
            WHERE """ + adjustment_where,
            period_values,
        )[0][0]
    )
    adjustment_pager = _pagination(adjustment_page, adjustment_page_size, adjustment_total)
    adjustment_page_number, adjustment_size, adjustment_pages = adjustment_pager
    adjustment_offset = (adjustment_page_number - 1) * adjustment_size
    adjustment_rows = frappe.db.sql(
        adjustments_cte + f"""
        SELECT
            request.source, request.request_type, request.quantity, request.reason,
            request.processed_at, request.operation_result,
            request.status, request.undone, request.wallet_delta, request.servings_delta,
            session.date AS meal_date, session.session_name, session.end_date,
            target.full_name, target.real_name,
            {person_names.sql_actor("processor_zalo","processor","request.processed_zalo_user")} AS processor_name,
            {person_names.sql_actor_source("processor_zalo","processor","request.processed_zalo_user")} AS processor_name_source
        FROM adjustment_entries request
        INNER JOIN `tabLunch Session` session ON session.name = request.session
        LEFT JOIN `tabZalo User Map` target ON target.name = request.target_zalo_user
        LEFT JOIN `tabZalo User Map` processor_zalo ON processor_zalo.name = request.processed_zalo_user
        LEFT JOIN `tabUser` processor ON processor.name = request.processed_by
        WHERE """ + adjustment_where + """
        ORDER BY session.date ASC, request.processed_at ASC, request.name ASC
        LIMIT %s OFFSET %s
        """,
        (*period_values, adjustment_size, adjustment_offset),
        as_dict=True,
    )
    adjustment_totals_row = frappe.db.sql(
        adjustments_cte + """
        SELECT
            COALESCE(SUM(CASE WHEN request.request_type = 'Supplement' THEN request.quantity ELSE 0 END), 0) AS supplement_servings,
            COALESCE(SUM(CASE WHEN request.request_type = 'Cancellation' THEN request.quantity ELSE 0 END), 0) AS cancellation_servings
        FROM adjustment_entries request
        INNER JOIN `tabLunch Session` session ON session.name = request.session
        WHERE request.status = 'Approved' AND request.undone = 0 AND """ + adjustment_where,
        period_values,
        as_dict=True,
    )[0]
    adjustments = []
    adjustment_totals = {
        "supplement_servings": cint(adjustment_totals_row.supplement_servings),
        "cancellation_servings": cint(adjustment_totals_row.cancellation_servings),
    }
    for row in adjustment_rows:
        is_undo = row.status == "Undo"
        # The shared SQL predicate already selected the correct history rows.
        # Do not filter the fetched page again using a different rule.
        result = {} if is_undo else _operation_result(row)
        servings = cint(result.get("quantity") or row.quantity)
        if row.request_type == "Cancellation":
            servings = len(result.get("orders") or []) or servings
        adjustments.append(
            {
                "meal_date": str(row.meal_date),
                "session_name": row.session_name or "",
                "full_name": row.full_name or row.real_name or "Không rõ",**person_names.fields(row),
                "adjustment_type": "Hoàn tác" if is_undo else ("Bổ sung" if row.request_type == "Supplement" else "Hủy"),
                "servings": row.servings_delta if is_undo else servings,
                "method": (
                    ("Bổ sung" if row.request_type == "Supplement" else "Hủy")
                    if is_undo else ("Đã hoàn tác" if row.undone else (
                        "Duyệt yêu cầu" if row.source == "User Request" else "Quản trị thực hiện trực tiếp"
                    ))
                ),
                "wallet_delta": float(row.wallet_delta) if is_undo else None,
                "processor_name": row.processor_name or person_names.UNKNOWN_ACTOR,
                "processor_name_source":person_names.get(row,"processor_name_source","unknown"),
                "processed_at": str(row.processed_at or ""),
                "reason": row.reason or "",
            }
        )

    users = sorted(users_by_map.values(), key=lambda item: item["display_name"].casefold())
    return {
        "success": True,
        "month": start_date.strftime("%Y-%m"),
        "year": start_date.year,
        "month_number": start_date.month,
        "date_headers": [str(day) for day in date_headers],
        "daily": [daily_by_date[str(day)] for day in date_headers],
        "details": [
            {
                "meal_date": str(row.meal_date),
                "zalo_user": row.zalo_user,
                "full_name": row.full_name,
                "real_name": row.real_name,**person_names.fields(row),
                "servings": cint(row.servings),
                "sessions": row.sessions.split(",") if row.sessions else [],
            }
            for row in detail_rows
        ],
        # A manager must see every active registered user for the selected
        # month.  Pagination belongs exclusively to the potentially long
        # after-cutoff adjustment audit below.
        "users": users,
        "monthly_total_servings": sum(item["total_servings"] for item in users),
        "registration_total_records": len(users),
        "adjustments": adjustments,
        "adjustment_totals": adjustment_totals,
        "adjustment_pagination": {
            "page": adjustment_page_number,
            "page_size": adjustment_size,
            "total_records": adjustment_total,
            "total_pages": adjustment_pages,
            "has_previous": adjustment_page_number > 1,
            "has_next": adjustment_page_number < adjustment_pages,
        },
        "generated_at": str(now_datetime()),
    }
