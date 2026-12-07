"""Append-only audit records for lunch-order extension actions."""

import json

import frappe
from frappe.utils import now


def write_audit(
    *,
    action,
    outcome,
    session=None,
    target_zalo_user=None,
    request=None,
    lunch_order=None,
    transaction=None,
    idempotency_key=None,
    details=None,
):
    """Write an immutable audit event in the current database transaction."""

    document = frappe.get_doc(
        {
            "doctype": "Lunch Adjustment Audit Log",
            "action": action,
            "outcome": outcome,
            "actor": frappe.session.user,
            "session": session,
            "target_zalo_user": target_zalo_user,
            "adjustment_request": request,
            "lunch_order": lunch_order,
            "transaction": transaction,
            "idempotency_key": idempotency_key,
            "occurred_at": now(),
            "details": json.dumps(details or {}, ensure_ascii=False, sort_keys=True),
        }
    )
    document.insert(ignore_permissions=True)
    return document
