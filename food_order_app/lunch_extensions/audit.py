"""Append-only audit records for lunch-order extension actions."""

import json

import frappe
from frappe.utils import now
from food_order_app import person_names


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
    actor=None,
    actor_zalo_user=None,
):
    """Write an immutable audit event in the current database transaction."""

    account=actor or frappe.session.user
    evidence=dict(details or {})
    if "_actor" not in evidence:
        if actor_zalo_user:
            profile=frappe.db.get_value("Zalo User Map",actor_zalo_user,("real_name","full_name"),as_dict=True)
            info=person_names.actor(profile)
        else:
            label=frappe.db.get_value("User",account,"full_name") if account and account!="Guest" else None
            info=person_names.native_actor(account,label)
        evidence["_actor"]=info
    document = frappe.get_doc(
        {
            "doctype": "Lunch Adjustment Audit Log",
            "action": action,
            "outcome": outcome,
            # Vote-only User/Manager actions have no Desk account by design.
            # Keep Guest as the framework-compatible actor and record the
            # separately verified Zalo map for human-readable audit evidence.
            "actor": account,
            "actor_zalo_user": actor_zalo_user,
            "session": session,
            "target_zalo_user": target_zalo_user,
            "adjustment_request": request,
            "lunch_order": lunch_order,
            "transaction": transaction,
            "idempotency_key": idempotency_key,
            "occurred_at": now(),
            "details": json.dumps(evidence, ensure_ascii=False, sort_keys=True),
        }
    )
    document.insert(ignore_permissions=True)
    return document
