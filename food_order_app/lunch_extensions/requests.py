"""Whitelisted workflows for supplement and cancellation extensions.

Every financial path uses the new services in this package.  None of these
endpoints accepts a URL ``zalo_id`` or calls a frozen legacy endpoint.
"""

import json
import re

import frappe
from frappe.utils import cint, format_datetime, now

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
    list_session_menu_items,
    get_session_menu_price,
    get_session_or_throw,
    lock_active_orders,
    session_allows_user_supplement_request,
    session_is_closed_or_expired,
)
from food_order_app.lunch_extensions.permissions import (
    can_manage_lunch_extensions,
    get_current_requester_principal,
    require_lunch_manager,
    require_extension_mutation_security,
)
from food_order_app.lunch_extensions.references import (
    issue_reference,
    resolve_reference,
    resolve_session_reference,
)


from food_order_app.lunch_extensions.undo import describe_history_action, latest_undo


IDEMPOTENCY_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{15,127}$")
DUPLICATE_ERRORS = (frappe.DuplicateEntryError, frappe.UniqueValidationError)
LIST_PAGE_SIZES = (10, 20, 50, 100, 200, 500)


def _read_page(page, page_size, total_records):
    """Return a validated page descriptor for extension read models only."""

    page_size = cint(page_size) or 20
    if page_size not in LIST_PAGE_SIZES:
        frappe.throw("Kích thước trang không hợp lệ.")
    total_pages = max(1, (total_records + page_size - 1) // page_size)
    page = max(1, min(cint(page) or 1, total_pages))
    return {
        "page": page,
        "page_size": page_size,
        "total_records": total_records,
        "total_pages": total_pages,
        "has_previous": page > 1,
        "has_next": page < total_pages,
        "offset": (page - 1) * page_size,
    }


def _begin_read_committed_financial_mutation():
    """Begin the extension mutation on a fresh READ COMMITTED snapshot.

    ``Transaction.after_insert`` is the frozen, sole owner of Lunch Wallet
    updates.  It reads and saves the wallet in the caller's transaction.  At
    MariaDB's default repeatable-read level, a request can have an old Wallet
    snapshot before it waits for the extension's ``FOR UPDATE`` wallet lock.
    The legacy hook would then correctly reject its stale ``wallet.save`` with
    ``TimestampMismatch``.

    MariaDB applies a session isolation change to the *next* transaction.  A
    Frappe POST may already have a read-only transaction from request/session
    setup, so merely setting the isolation level immediately before the Wallet
    lock is too late.  Extension financial entry points call this helper before
    their first business read or write.  It rolls back only the framework's
    read-only preflight transaction and starts a fresh READ COMMITTED
    transaction; all Request, Order, Transaction and Audit writes then remain
    together in that one transaction and retain their savepoint rollback.
    It never commits early.  In-process QA/unit callers have no HTTP request
    and deliberately retain their enclosing rollback-only transaction; the
    production behaviour is exercised through real HTTP Browser E2E instead.

    The helper is intentionally private to the extension.  It neither changes
    the frozen legacy hook nor writes a Wallet directly.  Each financial state
    transition still uses the existing Wallet row lock and Frappe's timestamp
    protection; a failed operation remains rolled back to its savepoint.
    """

    http_request = getattr(frappe.local, "request", None)
    if not getattr(http_request, "environ", None):
        return
    frappe.db.sql("SET SESSION TRANSACTION ISOLATION LEVEL READ COMMITTED")
    frappe.db.rollback()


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


def _history_financial_summary(operation_result, request_type):
    """Expose only a display-safe amount for manager history.

    The history read model must not disclose raw Order/Transaction IDs or a
    post-operation Wallet balance merely to render a human-readable amount.
    """

    try:
        result = operation_result if isinstance(operation_result, dict) else json.loads(operation_result or "{}")
    except (TypeError, ValueError):
        result = {}
    try:
        if request_type == "Supplement":
            amount = float(result.get("amount_per_serving") or 0) * float(result.get("quantity") or 0)
            return {"kind": "debit", "amount": abs(amount)} if amount else {}
        if request_type == "Cancellation":
            amount = sum(abs(float(value or 0)) for value in (result.get("refund_amounts") or []))
            return {"kind": "refund", "amount": amount} if amount else {}
    except (TypeError, ValueError):
        return {}
    return {}


def _response(document, replayed=False):
    return {
        "success": document.status in ("Pending", "Approved", "Rejected", "Superseded"),
        "status": document.status,
        "replayed": replayed,
    }


def _idempotent_existing(key, source, request_type, *, for_update=False):
    rows = frappe.db.sql(
        """
        SELECT name, source, request_type, status, requested_identity, target_zalo_user,
               operation_result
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


def _save_terminal(
    document,
    *,
    status,
    result=None,
    rejection_reason=None,
    processed_by=None,
    processed_zalo_user=None,
):
    document.status = status
    document.processed_by = processed_by or frappe.session.user
    document.processed_zalo_user = processed_zalo_user or ""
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


def _write_completion_evidence(document, action, operation_result, *, actor=None, actor_zalo_user=None):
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
            actor=actor,
            actor_zalo_user=actor_zalo_user,
        )
    version = latest_undo(document.name)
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
        dedupe_key=f"{version}:approved:{document.target_zalo_user}" if version else None,
    )


def _run_supplement(document, *, actor=None, actor_zalo_user=None, after_cutoff=None):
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
        # Persist timing at the financial transition.  A later session-status
        # edit must not rewrite whether a direct adjustment happened in time.
        "after_cutoff": bool(document.source == "User Request" if after_cutoff is None else after_cutoff),
    }
    _save_terminal(
        document,
        status="Approved",
        result=result,
        processed_by=actor,
        processed_zalo_user=actor_zalo_user,
    )
    _write_completion_evidence(
        document,
        "Supplement Approved",
        result,
        actor=actor,
        actor_zalo_user=actor_zalo_user,
    )
    return result


def _supersede_pending_cancellations(*, order_names, actor_request, actor=None, actor_zalo_user=None):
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
        _save_terminal(
            pending,
            status="Superseded",
            result=result,
            processed_by=actor,
            processed_zalo_user=actor_zalo_user,
        )
        write_audit(
            action="Cancellation Request Superseded",
            outcome="Superseded",
            session=pending.session,
            target_zalo_user=pending.target_zalo_user,
            request=pending.name,
            idempotency_key=pending.idempotency_key,
            details=result,
            actor=actor,
            actor_zalo_user=actor_zalo_user,
        )
        enqueue_mock_notification(
            event="lunch_adjustment_superseded",
            request=pending.name,
            recipient_zalo_user=pending.target_zalo_user,
            payload={"request": pending.name, "status": "Superseded", "result": result},
        )


def _run_cancellation(
    document,
    *,
    supersede_related=False,
    locked_orders=None,
    actor=None,
    actor_zalo_user=None,
):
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
        "after_cutoff": True,
    }
    _save_terminal(
        document,
        status="Approved",
        result=result,
        processed_by=actor,
        processed_zalo_user=actor_zalo_user,
    )
    _write_completion_evidence(
        document,
        "Cancellation Approved",
        result,
        actor=actor,
        actor_zalo_user=actor_zalo_user,
    )
    if supersede_related:
        _supersede_pending_cancellations(
            order_names=order_names,
            actor_request=document,
            actor=actor,
            actor_zalo_user=actor_zalo_user,
        )
    return result


@frappe.whitelist(allow_guest=True)
def submit_supplement_request(session, menu_item, quantity, idempotency_key, reason=None):
    """Create a pending user request without creating orders or transactions."""

    require_lunch_extensions_enabled()
    principal = get_current_requester_principal(required=True)
    require_extension_mutation_security(principal)
    key = _require_idempotency_key(idempotency_key)
    existing = _idempotent_existing(key, "User Request", "Supplement")
    if existing:
        if existing.target_zalo_user != principal.zalo_user:
            frappe.throw("Idempotency key không thuộc về danh tính hiện tại.", frappe.PermissionError)
        return _response(existing, replayed=True)

    session = resolve_session_reference(session, principal)
    menu_item = resolve_reference(menu_item, "menu", principal, session=session)
    session_doc = get_session_or_throw(session)
    if not session_allows_user_supplement_request(session_doc):
        frappe.throw("Yêu cầu bổ sung của người dùng chỉ nhận sau khi buổi ăn đã đóng hoặc hết hạn đăng ký.")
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
            target_zalo_user=principal.zalo_user,
            menu_item=menu_item,
            quantity=quantity,
            reason=(reason or "").strip(),
            requested_identity=None,
            requested_vote_auth_session=principal.vote_session,
            requested_at=now(),
        )
        write_audit(
            action="Supplement Requested",
            outcome="Succeeded",
            session=document.session,
            target_zalo_user=document.target_zalo_user,
            request=document.name,
            idempotency_key=key,
            details={
                "quantity": document.quantity,
                "menu_item": document.menu_item,
                "vote_auth_session": principal.vote_session,
            },
            actor=None,
            actor_zalo_user=principal.zalo_user,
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
        if existing and existing.target_zalo_user == principal.zalo_user:
            return _response(existing, replayed=True)
        raise
    except Exception:
        frappe.db.rollback(save_point=savepoint)
        raise


@frappe.whitelist(allow_guest=True)
def submit_cancellation_request(session, lunch_orders, idempotency_key, reason=None):
    """Create a pending cancellation request for the caller's exact orders."""

    require_lunch_extensions_enabled()
    principal = get_current_requester_principal(required=True)
    require_extension_mutation_security(principal)
    key = _require_idempotency_key(idempotency_key)
    existing = _idempotent_existing(key, "User Request", "Cancellation")
    if existing:
        if existing.target_zalo_user != principal.zalo_user:
            frappe.throw("Idempotency key không thuộc về danh tính hiện tại.", frappe.PermissionError)
        return _response(existing, replayed=True)

    session = resolve_session_reference(session, principal)
    reason = (reason or "").strip()
    if not reason:
        frappe.throw("Cancellation requests require a reason.")
    order_names = [
        resolve_reference(value, "order", principal, session=session)
        for value in _parse_list(lunch_orders, "Lunch Order")
    ]
    savepoint = "lunch_extension_submit_cancel"
    frappe.db.savepoint(savepoint)
    try:
        session_doc = get_session_or_throw(session)
        if not session_is_closed_or_expired(session_doc):
            frappe.throw("Buổi ăn còn Mở; hãy dùng luồng hủy đăng ký hiện có.")
        _assert_same_target_orders(
            order_names=order_names, session=session_doc.name, target_zalo_user=principal.zalo_user
        )
        document = _new_request(
            source="User Request",
            request_type="Cancellation",
            status="Pending",
            idempotency_key=key,
            session=session_doc.name,
            target_zalo_user=principal.zalo_user,
            quantity=len(order_names),
            reason=reason,
            requested_identity=None,
            requested_vote_auth_session=principal.vote_session,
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
            details={"orders": order_names, "vote_auth_session": principal.vote_session},
            actor=None,
            actor_zalo_user=principal.zalo_user,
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
        if existing and existing.target_zalo_user == principal.zalo_user:
            return _response(existing, replayed=True)
        raise
    except Exception:
        frappe.db.rollback(save_point=savepoint)
        raise


@frappe.whitelist(allow_guest=True)
def get_my_adjustment_requests(limit=50, session=None, request_type=None, page=None, page_size=None):
    """Return the caller's readable request timeline for the Vote page.

    Technical request IDs, English enum values and raw financial JSON remain
    server-side.  The client receives only its own requests and presentation
    fields needed for the Vietnamese status cards.
    """

    require_lunch_extensions_enabled()
    principal = get_current_requester_principal(required=True)
    filters = ["request.target_zalo_user = %s", "request.source = 'User Request'"]
    values = [principal.zalo_user]
    if session:
        filters.append("request.session = %s")
        values.append(session)
    if request_type:
        if request_type not in ("Supplement", "Cancellation"):
            frappe.throw("Loại yêu cầu không hợp lệ.")
        filters.append("request.request_type = %s")
        values.append(request_type)
    where = " AND ".join(filters)
    paginated = page is not None or page_size is not None
    if paginated:
        total_records = cint(
            frappe.db.sql(
                "SELECT COUNT(*) FROM `tabLunch Adjustment Request` request WHERE " + where,
                tuple(values),
            )[0][0]
        )
        pager = _read_page(page, page_size, total_records)
        row_values = tuple(values + [pager["page_size"], pager["offset"]])
        page_clause = " LIMIT %s OFFSET %s"
    else:
        # Backward-compatible response for pre-existing isolated extension
        # callers.  New Vote UI always asks for the explicit backend page.
        pager = None
        row_values = tuple(values + [min(max(cint(limit), 1), 100)])
        page_clause = " LIMIT %s"
    rows = frappe.db.sql(
        """
        SELECT
            request.request_type, request.status, request.session, request.quantity,
            request.reason, request.requested_at, request.processed_at,
            request.rejection_reason, request.operation_result, request.menu_item,
            session.date AS meal_date, session.session_name,
            menu.item_name AS menu_item_name,
            EXISTS(SELECT 1 FROM `tabLunch Adjustment Undo` reversal WHERE reversal.adjustment_request = request.name) AS has_undo,
            COALESCE(
                NULLIF(processor_zalo.full_name, ''),
                NULLIF(processor_zalo.real_name, ''),
                processor.full_name,
                processor.name
            ) AS processor_name
        FROM `tabLunch Adjustment Request` request
        LEFT JOIN `tabLunch Session` session ON session.name = request.session
        LEFT JOIN `tabLunch Menu Item` menu ON menu.name = request.menu_item
        LEFT JOIN `tabUser` processor ON processor.name = request.processed_by
        LEFT JOIN `tabZalo User Map` processor_zalo ON processor_zalo.name = request.processed_zalo_user
        WHERE {where}
        ORDER BY request.requested_at DESC, request.name DESC
        """.format(where=where) + page_clause,
        row_values,
        as_dict=True,
    )
    request_labels = {"Supplement": "Yêu cầu bổ sung", "Cancellation": "Yêu cầu hủy"}
    status_labels = {
        "Pending": "Chờ duyệt",
        "Approved": "Đã duyệt",
        "Rejected": "Đã từ chối",
        "Superseded": "Không còn hiệu lực",
    }
    result = []
    for row in rows:
        operation = _result_value(row)
        summary = ""
        actual_quantity = cint(operation.get("quantity") or row.quantity)
        refund_amount = 0
        if row.status == "Approved" and row.request_type == "Supplement":
            summary = f"Đã bổ sung thực tế {actual_quantity} suất ăn."
        elif row.status == "Approved" and row.request_type == "Cancellation":
            actual_quantity = len(operation.get("orders") or []) or cint(row.quantity)
            refund_amount = sum(abs(float(value or 0)) for value in operation.get("refund_amounts") or [])
            summary = f"Đã hủy {actual_quantity} suất ăn"
            if refund_amount:
                summary += f" và hoàn {refund_amount:,.0f} VNĐ"
            summary += "."
        result.append(
            {
                "request_type": row.request_type,
                "request_label": request_labels.get(row.request_type, "Yêu cầu điều chỉnh"),
                "status": row.status,
                "status_label": status_labels.get(row.status, row.status),
                "quantity": cint(row.quantity),
                "actual_quantity": actual_quantity if row.status == "Approved" else None,
                "refund_amount": refund_amount if row.status == "Approved" and row.request_type == "Cancellation" else None,
                "meal_date": str(row.meal_date or ""),
                "session_name": row.session_name or "",
                "menu_item_name": row.menu_item_name or "",
                "requested_at": format_datetime(row.requested_at, "dd/MM/yyyy HH:mm") if row.requested_at else "",
                "reason": row.reason or "",
                "processor_name": row.processor_name or "",
                "processed_at": format_datetime(row.processed_at, "dd/MM/yyyy HH:mm") if row.processed_at else "",
                "rejection_reason": row.rejection_reason or "",
                "result_summary": summary,
                "has_undo": bool(row.has_undo),
            }
        )
    if not paginated:
        return result

    summary_rows = frappe.db.sql(
        """
        SELECT request.request_type, request.status, COUNT(*) AS count
        FROM `tabLunch Adjustment Request` request
        WHERE {where}
        GROUP BY request.request_type, request.status
        """.format(where=where),
        tuple(values),
        as_dict=True,
    )
    summary = {"Supplement": {"total": 0, "statuses": {}}, "Cancellation": {"total": 0, "statuses": {}}}
    for item in summary_rows:
        bucket = summary.setdefault(item.request_type, {"total": 0, "statuses": {}})
        count = cint(item.count)
        bucket["total"] += count
        bucket["statuses"][item.status] = count
    return {"success": True, "data": result, "pagination": pager, "summary": summary}


@frappe.whitelist(allow_guest=True)
def get_extension_capability():
    """Expose only safe UI capability flags for the isolated vote widget."""

    if not lunch_extensions_enabled():
        return {"enabled": False, "authenticated": False, "can_request": False, "can_manage": False}
    principal = get_current_requester_principal(required=False)
    can_request = bool(principal)
    can_manage = can_manage_lunch_extensions()
    return {
        "enabled": True,
        "authenticated": bool(principal),
        "can_request": can_request,
        "can_manage": can_manage,
    }


@frappe.whitelist(allow_guest=True)
def get_my_session_request_capability(session):
    """Return the server-authoritative post-cutoff supplement availability.

    This read-only endpoint is identity-bound, does not accept a URL zalo_id,
    and intentionally does not require that the requester already has an
    order.  The mutation endpoint repeats the same validation.
    """

    require_lunch_extensions_enabled()
    principal = get_current_requester_principal(required=True)
    session = resolve_session_reference(session, principal)
    session_doc = get_session_or_throw(session)
    return {
        "success": True,
        "session_status": session_doc.status,
        "can_request_supplement": session_allows_user_supplement_request(session_doc),
    }


@frappe.whitelist(allow_guest=True)
def get_session_menu_items(session):
    """Read session menu through the extension's verified-Vote boundary.

    The supplement dialog needs the authoritative menu item identifier, but it
    obtains it through this extension endpoint. The verified Vote principal is
    required even though this operation is read-only, so a URL ``zalo_id``
    never becomes an authorization input.
    """

    require_lunch_extensions_enabled()
    principal = get_current_requester_principal(required=True)
    session = resolve_session_reference(session, principal)
    session_doc = get_session_or_throw(session)
    return {
        "success": True,
        "session_name": session_doc.session_name or "Buổi ăn",
        "meal_date": str(session_doc.date or ""),
        "data": [
            {
                "menu_ref": issue_reference("menu", row.name, principal, session=session_doc.name),
                "item_name": row.item_name or "Suất ăn",
                "price": row.price,
            }
            for row in list_session_menu_items(session_doc.name)
        ],
    }


@frappe.whitelist(allow_guest=True)
def get_my_cancellable_orders(session):
    """Return only the caller's own active orders after the cutoff."""

    require_lunch_extensions_enabled()
    principal = get_current_requester_principal(required=True)
    session = resolve_session_reference(session, principal)
    session_doc = get_session_or_throw(session)
    if not session_is_closed_or_expired(session_doc):
        # This is a read-only availability lookup used by the isolated vote
        # widget. An Open session simply has no post-deadline orders to show;
        # returning an empty list avoids a framework error modal during normal
        # page rendering. The mutation endpoint still rejects Open sessions.
        return []
    rows = frappe.db.sql(
        """
        SELECT lo.name, lo.menu_item, menu.item_name, lo.created_at,
               meal.date AS meal_date, meal.session_name
        FROM `tabLunch Order` lo
        LEFT JOIN `tabLunch Menu Item` menu ON menu.name = lo.menu_item
        INNER JOIN `tabLunch Session` meal ON meal.name = lo.session
        WHERE lo.session = %s
          AND lo.zalo_user = %s
          AND lo.is_active = 1
        ORDER BY lo.created_at ASC, lo.name ASC
        """,
        (session_doc.name, principal.zalo_user),
        as_dict=True,
    )
    return [
        {
            "order_ref": issue_reference("order", row.name, principal, session=session_doc.name),
            "item_name": row.item_name or "Suất ăn",
            "created_at": str(row.created_at or ""),
            "meal_date": str(row.meal_date or ""),
            "session_name": row.session_name or "",
        }
        for row in rows
    ]


@frappe.whitelist(allow_guest=True)
def admin_direct_supplement(session, menu_item, user_ref, quantity, idempotency_key, reason=None):
    """Kitchen/System administrator supplement; valid for Open or Closed sessions."""

    require_lunch_extensions_enabled()
    _begin_read_committed_financial_mutation()
    manager = require_lunch_manager()
    require_extension_mutation_security(manager)
    key = _require_idempotency_key(idempotency_key)
    existing = _idempotent_existing(key, "Admin Direct", "Supplement")
    if existing:
        return _response(existing, replayed=True)
    session = resolve_session_reference(session, manager)
    menu_item = resolve_reference(menu_item, "menu", manager, session=session)
    zalo_user = resolve_reference(user_ref, "user", manager)
    if not session or not menu_item or not zalo_user:
        frappe.throw("Thiếu buổi ăn, món ăn hoặc người dùng Zalo.")

    savepoint = "lunch_extension_direct_supplement"
    frappe.db.savepoint(savepoint)
    try:
        session_doc = get_session_or_throw(session)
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
        _run_supplement(
            document,
            actor=None,
            actor_zalo_user=manager.zalo_user,
            after_cutoff=session_is_closed_or_expired(session_doc),
        )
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


@frappe.whitelist(allow_guest=True)
def admin_direct_cancel(session, user_ref, lunch_orders, idempotency_key, reason=None):
    """Kitchen/System administrator direct cancellation after close/deadline."""

    require_lunch_extensions_enabled()
    _begin_read_committed_financial_mutation()
    manager = require_lunch_manager()
    require_extension_mutation_security(manager)
    key = _require_idempotency_key(idempotency_key)
    existing = _idempotent_existing(key, "Admin Direct", "Cancellation")
    if existing:
        return _response(existing, replayed=True)
    session = resolve_session_reference(session, manager)
    zalo_user = resolve_reference(user_ref, "user", manager)
    order_names = [
        resolve_reference(value, "order", manager, session=session)
        for value in _parse_list(lunch_orders, "Lunch Order")
    ]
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
        _run_cancellation(
            document,
            supersede_related=True,
            actor=None,
            actor_zalo_user=manager.zalo_user,
        )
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


@frappe.whitelist(allow_guest=True)
def admin_list_pending_adjustment_requests(session=None, limit=100, request_type=None, page=None, page_size=None):
    """List pending user requests, optionally scoped by the current Vote session.

    The manager Vote panel is about one meal.  Filtering after an arbitrary
    global ``LIMIT`` can hide that meal as QA/history grows, and can make an
    already-open batch dialog appear to lose unrelated selected rows.  The
    optional argument keeps the Desk caller backward compatible while letting
    Vote query its server-authoritative session directly.
    """

    require_lunch_extensions_enabled()
    manager = require_lunch_manager()
    if session:
        session = resolve_session_reference(session, manager)
    where = ["request.source = 'User Request'", "request.status = 'Pending'"]
    values = []
    if session:
        where.append("request.session = %s")
        values.append(session)
    if request_type:
        if request_type not in ("Supplement", "Cancellation"):
            frappe.throw("Loại yêu cầu không hợp lệ.")
        where.append("request.request_type = %s")
        values.append(request_type)
    where_sql = " AND ".join(where)
    paginated = page is not None or page_size is not None
    if paginated:
        total_records = cint(
            frappe.db.sql(
                "SELECT COUNT(*) FROM `tabLunch Adjustment Request` request WHERE " + where_sql,
                tuple(values),
            )[0][0]
        )
        pager = _read_page(page, page_size, total_records)
        query_values = tuple(values + [pager["page_size"], pager["offset"]])
        page_clause = " LIMIT %s OFFSET %s"
    else:
        pager = None
        query_values = tuple(values + [min(max(cint(limit), 1), 200)])
        page_clause = " LIMIT %s"
    rows = frappe.db.sql(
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
            meal_session.date AS meal_date, meal_session.session_name,
            (SELECT reversal.name FROM `tabLunch Adjustment Undo` reversal
             WHERE reversal.adjustment_request = request.name ORDER BY reversal.creation DESC, reversal.name DESC LIMIT 1) AS decision_version,
            GROUP_CONCAT(request_order.lunch_order ORDER BY request_order.idx SEPARATOR ',')
                AS selected_orders
        FROM `tabLunch Adjustment Request` request
        LEFT JOIN `tabZalo User Map` user_map ON user_map.name = request.target_zalo_user
        LEFT JOIN `tabLunch Menu Item` menu ON menu.name = request.menu_item
        LEFT JOIN `tabLunch Session` meal_session ON meal_session.name = request.session
        LEFT JOIN `tabLunch Adjustment Request Order` request_order
            ON request_order.parent = request.name
        WHERE {where}
        GROUP BY
            request.name, request.request_type, request.session, request.target_zalo_user,
            user_map.full_name, user_map.real_name, request.menu_item, menu.item_name,
            request.quantity, request.reason, request.requested_at, meal_session.date, meal_session.session_name
        ORDER BY request.requested_at ASC, request.name ASC
        """.format(where=where_sql) + page_clause,
        query_values,
        as_dict=True,
    )
    presentation_rows = [
        {
            "request_ref": issue_reference("request", row.name, manager),
            "decision_version": (
                issue_reference("undo", row.decision_version, manager)
                if row.decision_version else None
            ),
            "request_type": row.request_type,
            "full_name": row.full_name or "",
            "real_name": row.real_name or "",
            "menu_item_name": row.menu_item_name or "",
            "quantity": cint(row.quantity),
            "reason": row.reason or "",
            "requested_at": str(row.requested_at or ""),
            "meal_date": str(row.meal_date or ""),
            "session_name": row.session_name or "",
        }
        for row in rows
    ]
    if not paginated:
        return presentation_rows
    summary_where = ["request.source = 'User Request'", "request.status = 'Pending'"]
    summary_values = []
    if session:
        summary_where.append("request.session = %s")
        summary_values.append(session)
    summary_rows = frappe.db.sql(
        """
        SELECT request.request_type, COUNT(*) AS request_count, COALESCE(SUM(request.quantity), 0) AS serving_count
        FROM `tabLunch Adjustment Request` request
        WHERE {where}
        GROUP BY request.request_type
        """.format(where=" AND ".join(summary_where)),
        tuple(summary_values),
        as_dict=True,
    )
    summary = {
        "Supplement": {"request_count": 0, "serving_count": 0},
        "Cancellation": {"request_count": 0, "serving_count": 0},
    }
    for item in summary_rows:
        summary[item.request_type] = {
            "request_count": cint(item.request_count),
            "serving_count": cint(item.serving_count),
        }
    return {"success": True, "data": presentation_rows, "pagination": pager, "summary": summary}


@frappe.whitelist(allow_guest=True)
def admin_get_adjustment_history(
    session,
    limit=100,
    request_page=None,
    request_page_size=None,
    audit_page=None,
    audit_page_size=None,
):
    """Return a manager-only, read-only history for one Lunch Session.

    The Vote page is also used by managers who intentionally do not have a
    Frappe Desk session.  This endpoint exposes the same request/audit
    evidence they need to operate the extension, protected by the active
    Zalo User Map role and never returns Wallet balances or raw
    financial payloads.
    """

    require_lunch_extensions_enabled()
    manager = require_lunch_manager()
    session = resolve_session_reference(session, manager)
    if not frappe.db.exists("Lunch Session", session):
        frappe.throw("Không tìm thấy buổi ăn.")
    paginated = any(value is not None for value in (request_page, request_page_size, audit_page, audit_page_size))
    if paginated:
        request_total = cint(
            frappe.db.sql(
                """
                SELECT
                    (SELECT COUNT(*) FROM `tabLunch Adjustment Request` WHERE session = %s AND status != 'Pending')
                    + (SELECT COUNT(*) FROM `tabLunch Adjustment Undo` reversal
                       JOIN `tabLunch Adjustment Request` request ON request.name = reversal.adjustment_request
                       WHERE request.session = %s AND request.source = 'User Request')
                """,
                (session, session),
            )[0][0]
        )
        audit_total = cint(
            frappe.db.sql(
                "SELECT COUNT(*) FROM `tabLunch Adjustment Audit Log` WHERE session = %s",
                (session,),
            )[0][0]
        )
        request_pager = _read_page(request_page, request_page_size, request_total)
        audit_pager = _read_page(audit_page, audit_page_size, audit_total)
        request_limit = request_pager["page_size"]
        request_offset = request_pager["offset"]
        audit_limit = audit_pager["page_size"]
        audit_offset = audit_pager["offset"]
    else:
        request_pager = audit_pager = None
        request_limit = audit_limit = min(max(cint(limit), 1), 200)
        request_offset = audit_offset = 0

    requests = frappe.db.sql(
        """
        WITH decisions AS (
            SELECT r.name, r.status, r.processed_by, r.processed_zalo_user, r.processed_at,
                   r.rejection_reason, r.operation_result, reversal.name AS undo_name
            FROM `tabLunch Adjustment Request` r
            LEFT JOIN `tabLunch Adjustment Undo` reversal ON reversal.adjustment_request = r.name AND r.source = 'Admin Direct'
            WHERE r.session = %s AND r.status != 'Pending'
            UNION ALL
            SELECT r.name, reversal.original_status, NULL, reversal.original_actor, reversal.original_processed_at,
                   reversal.original_rejection_reason, reversal.original_result, reversal.name
            FROM `tabLunch Adjustment Undo` reversal
            JOIN `tabLunch Adjustment Request` r ON r.name = reversal.adjustment_request
            WHERE r.session = %s AND r.source = 'User Request'
        )
        SELECT
            request.name, request.session, request.target_zalo_user,
            request.source,
            request.request_type,
            decision.status, decision.undo_name,
            request.quantity,
            request.reason,
            request.requested_at,
            decision.processed_by,
            decision.processed_zalo_user,
            decision.processed_at,
            decision.rejection_reason,
            decision.operation_result,
            meal_session.date AS meal_date, meal_session.session_name,
            user_map.full_name,
            user_map.real_name,
            COALESCE(
                NULLIF(processor_zalo.full_name, ''),
                NULLIF(processor_zalo.real_name, ''),
                processor.full_name,
                processor.name
            ) AS processor_name,
            menu.item_name AS menu_item_name,
            GROUP_CONCAT(request_order.lunch_order ORDER BY request_order.idx SEPARATOR ',')
                AS selected_orders
        FROM decisions decision
        JOIN `tabLunch Adjustment Request` request ON request.name = decision.name
        LEFT JOIN `tabZalo User Map` user_map ON user_map.name = request.target_zalo_user
        LEFT JOIN `tabZalo User Map` processor_zalo ON processor_zalo.name = decision.processed_zalo_user
        LEFT JOIN `tabUser` processor ON processor.name = decision.processed_by
        LEFT JOIN `tabLunch Menu Item` menu ON menu.name = request.menu_item
        LEFT JOIN `tabLunch Session` meal_session ON meal_session.name = request.session
        LEFT JOIN `tabLunch Adjustment Request Order` request_order
            ON request_order.parent = request.name
        GROUP BY
            request.name, request.session, request.target_zalo_user, request.source, request.request_type,
            decision.status, decision.undo_name,
            request.quantity, request.reason, request.requested_at,
            decision.processed_by, decision.processed_zalo_user, decision.processed_at, decision.rejection_reason,
            decision.operation_result,
            user_map.full_name, user_map.real_name,
            processor_zalo.full_name, processor_zalo.real_name, processor.full_name, processor.name,
            menu.item_name, meal_session.date, meal_session.session_name
        ORDER BY COALESCE(decision.processed_at, request.requested_at) DESC, request.name DESC, decision.undo_name DESC
        LIMIT %s OFFSET %s
        """,
        (session, session, request_limit, request_offset),
        as_dict=True,
    )
    audit = frappe.db.sql(
        """
        SELECT
            audit.name,
            audit.action,
            audit.outcome,
            audit.actor,
            audit.actor_zalo_user,
            audit.adjustment_request,
            audit.lunch_order,
            audit.transaction,
            audit.occurred_at,
            CASE WHEN audit.action = 'Adjustment Undone'
                 THEN JSON_UNQUOTE(JSON_EXTRACT(audit.details, '$.reason')) ELSE NULL END AS reason,
            user_map.full_name,
            user_map.real_name,
            COALESCE(
                NULLIF(actor_zalo.full_name, ''),
                NULLIF(actor_zalo.real_name, ''),
                actor_user.full_name,
                actor_user.name
            ) AS actor_name
        FROM `tabLunch Adjustment Audit Log` audit
        LEFT JOIN `tabZalo User Map` user_map ON user_map.name = audit.target_zalo_user
        LEFT JOIN `tabZalo User Map` actor_zalo ON actor_zalo.name = audit.actor_zalo_user
        LEFT JOIN `tabUser` actor_user ON actor_user.name = audit.actor
        WHERE audit.session = %s
        ORDER BY audit.occurred_at DESC, audit.name DESC
        LIMIT %s OFFSET %s
        """,
        (session, audit_limit, audit_offset),
        as_dict=True,
    )
    presentation_requests = []
    for row in requests:
        undo_action = describe_history_action(manager, row)
        if undo_action and undo_action.get("original_audit"):
            original_audit = undo_action.pop("original_audit")
            undo_action["original_audit_ref"] = issue_reference(
                "audit", original_audit, manager, session=session
            )
        presentation_requests.append({
            "source": row.source,
            "request_type": row.request_type,
            "status": row.status,
            "quantity": cint(row.quantity),
            "reason": row.reason or "",
            "requested_at": str(row.requested_at or ""),
            "processed_at": str(row.processed_at or ""),
            "rejection_reason": row.rejection_reason or "",
            "meal_date": str(row.meal_date or ""),
            "session_name": row.session_name or "",
            "full_name": row.full_name or "",
            "real_name": row.real_name or "",
            "processor_name": row.processor_name or "",
            "menu_item_name": row.menu_item_name or "",
            "financial_summary": _history_financial_summary(row.operation_result, row.request_type),
            "undo_action": undo_action,
        })
    presentation_audit = [
        {
            "action": row.action,
            "outcome": row.outcome,
            "occurred_at": str(row.occurred_at or ""),
            "reason": row.reason or "",
            "full_name": row.full_name or "",
            "real_name": row.real_name or "",
            "actor_name": row.actor_name or "",
        }
        for row in audit
    ]
    response = {"success": True, "requests": presentation_requests, "audit": presentation_audit}
    if paginated:
        response["request_pagination"] = request_pager
        response["audit_pagination"] = audit_pager
    return response


@frappe.whitelist(allow_guest=True)
def admin_decide_adjustment_request(request, decision, rejection_reason=None, decision_version=None):
    """Approve or reject a pending user request under one row lock."""

    require_lunch_extensions_enabled()
    _begin_read_committed_financial_mutation()
    manager = require_lunch_manager()
    require_extension_mutation_security(manager)
    request = resolve_reference(request, "request", manager)
    if decision_version:
        decision_version = resolve_reference(decision_version, "undo", manager)
    decision = (decision or "").strip().lower()
    if decision not in ("approve", "reject"):
        frappe.throw("Decision phải là approve hoặc reject.")

    savepoint = "lunch_extension_decide_request"
    frappe.db.savepoint(savepoint)
    try:
        # Approval and direct cancellation lock Orders before the Request.
        # Rejection only changes the Request, even if its Orders are inactive.
        initial_document = frappe.get_doc("Lunch Adjustment Request", request)
        if initial_document.source != "User Request":
            frappe.throw("Chỉ có thể duyệt yêu cầu do người dùng gửi.")
        if initial_document.status in ("Approved", "Rejected", "Superseded"):
            return _response(initial_document, replayed=True)
        locked_orders = None
        if decision == "approve" and initial_document.request_type == "Cancellation":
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
        version = latest_undo(document.name)
        if (decision_version or None) != version:
            frappe.throw("Yêu cầu đã được mở lại. Hãy tải lại danh sách trước khi xử lý.")

        if decision == "reject":
            reason = (rejection_reason or "").strip()
            if not reason:
                frappe.throw("Bắt buộc nhập lý do từ chối.")
            _save_terminal(
                document,
                status="Rejected",
                result={},
                rejection_reason=reason,
                processed_by=None,
                processed_zalo_user=manager.zalo_user,
            )
            write_audit(
                action=f"{document.request_type} Rejected",
                outcome="Rejected",
                session=document.session,
                target_zalo_user=document.target_zalo_user,
                request=document.name,
                idempotency_key=document.idempotency_key,
                details={"reason": reason},
                actor=None,
                actor_zalo_user=manager.zalo_user,
            )
            enqueue_mock_notification(
                event="lunch_adjustment_rejected",
                request=document.name,
                recipient_zalo_user=document.target_zalo_user,
                payload={"request": document.name, "status": "Rejected", "reason": reason},
                dedupe_key=f"{version}:rejected:{document.target_zalo_user}" if version else None,
            )
        elif document.request_type == "Supplement":
            _run_supplement(
                document,
                actor=None,
                actor_zalo_user=manager.zalo_user,
            )
        elif document.request_type == "Cancellation":
            _run_cancellation(
                document,
                locked_orders=locked_orders,
                actor=None,
                actor_zalo_user=manager.zalo_user,
            )
        else:
            frappe.throw("Loại yêu cầu không được hỗ trợ.")
        return _response(document)
    except Exception:
        frappe.db.rollback(save_point=savepoint)
        raise
