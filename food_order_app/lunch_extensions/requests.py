"""Whitelisted workflows for supplement and cancellation extensions.

Every financial path uses the new services in this package.  None of these
endpoints accepts a URL ``zalo_id`` or calls a frozen legacy endpoint.
"""

import json
import re

import frappe
from frappe.utils import cint, now

from food_order_app.lunch_extensions.audit import write_audit
from food_order_app.lunch_extensions.feature_flags import (
    lunch_extensions_enabled,
    require_lunch_extensions_enabled,
)
from food_order_app.lunch_extensions.notifications import (
    enqueue_kitchen_manager_notification,
    enqueue_mock_notification,
)
from food_order_app.lunch_extensions.orders import (
    MAX_SUPPLEMENT_QUANTITY,
    cancel_orders,
    create_supplement_orders,
    get_session_menu_price,
    get_session_or_throw,
    lock_active_orders,
    session_is_closed_or_expired,
)
from food_order_app.lunch_extensions.permissions import (
    get_active_requester_identity,
    require_lunch_manager,
    require_post_for_mutation,
    require_requester_identity,
)


IDEMPOTENCY_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{15,127}$")
DUPLICATE_ERRORS = (frappe.DuplicateEntryError, frappe.UniqueValidationError)


def _use_read_committed_financial_transaction():
    """Avoid a stale wallet snapshot while the existing Transaction hook runs.

    ``Transaction.after_insert`` is the frozen, sole owner of Lunch Wallet
    updates.  It reads and saves the wallet in the caller's transaction.  At
    MariaDB's default repeatable-read level, an earlier idempotency or request
    read can leave a concurrent operation with an old wallet version after it
    waits for the extension's ``FOR UPDATE`` wallet lock.  The legacy hook
    would then correctly reject that stale save with ``TimestampMismatch``.

    Financial extension entry points use row locks for all state transitions,
    so READ COMMITTED is the appropriate connection-local isolation for the
    request: after a lock wait, the hook reads the wallet version just
    committed by the preceding operation.  Frappe opens a fresh database
    connection per request/job; no global database setting or legacy source is
    changed here.
    """

    frappe.db.sql("SET SESSION TRANSACTION ISOLATION LEVEL READ COMMITTED")


def _require_idempotency_key(idempotency_key):
    key = (idempotency_key or "").strip()
    if not IDEMPOTENCY_PATTERN.fullmatch(key):
        frappe.throw(
            "Idempotency key phải dài 16-128 ký tự và chỉ dùng chữ, số, dấu . _ : - ."
        )
    return key


def _parse_list(value, field_label):
    if isinstance(value, str):
        try:
            value = frappe.parse_json(value)
        except Exception:
            frappe.throw(f"{field_label} phải là danh sách hợp lệ.")
    if not isinstance(value, list) or not value:
        frappe.throw(f"{field_label} không được để trống.")
    if not all(isinstance(item, str) and item.strip() for item in value):
        frappe.throw(f"{field_label} chứa giá trị không hợp lệ.")
    return [item.strip() for item in value]


def _result_value(document):
    if not document.operation_result:
        return {}
    if isinstance(document.operation_result, dict):
        return document.operation_result
    return json.loads(document.operation_result)


def _response(document, replayed=False):
    return {
        "success": document.status in ("Pending", "Approved", "Rejected", "Superseded"),
        "request": document.name,
        "status": document.status,
        "replayed": replayed,
        "result": _result_value(document),
    }


def _idempotent_existing(key, source, request_type, *, for_update=False):
    rows = frappe.db.sql(
        """
        SELECT name, source, request_type, status, requested_identity, operation_result
        FROM `tabLunch Adjustment Request`
        WHERE idempotency_key = %s
        """ + (" FOR UPDATE" if for_update else ""),
        (key,),
        as_dict=True,
    )
    if not rows:
        return None
    # A normal get_doc() after a duplicate-key error can use this connection's
    # earlier consistent-read snapshot and fail to see the row that the locking
    # read above has just found. Build the tiny response document from that
    # current row instead; idempotency replay does not need child rows.
    document = frappe.get_doc({"doctype": "Lunch Adjustment Request", **rows[0]})
    if document.source != source or document.request_type != request_type:
        frappe.throw("Idempotency key đã được dùng cho một thao tác khác.")
    return document


def _terminal_request_replay(request):
    """Return a current terminal response after an order-lock race, if any.

    Two managers can approve the same cancellation at the same time.  The
    second manager deliberately waits on the selected Lunch Order row; by the
    time that lock is released, the first manager may have made it inactive.
    Re-read the *same request* under a lock before treating that inactive row
    as an error.  This preserves real validation failures for still-pending
    requests while making a completed request safely replayable.
    """

    rows = frappe.db.sql(
        """
        SELECT name, status, operation_result
        FROM `tabLunch Adjustment Request`
        WHERE name = %s
        FOR UPDATE
        """,
        (request,),
        as_dict=True,
    )
    if not rows:
        frappe.throw("Không tìm thấy yêu cầu điều chỉnh.")
    current = rows[0]
    if current.status not in ("Approved", "Rejected", "Superseded"):
        return None
    document = frappe.get_doc({"doctype": "Lunch Adjustment Request", **current})
    return _response(document, replayed=True)


def _new_request(**values):
    document = frappe.get_doc({"doctype": "Lunch Adjustment Request", **values})
    document.insert(ignore_permissions=True)
    return document


def _save_terminal(document, *, status, result=None, rejection_reason=None):
    document.status = status
    document.processed_by = frappe.session.user
    document.processed_at = now()
    document.rejection_reason = rejection_reason or ""
    document.operation_result = json.dumps(result or {}, ensure_ascii=False, sort_keys=True)
    document.save(ignore_permissions=True)
    return document


def _assert_same_target_orders(*, order_names, session, target_zalo_user):
    if len(order_names) != len(set(order_names)):
        frappe.throw("Không được chọn trùng Lunch Order.")
    placeholders = ", ".join(["%s"] * len(order_names))
    rows = frappe.db.sql(
        f"""
        SELECT name, session, zalo_user, is_active
        FROM `tabLunch Order`
        WHERE name IN ({placeholders})
        FOR UPDATE
        """,
        tuple(order_names),
        as_dict=True,
    )
    if len(rows) != len(set(order_names)):
        frappe.throw("Có Lunch Order không tồn tại.")
    if any(row.session != session or row.zalo_user != target_zalo_user for row in rows):
        frappe.throw("Các Lunch Order phải cùng buổi ăn và cùng người dùng mục tiêu.")
    if any(not cint(row.is_active) for row in rows):
        frappe.throw("Có Lunch Order không còn hoạt động.")


def _write_completion_evidence(document, action, operation_result):
    for order_name, transaction_name in zip(
        operation_result.get("orders", []), operation_result.get("transactions", [])
    ):
        write_audit(
            action=action,
            outcome="Succeeded",
            session=document.session,
            target_zalo_user=document.target_zalo_user,
            request=document.name,
            lunch_order=order_name,
            transaction=transaction_name,
            idempotency_key=document.idempotency_key,
            details={"source": document.source, "request_type": document.request_type},
        )
    enqueue_mock_notification(
        event=f"lunch_adjustment_{document.status.lower()}",
        request=document.name,
        recipient_zalo_user=document.target_zalo_user,
        payload={
            "request": document.name,
            "status": document.status,
            "request_type": document.request_type,
            "result": operation_result,
        },
    )


def _run_supplement(document):
    operation = create_supplement_orders(
        session=document.session,
        menu_item=document.menu_item,
        zalo_user=document.target_zalo_user,
        quantity=document.quantity,
        description=f"Điều chỉnh bổ sung qua yêu cầu {document.name}",
    )
    result = {
        "orders": [order.name for order in operation["orders"]],
        "transactions": [transaction.name for transaction in operation["transactions"]],
        "amount_per_serving": float(operation["price"]),
        "quantity": len(operation["orders"]),
        "wallet_balance": float(operation["wallet_balance"]),
    }
    _save_terminal(document, status="Approved", result=result)
    _write_completion_evidence(document, "Supplement Approved", result)
    return result


def _supersede_pending_cancellations(*, order_names, actor_request):
    """Mark related pending requests unprocessable after a direct cancellation."""

    placeholders = ", ".join(["%s"] * len(order_names))
    rows = frappe.db.sql(
        f"""
        SELECT DISTINCT request.name
        FROM `tabLunch Adjustment Request` request
        INNER JOIN `tabLunch Adjustment Request Order` request_order
            ON request_order.parent = request.name
        WHERE request.source = 'User Request'
          AND request.request_type = 'Cancellation'
          AND request.status = 'Pending'
          AND request_order.lunch_order IN ({placeholders})
        FOR UPDATE
        """,
        tuple(order_names),
        as_dict=True,
    )
    for row in rows:
        if row.name == actor_request.name:
            continue
        pending = frappe.get_doc("Lunch Adjustment Request", row.name)
        result = {"superseded_by": actor_request.name, "orders": order_names}
        _save_terminal(pending, status="Superseded", result=result)
        write_audit(
            action="Cancellation Request Superseded",
            outcome="Superseded",
            session=pending.session,
            target_zalo_user=pending.target_zalo_user,
            request=pending.name,
            idempotency_key=pending.idempotency_key,
            details=result,
        )
        enqueue_mock_notification(
            event="lunch_adjustment_superseded",
            request=pending.name,
            recipient_zalo_user=pending.target_zalo_user,
            payload={"request": pending.name, "status": "Superseded", "result": result},
        )


def _run_cancellation(document, *, supersede_related=False, locked_orders=None):
    order_names = [row.lunch_order for row in document.selected_orders]
    operation = cancel_orders(
        order_names=order_names,
        expected_session=document.session,
        expected_zalo_user=document.target_zalo_user,
        description_prefix=f"Hoàn tiền điều chỉnh qua yêu cầu {document.name}",
        locked_orders=locked_orders,
    )
    result = {
        "orders": [order.name for order in operation["orders"]],
        "transactions": [transaction.name for transaction in operation["refunds"]],
        "refund_amounts": [float(transaction.amount) for transaction in operation["refunds"]],
        "wallet_balances": {key: float(value) for key, value in operation["balances"].items()},
    }
    _save_terminal(document, status="Approved", result=result)
    _write_completion_evidence(document, "Cancellation Approved", result)
    if supersede_related:
        _supersede_pending_cancellations(order_names=order_names, actor_request=document)
    return result


@frappe.whitelist()
def submit_supplement_request(session, menu_item, quantity, idempotency_key, reason=None):
    """Create a pending user request without creating orders or transactions."""

    require_lunch_extensions_enabled()
    identity = require_requester_identity()
    require_post_for_mutation()
    key = _require_idempotency_key(idempotency_key)
    existing = _idempotent_existing(key, "User Request", "Supplement")
    if existing:
        if existing.requested_identity != identity.name:
            frappe.throw("Idempotency key không thuộc về danh tính hiện tại.", frappe.PermissionError)
        return _response(existing, replayed=True)

    session_doc = get_session_or_throw(session)
    if session_doc.status != "Open" or session_is_closed_or_expired(session_doc):
        frappe.throw("Yêu cầu bổ sung của người dùng chỉ nhận khi buổi ăn đang Mở và chưa hết hạn.")
    if not menu_item:
        frappe.throw("Thiếu món ăn bổ sung.")
    quantity = cint(quantity)
    if quantity < 1 or quantity > MAX_SUPPLEMENT_QUANTITY:
        frappe.throw(f"Số suất bổ sung phải từ 1 đến {MAX_SUPPLEMENT_QUANTITY}.")
    # Validate only server-side membership/price; it still creates no order,
    # Pay transaction, or wallet change while the request is Pending.
    get_session_menu_price(session_doc.name, menu_item)

    savepoint = "lunch_extension_submit_supplement"
    frappe.db.savepoint(savepoint)
    try:
        document = _new_request(
            source="User Request",
            request_type="Supplement",
            status="Pending",
            idempotency_key=key,
            session=session_doc.name,
            target_zalo_user=identity.zalo_user,
            menu_item=menu_item,
            quantity=quantity,
            reason=(reason or "").strip(),
            requested_identity=identity.name,
            requested_at=now(),
        )
        write_audit(
            action="Supplement Requested",
            outcome="Succeeded",
            session=document.session,
            target_zalo_user=document.target_zalo_user,
            request=document.name,
            idempotency_key=key,
            details={"quantity": document.quantity, "menu_item": document.menu_item},
        )
        enqueue_kitchen_manager_notification(
            event="lunch_adjustment_pending_supplement",
            request=document.name,
            payload={
                "request": document.name,
                "request_type": document.request_type,
                "session": document.session,
                "quantity": document.quantity,
            },
        )
        return _response(document)
    except DUPLICATE_ERRORS:
        frappe.db.rollback(save_point=savepoint)
        existing = _idempotent_existing(key, "User Request", "Supplement", for_update=True)
        if existing and existing.requested_identity == identity.name:
            return _response(existing, replayed=True)
        raise
    except Exception:
        frappe.db.rollback(save_point=savepoint)
        raise


@frappe.whitelist()
def submit_cancellation_request(session, lunch_orders, idempotency_key, reason=None):
    """Create a pending cancellation request for the caller's exact orders."""

    require_lunch_extensions_enabled()
    identity = require_requester_identity()
    require_post_for_mutation()
    key = _require_idempotency_key(idempotency_key)
    existing = _idempotent_existing(key, "User Request", "Cancellation")
    if existing:
        if existing.requested_identity != identity.name:
            frappe.throw("Idempotency key không thuộc về danh tính hiện tại.", frappe.PermissionError)
        return _response(existing, replayed=True)

    reason = (reason or "").strip()
    if not reason:
        frappe.throw("Cancellation requests require a reason.")
    order_names = _parse_list(lunch_orders, "Lunch Order")
    savepoint = "lunch_extension_submit_cancel"
    frappe.db.savepoint(savepoint)
    try:
        session_doc = get_session_or_throw(session)
        if not session_is_closed_or_expired(session_doc):
            frappe.throw("Buổi ăn còn Mở; hãy dùng luồng hủy đăng ký hiện có.")
        _assert_same_target_orders(
            order_names=order_names, session=session_doc.name, target_zalo_user=identity.zalo_user
        )
        document = _new_request(
            source="User Request",
            request_type="Cancellation",
            status="Pending",
            idempotency_key=key,
            session=session_doc.name,
            target_zalo_user=identity.zalo_user,
            quantity=len(order_names),
            reason=reason,
            requested_identity=identity.name,
            requested_at=now(),
            selected_orders=[{"lunch_order": order_name} for order_name in order_names],
        )
        write_audit(
            action="Cancellation Requested",
            outcome="Succeeded",
            session=document.session,
            target_zalo_user=document.target_zalo_user,
            request=document.name,
            idempotency_key=key,
            details={"orders": order_names},
        )
        enqueue_kitchen_manager_notification(
            event="lunch_adjustment_pending_cancellation",
            request=document.name,
            payload={
                "request": document.name,
                "request_type": document.request_type,
                "session": document.session,
                "order_count": len(order_names),
            },
        )
        return _response(document)
    except DUPLICATE_ERRORS:
        frappe.db.rollback(save_point=savepoint)
        existing = _idempotent_existing(key, "User Request", "Cancellation", for_update=True)
        if existing and existing.requested_identity == identity.name:
            return _response(existing, replayed=True)
        raise
    except Exception:
        frappe.db.rollback(save_point=savepoint)
        raise


@frappe.whitelist()
def get_my_adjustment_requests(limit=50):
    require_lunch_extensions_enabled()
    identity = require_requester_identity()
    return frappe.get_all(
        "Lunch Adjustment Request",
        filters={"requested_identity": identity.name},
        fields=[
            "name",
            "request_type",
            "status",
            "session",
            "menu_item",
            "quantity",
            "reason",
            "requested_at",
            "processed_at",
            "rejection_reason",
            "operation_result",
        ],
        order_by="creation desc",
        limit_page_length=min(max(cint(limit), 1), 100),
    )


@frappe.whitelist(allow_guest=True)
def get_extension_capability():
    """Expose only safe UI capability flags for the isolated vote widget."""

    if not lunch_extensions_enabled():
        return {"enabled": False, "authenticated": False, "can_request": False, "can_manage": False}
    if frappe.session.user == "Guest":
        return {"enabled": True, "authenticated": False, "can_request": False, "can_manage": False}

    can_request = bool(get_active_requester_identity())

    roles = set(frappe.get_roles(frappe.session.user))
    can_manage = bool({"System Manager", "Lunch Management"} & roles) and bool(
        frappe.has_permission("Lunch Order", "write")
    )
    return {
        "enabled": True,
        "authenticated": True,
        "can_request": can_request,
        "can_manage": can_manage,
    }


@frappe.whitelist()
def get_my_cancellable_orders(session):
    """Return only the caller's own active orders after the cutoff."""

    require_lunch_extensions_enabled()
    identity = require_requester_identity()
    session_doc = get_session_or_throw(session)
    if not session_is_closed_or_expired(session_doc):
        # This is a read-only availability lookup used by the isolated vote
        # widget. An Open session simply has no post-deadline orders to show;
        # returning an empty list avoids a framework error modal during normal
        # page rendering. The mutation endpoint still rejects Open sessions.
        return []
    return frappe.db.sql(
        """
        SELECT lo.name, lo.menu_item, menu.item_name, lo.created_at
        FROM `tabLunch Order` lo
        LEFT JOIN `tabLunch Menu Item` menu ON menu.name = lo.menu_item
        WHERE lo.session = %s
          AND lo.zalo_user = %s
          AND lo.is_active = 1
        ORDER BY lo.created_at ASC, lo.name ASC
        """,
        (session_doc.name, identity.zalo_user),
        as_dict=True,
    )


@frappe.whitelist()
def admin_direct_supplement(session, menu_item, zalo_user, quantity, idempotency_key, reason=None):
    """Kitchen/System administrator supplement; valid for Open or Closed sessions."""

    require_lunch_extensions_enabled()
    require_lunch_manager()
    require_post_for_mutation()
    _use_read_committed_financial_transaction()
    key = _require_idempotency_key(idempotency_key)
    existing = _idempotent_existing(key, "Admin Direct", "Supplement")
    if existing:
        return _response(existing, replayed=True)
    if not session or not menu_item or not zalo_user:
        frappe.throw("Thiếu buổi ăn, món ăn hoặc người dùng Zalo.")

    savepoint = "lunch_extension_direct_supplement"
    frappe.db.savepoint(savepoint)
    try:
        document = _new_request(
            source="Admin Direct",
            request_type="Supplement",
            status="Processing",
            idempotency_key=key,
            session=session,
            target_zalo_user=zalo_user,
            menu_item=menu_item,
            quantity=cint(quantity),
            reason=(reason or "").strip(),
            requested_at=now(),
        )
        _run_supplement(document)
        return _response(document)
    except DUPLICATE_ERRORS:
        frappe.db.rollback(save_point=savepoint)
        existing = _idempotent_existing(key, "Admin Direct", "Supplement", for_update=True)
        if existing:
            return _response(existing, replayed=True)
        raise
    except Exception:
        frappe.db.rollback(save_point=savepoint)
        raise


@frappe.whitelist()
def admin_direct_cancel(session, zalo_user, lunch_orders, idempotency_key, reason=None):
    """Kitchen/System administrator direct cancellation after close/deadline."""

    require_lunch_extensions_enabled()
    require_lunch_manager()
    require_post_for_mutation()
    _use_read_committed_financial_transaction()
    key = _require_idempotency_key(idempotency_key)
    existing = _idempotent_existing(key, "Admin Direct", "Cancellation")
    if existing:
        return _response(existing, replayed=True)
    order_names = _parse_list(lunch_orders, "Lunch Order")
    savepoint = "lunch_extension_direct_cancel"
    frappe.db.savepoint(savepoint)
    try:
        session_doc = get_session_or_throw(session)
        if not session_is_closed_or_expired(session_doc):
            frappe.throw("Buổi ăn chưa Đóng hoặc chưa hết hạn; không dùng luồng hủy bổ sung.")
        _assert_same_target_orders(
            order_names=order_names, session=session_doc.name, target_zalo_user=zalo_user
        )
        document = _new_request(
            source="Admin Direct",
            request_type="Cancellation",
            status="Processing",
            idempotency_key=key,
            session=session_doc.name,
            target_zalo_user=zalo_user,
            quantity=len(order_names),
            reason=(reason or "").strip(),
            requested_at=now(),
            selected_orders=[{"lunch_order": order_name} for order_name in order_names],
        )
        _run_cancellation(document, supersede_related=True)
        return _response(document)
    except DUPLICATE_ERRORS:
        frappe.db.rollback(save_point=savepoint)
        existing = _idempotent_existing(key, "Admin Direct", "Cancellation", for_update=True)
        if existing:
            return _response(existing, replayed=True)
        raise
    except Exception:
        frappe.db.rollback(save_point=savepoint)
        raise


@frappe.whitelist()
def admin_list_pending_adjustment_requests(limit=100):
    require_lunch_extensions_enabled()
    require_lunch_manager()
    limit = min(max(cint(limit), 1), 200)
    return frappe.db.sql(
        """
        SELECT
            request.name,
            request.request_type,
            request.session,
            request.target_zalo_user,
            user_map.full_name,
            user_map.real_name,
            request.menu_item,
            menu.item_name AS menu_item_name,
            request.quantity,
            request.reason,
            request.requested_at,
            GROUP_CONCAT(request_order.lunch_order ORDER BY request_order.idx SEPARATOR ',')
                AS selected_orders
        FROM `tabLunch Adjustment Request` request
        LEFT JOIN `tabZalo User Map` user_map ON user_map.name = request.target_zalo_user
        LEFT JOIN `tabLunch Menu Item` menu ON menu.name = request.menu_item
        LEFT JOIN `tabLunch Adjustment Request Order` request_order
            ON request_order.parent = request.name
        WHERE request.source = 'User Request' AND request.status = 'Pending'
        GROUP BY
            request.name, request.request_type, request.session, request.target_zalo_user,
            user_map.full_name, user_map.real_name, request.menu_item, menu.item_name,
            request.quantity, request.reason, request.requested_at
        ORDER BY request.requested_at ASC, request.name ASC
        LIMIT %s
        """,
        (limit,),
        as_dict=True,
    )


@frappe.whitelist()
def admin_decide_adjustment_request(request, decision, rejection_reason=None):
    """Approve or reject a pending user request under one row lock."""

    require_lunch_extensions_enabled()
    require_lunch_manager()
    require_post_for_mutation()
    decision = (decision or "").strip().lower()
    if decision not in ("approve", "reject"):
        frappe.throw("Decision phải là approve hoặc reject.")

    _use_read_committed_financial_transaction()
    savepoint = "lunch_extension_decide_request"
    frappe.db.savepoint(savepoint)
    try:
        # Cancellation paths always lock Orders before the Request row. Direct
        # cancellation follows the same order, eliminating the former
        # Request -> Order versus Order -> Request deadlock cycle.
        initial_document = frappe.get_doc("Lunch Adjustment Request", request)
        if initial_document.source != "User Request":
            frappe.throw("Chỉ có thể duyệt yêu cầu do người dùng gửi.")
        if initial_document.status in ("Approved", "Rejected", "Superseded"):
            return _response(initial_document, replayed=True)
        locked_orders = None
        if initial_document.request_type == "Cancellation":
            try:
                locked_orders = lock_active_orders(
                    [row.lunch_order for row in initial_document.selected_orders]
                )
            except frappe.ValidationError:
                replay = _terminal_request_replay(request)
                if replay:
                    return replay
                raise

        locked = frappe.db.sql(
            """
            SELECT name, status
            FROM `tabLunch Adjustment Request`
            WHERE name = %s
            FOR UPDATE
            """,
            (request,),
            as_dict=True,
        )
        if not locked:
            frappe.throw("Không tìm thấy yêu cầu điều chỉnh.")
        document = frappe.get_doc("Lunch Adjustment Request", request)
        # A normal get_doc can still see the transaction's earlier repeatable-
        # read snapshot. Fetch the locked row again so a second approver sees
        # the first approver's terminal status rather than stale Pending data.
        current = frappe.db.get_value(
            "Lunch Adjustment Request",
            request,
            ["source", "request_type", "status", "operation_result", "modified"],
            as_dict=True,
            for_update=True,
        )
        document.source = current.source
        document.request_type = current.request_type
        document.status = current.status
        document.operation_result = current.operation_result
        document.modified = current.modified
        if document.source != "User Request":
            frappe.throw("Chỉ có thể duyệt yêu cầu do người dùng gửi.")
        if document.status in ("Approved", "Rejected", "Superseded"):
            return _response(document, replayed=True)
        if document.status != "Pending":
            frappe.throw("Yêu cầu đang được xử lý; hãy thử lại sau.")

        if decision == "reject":
            reason = (rejection_reason or "").strip()
            if not reason:
                frappe.throw("Bắt buộc nhập lý do từ chối.")
            _save_terminal(document, status="Rejected", result={}, rejection_reason=reason)
            write_audit(
                action=f"{document.request_type} Rejected",
                outcome="Rejected",
                session=document.session,
                target_zalo_user=document.target_zalo_user,
                request=document.name,
                idempotency_key=document.idempotency_key,
                details={"reason": reason},
            )
            enqueue_mock_notification(
                event="lunch_adjustment_rejected",
                request=document.name,
                recipient_zalo_user=document.target_zalo_user,
                payload={"request": document.name, "status": "Rejected", "reason": reason},
            )
        elif document.request_type == "Supplement":
            _run_supplement(document)
        elif document.request_type == "Cancellation":
            _run_cancellation(document, locked_orders=locked_orders)
        else:
            frappe.throw("Loại yêu cầu không được hỗ trợ.")
        return _response(document)
    except Exception:
        frappe.db.rollback(save_point=savepoint)
        raise
