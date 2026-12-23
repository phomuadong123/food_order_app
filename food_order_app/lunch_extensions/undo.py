"""Reverse one verified lunch decision with compensating ledger entries."""

import hashlib
import json
from decimal import Decimal

import frappe
from frappe.utils import cint, getdate, now

from food_order_app.lunch_extensions.audit import write_audit
from food_order_app.lunch_extensions.feature_flags import require_lunch_extensions_enabled
from food_order_app.lunch_extensions.notifications import (
    enqueue_kitchen_manager_notification,
    enqueue_mock_notification,
)
from food_order_app.lunch_extensions.orders import (
    _lock_wallets,
    get_session_menu_price,
    get_session_or_throw,
    session_allows_user_supplement_request,
    session_is_closed_or_expired,
)
from food_order_app.lunch_extensions.permissions import (
    get_current_manager_principal,
    require_extension_mutation_security,
    require_lunch_manager,
)
from food_order_app.lunch_extensions.references import (
    issue_reference,
    resolve_reference,
    resolve_session_reference,
)


UNDO = "Lunch Adjustment Undo"
AUDIT = "Lunch Adjustment Audit Log"
REQUEST = "Lunch Adjustment Request"


def _require(condition, message):
    if not condition:
        frappe.throw(message)


def _original_result(request):
    try:
        result = json.loads(request.operation_result or "{}")
        return result if isinstance(result, dict) else {}
    except (TypeError, ValueError):
        return {}


def decision_anchor(request):
    if request.status not in ("Approved", "Rejected") or not request.processed_zalo_user:
        return None
    action = f"{request.request_type} {request.status}"
    filters = {
        "adjustment_request": request.name,
        "action": action,
        "outcome": "Succeeded" if request.status == "Approved" else "Rejected",
        "session": request.session,
        "target_zalo_user": request.target_zalo_user,
        "actor_zalo_user": request.processed_zalo_user,
    }
    if request.status == "Approved":
        transactions = _original_result(request).get("transactions")
        if not isinstance(transactions, list) or not transactions or not all(isinstance(x, str) for x in transactions):
            return None
        filters["transaction"] = transactions[0]
    return frappe.db.get_value(AUDIT, filters, "name", order_by="creation desc, name desc")


def latest_undo(request):
    return frappe.db.get_value(UNDO, {"adjustment_request": request}, "name", order_by="creation desc, name desc")


def describe_history_action(actor, row):
    if row.undo_name:
        return {"state": "undone"}
    if row.status not in ("Approved", "Rejected") or row.processed_zalo_user != actor.zalo_user:
        return None
    source = decision_anchor(row)
    if not source:
        return {"state": "blocked", "reason": "Thiếu nhật ký của thao tác gốc."}
    try:
        _load_plan(actor, row.session, source)
    except frappe.DoesNotExistError:
        frappe.clear_last_message()
        return {"state": "blocked", "reason": "Không tìm thấy dữ liệu của thao tác gốc."}
    except frappe.ValidationError as error:
        frappe.clear_last_message()
        return {"state": "blocked", "reason": str(error)}
    return {"state": "available", "original_audit": source}


def _confirm_owner(actor, source, session):
    if not source or source.session != session or source.actor_zalo_user != actor.zalo_user:
        frappe.throw("Bạn chỉ có thể hoàn tác thao tác do mình thực hiện trong phiên này.", frappe.PermissionError)


def _load_plan(actor, session, original_audit, *, lock=False):
    source = frappe.db.get_value(
        AUDIT, original_audit, ["name", "session", "adjustment_request", "actor_zalo_user", "creation"], as_dict=True
    )
    _confirm_owner(actor, source, session)
    request = frappe.get_doc(REQUEST, source.adjustment_request)
    meal = get_session_or_throw(session)
    original = _original_result(request)
    approved = request.status == "Approved"
    cancellation = request.request_type == "Cancellation"
    reopen = request.source == "User Request"
    _require(approved or (reopen and request.status == "Rejected"), "Quyết định đã thay đổi. Hãy tải lại lịch sử.")
    _require(
        request.session == session and request.processed_zalo_user == actor.zalo_user
        and decision_anchor(request) == original_audit,
        "Không xác định được quyết định hiện tại. Hãy tải lại lịch sử.",
    )
    selected = [row.lunch_order for row in request.selected_orders]
    names = original.get("orders") if approved else selected
    transaction_ids = original.get("transactions") if approved else []
    _require(
        isinstance(names, list) and all(isinstance(name, str) and name for name in names)
        and isinstance(transaction_ids, list) and all(isinstance(name, str) and name for name in transaction_ids)
        and len(names) == len(set(names)) and len(transaction_ids) == len(set(transaction_ids)),
        "Thiếu thông tin suất ăn hoặc giao dịch gốc.",
    )
    if approved:
        _require(
            len(names) == len(transaction_ids) == cint(request.quantity) > 0
            and (not cancellation or set(names) == set(selected)),
            "Không đối chiếu được các suất ăn với giao dịch gốc.",
        )
    if cancellation:
        _require(bool(names) and session_is_closed_or_expired(meal), "Phiên chưa đóng hoặc không còn suất ăn đủ điều kiện.")
    orders = []
    if names:
        orders = frappe.db.sql(
            """
            SELECT name, session, zalo_user, menu_item, is_active, modified
            FROM `tabLunch Order`
            WHERE name IN %(names)s ORDER BY name
            """ + (" FOR UPDATE" if lock else ""),
            {"names": tuple(names)},
            as_dict=True,
        )
    if lock:
        request = frappe.get_doc(REQUEST, request.name, for_update=True)
    _require(
        not frappe.db.exists(UNDO, {"original_audit": original_audit}) and decision_anchor(request) == original_audit,
        "Thao tác đã được hoàn tác hoặc đã thay đổi. Hãy tải lại lịch sử.",
    )
    _require(
        len(orders) == len(names)
        and all(
            order.session == session and order.zalo_user == request.target_zalo_user
            and bool(order.is_active) == (not approved or not cancellation)
            and (cancellation or order.menu_item == request.menu_item)
            and order.modified <= source.creation
            for order in orders
        ),
        "Suất ăn đã thay đổi hoặc không còn khớp với thao tác gốc.",
    )
    if orders:
        conflicts = frappe.db.sql(
            """
            SELECT pending.name FROM `tabLunch Adjustment Request Order` item
            JOIN `tabLunch Adjustment Request` pending ON pending.name = item.parent
            WHERE item.lunch_order IN %(orders)s AND pending.name != %(request)s
              AND pending.status = 'Pending'
            LIMIT 1
            """,
            {"orders": tuple(names), "request": request.name},
        )
        _require(not conflicts, "Có yêu cầu chờ duyệt khác sử dụng cùng suất ăn.")
    if reopen:
        _require(
            frappe.db.get_value("Zalo User Map", request.target_zalo_user, "is_active"),
            "Tài khoản yêu cầu đã ngừng hoạt động.",
        )
        if not cancellation:
            _require(session_allows_user_supplement_request(meal), "Phiên không còn nhận yêu cầu bổ sung.")
            get_session_menu_price(meal.name, request.menu_item)

    ledger = []
    if approved:
        if lock:
            _lock_wallets([request.target_zalo_user])
        ledger = _verify_ledger(request, orders, names, transaction_ids, cancellation)
    elif cancellation:
        _verify_rejected_cancellation(orders)

    delta = sum((-Decimal(str(entry.amount)) for entry in ledger), Decimal("0"))
    serving_delta = (len(orders) if cancellation else -len(orders)) if approved else 0
    fingerprint = hashlib.sha256(json.dumps([
        original_audit, str(request.modified),
        [(order.name, str(order.modified), order.is_active) for order in orders],
        [(entry.name, str(entry.amount)) for entry in ledger],
        str(meal.modified),
    ], ensure_ascii=False).encode()).hexdigest()
    return frappe._dict(
        request=request, meal=meal, orders=orders, ledger=ledger, reopen=reopen, approved=approved,
        cancellation=cancellation, wallet_delta=delta, servings_delta=serving_delta, version=fingerprint,
        after_cutoff=bool(original.get("after_cutoff", cancellation or reopen or (
            meal.end_date and request.processed_at and request.processed_at >= meal.end_date
        ))),
    )


def _uncompensated_ledger(orders):
    return frappe.db.sql(
        """
        SELECT ledger.name, ledger.reference, ledger.zalo_user, ledger.session,
               ledger.type, ledger.amount, ledger.creation, entry.name AS is_compensation
        FROM `tabTransaction` ledger
        LEFT JOIN `tabLunch Undo Transaction` reversed_entry ON reversed_entry.original_transaction = ledger.name
        LEFT JOIN `tabLunch Undo Transaction` entry ON entry.compensating_transaction = ledger.name
        WHERE ledger.reference IN %(orders)s AND ledger.type IN ('Pay', 'Refund')
          AND reversed_entry.name IS NULL
        ORDER BY ledger.creation, ledger.name
        """,
        {"orders": tuple(order.name for order in orders)},
        as_dict=True,
    )


def _verify_ledger(request, orders, names, transaction_ids, cancellation):
    current = _uncompensated_ledger(orders)
    by_id = {row.name: row for row in current}
    audit_rows = frappe.get_all(AUDIT, filters={
        "adjustment_request": request.name, "session": request.session,
        "actor_zalo_user": request.processed_zalo_user, "target_zalo_user": request.target_zalo_user,
        "action": f"{request.request_type} Approved", "outcome": "Succeeded",
        "transaction": ["in", transaction_ids],
    }, fields=["lunch_order", "transaction"])
    _require(
        len(audit_rows) == len(names)
        and {(row.lunch_order, row.transaction) for row in audit_rows} == set(zip(names, transaction_ids)),
        "Nhật ký gốc thiếu thông tin về suất ăn hoặc giao dịch.",
    )
    verified = []
    for order, transaction_id in zip(names, transaction_ids):
        original = by_id.get(transaction_id)
        effective = [row for row in current if row.reference == order and not row.is_compensation]
        pays = [row for row in effective if row.type == "Pay"]
        refunds = [row for row in effective if row.type == "Refund"]
        _require(
            original and original in effective and original.zalo_user == request.target_zalo_user
            and original.session == request.session and len(pays) == 1 and pays[0].amount < 0
            and (
                (cancellation and refunds == [original] and original.amount == -pays[0].amount)
                or (not cancellation and pays == [original] and not refunds)
            ),
            "Giao dịch gốc đã thay đổi hoặc không thể đối soát chính xác.",
        )
        verified.append(original)
    return verified


def _verify_rejected_cancellation(orders):
    ledger = _uncompensated_ledger(orders)
    for order in orders:
        effective = [row for row in ledger if row.reference == order.name and not row.is_compensation]
        _require(
            len(effective) == 1 and effective[0].type == "Pay" and effective[0].amount < 0
            and effective[0].session == order.session and effective[0].zalo_user == order.zalo_user,
            "Có suất không còn đủ điều kiện hoàn tiền nếu yêu cầu được duyệt lại.",
        )


def _preview(plan, actor):
    request = plan.request
    return {
        "success": True,
        "version_ref": issue_reference("undo_version", plan.version, actor, session=plan.meal.name),
        "meal_date": str(getdate(plan.meal.date)), "session_name": plan.meal.session_name,
        "target_name": frappe.db.get_value("Zalo User Map", request.target_zalo_user, "full_name"),
        "processor_name": frappe.db.get_value("Zalo User Map", request.processed_zalo_user, "full_name"),
        "processed_at": str(request.processed_at),
        "request_type": request.request_type, "source": request.source,
        "original_status": request.status, "quantity": cint(request.quantity),
        "status_after": "Pending" if plan.reopen else "Undone",
        "wallet_delta": float(plan.wallet_delta),
        "servings_delta": plan.servings_delta,
    }


@frappe.whitelist(allow_guest=True)
def preview_undo(session, original_audit_ref):
    require_lunch_extensions_enabled()
    actor = get_current_manager_principal()
    if not actor:
        frappe.throw("Không có quyền hoàn tác.", frappe.PermissionError)
    session = resolve_session_reference(session, actor)
    original_audit = resolve_reference(original_audit_ref, "audit", actor, session=session)
    return _preview(_load_plan(actor, session, original_audit), actor)


@frappe.whitelist(allow_guest=True)
def undo_adjustment(session, original_audit_ref, version_ref, reason, idempotency_key):
    from food_order_app.lunch_extensions.requests import (
        _begin_read_committed_financial_mutation,
        _require_idempotency_key,
    )

    require_lunch_extensions_enabled()
    _begin_read_committed_financial_mutation()
    actor = require_lunch_manager()
    require_extension_mutation_security(actor)
    session = resolve_session_reference(session, actor)
    original_audit = resolve_reference(original_audit_ref, "audit", actor, session=session)
    version = resolve_reference(version_ref, "undo_version", actor, session=session)
    _confirm_owner(actor, frappe.db.get_value(AUDIT, original_audit, ["session", "actor_zalo_user"], as_dict=True), session)
    key = _require_idempotency_key(idempotency_key)
    reason = (reason or "").strip()
    _require(0 < len(reason) <= 1000, "Nhập lý do hoàn tác từ 1 đến 1.000 ký tự.")
    existing = frappe.db.get_value(UNDO, {"idempotency_key": key}, ["name", "original_audit", "actor_zalo_user"], as_dict=True)
    if existing:
        _require(existing.original_audit == original_audit and existing.actor_zalo_user == actor.zalo_user,
                 "Khóa gửi lại đã được dùng cho một thao tác khác.")
        return {"success": True, "replayed": True}

    savepoint = "lunch_adjustment_undo"
    frappe.db.savepoint(savepoint)
    try:
        plan = _load_plan(actor, session, original_audit, lock=True)
        _require(plan.version == version, "Dữ liệu đã thay đổi. Hãy tải lại lịch sử trước khi hoàn tác.")
        return _apply_undo(plan, actor, original_audit, key, reason)
    except Exception:
        frappe.db.rollback(save_point=savepoint)
        raise


def _apply_undo(plan, actor, original_audit, key, reason):
    request = plan.request
    original_status = request.status
    undo = frappe.get_doc({
        "doctype": UNDO,
        "original_audit": original_audit,
        "adjustment_request": request.name,
        "actor_zalo_user": actor.zalo_user,
        "idempotency_key": key,
        "original_status": original_status,
        "original_processed_at": request.processed_at,
        "original_actor": request.processed_zalo_user,
        "original_result": json.dumps({
            key: value for key, value in _original_result(request).items()
            if key not in ("wallet_balance", "wallet_balances")
        }, ensure_ascii=False, sort_keys=True),
        "original_rejection_reason": request.rejection_reason,
        "reason": reason,
        "wallet_delta": plan.wallet_delta,
        "servings_delta": plan.servings_delta,
        "after_cutoff": plan.after_cutoff,
    })
    for entry in plan.ledger:
        frappe.db.set_value("Lunch Order", entry.reference, "is_active", int(plan.cancellation))
        compensation = frappe.get_doc({
            "doctype": "Transaction", "type": "Pay" if plan.cancellation else "Refund",
            "amount": -entry.amount, "reference": entry.reference,
            "session": request.session, "zalo_user": request.target_zalo_user, "date": now(),
            "description": f"Hoàn tác thao tác {original_audit} · giao dịch gốc {entry.name}",
        }).insert(ignore_permissions=True)
        undo.append("transactions", {
            "lunch_order": entry.reference, "original_transaction": entry.name,
            "compensating_transaction": compensation.name,
        })
    undo.flags.record_lunch_undo = True
    undo.insert(ignore_permissions=True)
    if plan.reopen:
        request.flags.reopen_from_undo = undo.name
        request.status = "Pending"
        for fieldname in ("processed_at", "processed_by", "processed_zalo_user", "rejection_reason", "operation_result"):
            request.set(fieldname, None)
        request.save(ignore_permissions=True)
    write_audit(
        action="Adjustment Undone", outcome="Succeeded", request=request.name,
        session=request.session, target_zalo_user=request.target_zalo_user,
        actor_zalo_user=actor.zalo_user, idempotency_key=key,
        details={
            "undo": undo.name, "original_audit": original_audit, "original_status": original_status,
            "original_actor": undo.original_actor, "original_processed_at": str(undo.original_processed_at),
            "request_type": request.request_type, "source": request.source, "reason": reason,
            "meal_date": str(plan.meal.date), "orders": [row.name for row in plan.orders],
            "status_after": request.status if plan.reopen else "Undone",
            "quantity": cint(request.quantity), "servings_delta": plan.servings_delta,
            "wallet_delta": str(plan.wallet_delta),
            "transactions": [
                [row.original_transaction, row.compensating_transaction] for row in undo.transactions
            ],
        },
    )
    payload = {"reason": reason, "wallet_delta": float(plan.wallet_delta), "undo": undo.name}
    enqueue_mock_notification(
        event="lunch_adjustment_undone", request=request.name, recipient_zalo_user=request.target_zalo_user,
        payload=payload, dedupe_key=f"{undo.name}:undone:{request.target_zalo_user}",
    )
    if plan.reopen:
        enqueue_kitchen_manager_notification(
            event="lunch_adjustment_pending_reopened", request=request.name, payload=payload,
            dedupe_prefix=undo.name,
        )
    return {"success": True, "replayed": False, "message": "Đã hoàn tác thao tác."}
