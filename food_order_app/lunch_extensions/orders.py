"""Atomic, server-authoritative order and refund operations.

The functions in this module deliberately create normal ``Transaction``
documents.  Their existing ``after_insert`` hook is therefore the single place
that changes ``Lunch Wallet`` balances; this module never writes a balance.
"""

from collections import defaultdict
from datetime import datetime, time

import frappe
from frappe.utils import cint, flt, get_datetime, getdate, now, now_datetime

from food_order_app.lunch_extensions.feature_flags import require_lunch_extensions_enabled


MAX_SUPPLEMENT_QUANTITY = 50


def require_supplement_quantity(value):
    """Accept the integer or its ASCII form as sent by the serving selector."""
    if isinstance(value, str):
        digits = value.strip()
        if digits.isascii() and digits.isdecimal():
            digits = digits.lstrip("0")
            if 0 < len(digits) <= len(str(MAX_SUPPLEMENT_QUANTITY)):
                value = int(digits)
    if type(value) is not int or not 1 <= value <= MAX_SUPPLEMENT_QUANTITY:
        frappe.throw(f"Số suất bổ sung phải là số nguyên từ 1 đến {MAX_SUPPLEMENT_QUANTITY}.")
    return value


def _meal_datetime(session_doc):
    if not session_doc.date:
        frappe.throw("Buổi ăn không có ngày ăn để ghi nhận đăng ký.")
    return datetime.combine(getdate(session_doc.date), time(0, 0, 1))


def get_session_or_throw(session):
    if not session:
        frappe.throw("Thiếu buổi ăn.")
    session_doc = frappe.get_doc("Lunch Session", session)
    if not session_doc.date:
        frappe.throw("Buổi ăn không có ngày ăn.")
    return session_doc


def _lock_wallets(zalo_users):
    """Lock exactly one wallet per affected user in stable order."""

    users = sorted(set(filter(None, zalo_users)))
    if not users:
        frappe.throw("Không xác định được người dùng ví.")

    placeholders = ", ".join(["%s"] * len(users))
    rows = frappe.db.sql(
        f"""
        SELECT name, zalo_user, balance
        FROM `tabLunch Wallet`
        WHERE zalo_user IN ({placeholders})
        ORDER BY zalo_user ASC, name ASC
        FOR UPDATE
        """,
        tuple(users),
        as_dict=True,
    )
    grouped = defaultdict(list)
    for row in rows:
        grouped[row.zalo_user].append(row)

    for user in users:
        if len(grouped[user]) != 1:
            frappe.throw(
                "Không tìm được chính xác một ví cho người dùng. "
                "Không thể thực hiện điều chỉnh tài chính an toàn."
            )
    return {user: grouped[user][0] for user in users}


def _require_active_user(zalo_user):
    user = frappe.db.get_value(
        "Zalo User Map", zalo_user, ["name", "full_name", "is_active"], as_dict=True
    )
    if not user:
        frappe.throw("Không tìm thấy người dùng Zalo.")
    if not cint(user.is_active):
        frappe.throw("Người dùng Zalo chưa được kích hoạt.")
    return user


def get_session_menu_price(session, menu_item):
    """Read the price only from the menu assigned to this session."""

    rows = frappe.db.sql(
        """
        SELECT mi.price
        FROM `tabLunch Session Menu` sm
        INNER JOIN `tabLunch Menu Item` mi ON mi.name = sm.menu_item
        WHERE sm.parent = %s AND sm.menu_item = %s
        LIMIT 1
        """,
        (session, menu_item),
        as_dict=True,
    )
    if not rows:
        frappe.throw("Món ăn không thuộc buổi ăn đã chọn.")
    price = flt(rows[0].price)
    if price <= 0:
        frappe.throw("Giá món ăn phải lớn hơn 0.")
    return price


def list_session_menu_items(session):
    """Return the menu assigned to a Lunch Session for extension workflows.

    This deliberately queries the data model from the extension package rather
    than calling the legacy public ``get_menu`` API.  It is read-only and does
    not alter the legacy Vote menu behaviour.
    """

    session_doc = get_session_or_throw(session)
    return frappe.db.sql(
        """
        SELECT mi.name, mi.item_name, mi.price
        FROM `tabLunch Session Menu` sm
        INNER JOIN `tabLunch Menu Item` mi ON mi.name = sm.menu_item
        WHERE sm.parent = %s
        ORDER BY mi.item_name ASC, mi.name ASC
        """,
        (session_doc.name,),
        as_dict=True,
    )


def session_is_closed_or_expired(session_doc):
    """A cancellation extension is allowed only after close or deadline."""

    if session_doc.status == "Draft":
        return False
    if session_doc.status == "Closed":
        return True
    return bool(session_doc.end_date and get_datetime(session_doc.end_date) <= now_datetime())


def session_allows_user_supplement_request(session_doc):
    """Allow a user supplement only after this session's registration cutoff.

    ``Closed`` is an authoritative terminal registration state.  An ``Open``
    session is eligible only when the server clock has passed its end date.
    Draft and any unsupported/future session states fail closed, including a
    cancelled state should one be introduced later.
    """

    if session_doc.status == "Closed":
        return True
    if session_doc.status != "Open":
        return False
    return bool(session_doc.end_date and get_datetime(session_doc.end_date) <= now_datetime())


def _require_direct_supplement_session(session_doc):
    if session_doc.status not in ("Open", "Closed"):
        frappe.throw("Chỉ được bổ sung cho buổi ăn đang Mở hoặc Đã đóng.")


def _create_supplement_orders_unlocked(*, session, menu_item, zalo_user, quantity, description):
    """Create one active order and one Pay transaction for every serving.

    This function is called inside an outer savepoint.  It intentionally does
    not commit and it never calls the frozen legacy administration functions.
    """

    quantity = require_supplement_quantity(quantity)

    session_doc = get_session_or_throw(session)
    _require_direct_supplement_session(session_doc)
    user = _require_active_user(zalo_user)
    price = get_session_menu_price(session_doc.name, menu_item)
    _lock_wallets([zalo_user])
    meal_datetime = _meal_datetime(session_doc)

    orders = []
    transactions = []
    for _ in range(quantity):
        order_doc = frappe.get_doc(
            {
                "doctype": "Lunch Order",
                "session": session_doc.name,
                "zalo_user": zalo_user,
                "menu_item": menu_item,
                "is_active": 1,
                "created_at": meal_datetime,
            }
        )
        order_doc.insert(ignore_permissions=True)

        transaction = frappe.get_doc(
            {
                "doctype": "Transaction",
                "zalo_user": zalo_user,
                "type": "Pay",
                "amount": -price,
                "reference": order_doc.name,
                "session": session_doc.name,
                "date": meal_datetime,
                "description": description,
            }
        )
        transaction.insert(ignore_permissions=True)
        orders.append(order_doc)
        transactions.append(transaction)

    return {
        "session": session_doc,
        "user": user,
        "price": price,
        "orders": orders,
        "transactions": transactions,
        "wallet_balance": flt(frappe.db.get_value("Lunch Wallet", {"zalo_user": zalo_user}, "balance") or 0),
    }


def create_supplement_orders(*, session, menu_item, zalo_user, quantity, description):
    """Create all requested servings atomically, even for internal callers."""

    require_lunch_extensions_enabled()
    savepoint = "lunch_extension_create_supplement_orders"
    frappe.db.savepoint(savepoint)
    try:
        return _create_supplement_orders_unlocked(
            session=session,
            menu_item=menu_item,
            zalo_user=zalo_user,
            quantity=quantity,
            description=description,
        )
    except Exception:
        # A failed Pay insert must never leave a partial batch of Lunch Orders.
        frappe.db.rollback(save_point=savepoint)
        raise


def _lock_selected_orders(order_names):
    names = sorted(set(filter(None, order_names)))
    if not names or len(names) != len(order_names):
        frappe.throw("Danh sách Lunch Order không hợp lệ hoặc bị trùng.")
    placeholders = ", ".join(["%s"] * len(names))
    rows = frappe.db.sql(
        f"""
        SELECT name, session, zalo_user, menu_item, is_active
        FROM `tabLunch Order`
        WHERE name IN ({placeholders})
        ORDER BY name ASC
        FOR UPDATE
        """,
        tuple(names),
        as_dict=True,
    )
    if len(rows) != len(names):
        frappe.throw("Có Lunch Order không tồn tại hoặc không thể khóa an toàn.")
    if any(not cint(row.is_active) for row in rows):
        frappe.throw("Có đăng ký đã bị hủy trước đó; không hoàn tiền lần hai.")
    return rows


def get_effective_order_pay(order):
    """Find the original debit for an active order under the ledger locks."""
    refunds = frappe.db.sql(
        """
        SELECT ledger.name FROM `tabTransaction` ledger
        LEFT JOIN `tabLunch Undo Transaction` reversal ON reversal.original_transaction = ledger.name
        WHERE ledger.reference = %s AND ledger.type = 'Refund' AND reversal.name IS NULL
        FOR UPDATE
        """,
        (order.name,),
        as_dict=True,
    )
    if refunds:
        frappe.throw("Đăng ký đã có giao dịch hoàn tiền; không thể hoàn thêm.")

    pays = frappe.db.sql(
        """
        SELECT ledger.name, ledger.amount
        FROM `tabTransaction` ledger
        LEFT JOIN `tabLunch Undo Transaction` reversal ON reversal.compensating_transaction = ledger.name
        WHERE ledger.reference = %s AND ledger.type = 'Pay' AND ledger.zalo_user = %s AND reversal.name IS NULL
        ORDER BY ledger.creation ASC, ledger.name ASC
        FOR UPDATE
        """,
        (order.name, order.zalo_user),
        as_dict=True,
    )
    if len(pays) != 1:
        frappe.throw(
            "Không xác định được duy nhất giao dịch Pay gốc của đăng ký; "
            "không thực hiện hoàn tiền để tránh sai lệch dữ liệu."
        )
    pay = pays[0]
    if flt(pay.amount) >= 0:
        frappe.throw("Giao dịch Pay gốc có số tiền không hợp lệ.")
    return pay


def lock_active_orders(order_names):
    """Acquire the canonical first lock for all cancellation workflows."""

    return _lock_selected_orders(order_names)


def _cancel_orders_unlocked(
    *,
    order_names,
    expected_session=None,
    expected_zalo_user=None,
    description_prefix,
    locked_orders=None,
):
    """Deactivate selected orders and refund their exact original Pay amount."""

    orders = locked_orders or _lock_selected_orders(order_names)
    expected_names = sorted(set(filter(None, order_names)))
    if sorted(order.name for order in orders) != expected_names:
        frappe.throw("Locked Lunch Order set does not match the requested cancellation.")
    sessions = {}
    for order in orders:
        if expected_session and order.session != expected_session:
            frappe.throw("Danh sách đăng ký chứa buổi ăn không khớp yêu cầu.")
        if expected_zalo_user and order.zalo_user != expected_zalo_user:
            frappe.throw("Danh sách đăng ký không thuộc đúng người dùng yêu cầu.")
        session_doc = sessions.setdefault(order.session, get_session_or_throw(order.session))
        if not session_is_closed_or_expired(session_doc):
            frappe.throw("Chỉ được hủy bổ sung sau khi buổi ăn đã đóng hoặc hết hạn.")

    _lock_wallets([order.zalo_user for order in orders])
    original_pays = {order.name: get_effective_order_pay(order) for order in orders}

    refunds = []
    for order in orders:
        pay = original_pays[order.name]
        amount = abs(flt(pay.amount))
        frappe.db.set_value("Lunch Order", order.name, "is_active", 0)
        refund = frappe.get_doc(
            {
                "doctype": "Transaction",
                "zalo_user": order.zalo_user,
                "type": "Refund",
                "amount": amount,
                "reference": order.name,
                "session": order.session,
                "date": now(),
                "description": f"{description_prefix} {order.name}",
            }
        )
        refund.insert(ignore_permissions=True)
        refunds.append(refund)

    balances = {
        user: flt(frappe.db.get_value("Lunch Wallet", {"zalo_user": user}, "balance") or 0)
        for user in sorted({order.zalo_user for order in orders})
    }
    return {"orders": orders, "refunds": refunds, "balances": balances}


def cancel_orders(
    *,
    order_names,
    expected_session=None,
    expected_zalo_user=None,
    description_prefix,
    locked_orders=None,
):
    """Atomically deactivate orders and refund their exact original Pays."""

    require_lunch_extensions_enabled()
    savepoint = "lunch_extension_cancel_orders"
    frappe.db.savepoint(savepoint)
    try:
        return _cancel_orders_unlocked(
            order_names=order_names,
            expected_session=expected_session,
            expected_zalo_user=expected_zalo_user,
            description_prefix=description_prefix,
            locked_orders=locked_orders,
        )
    except Exception:
        frappe.db.rollback(save_point=savepoint)
        raise
