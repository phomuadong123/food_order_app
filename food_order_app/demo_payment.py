"""Wallet operations limited to the synthetic accounts."""

import re

import frappe
from frappe.utils import flt, now_datetime

from food_order_app.conference import access
from food_order_app.demo_access import _deny
from food_order_app.demo_fixtures import PEOPLE
from food_order_app.lunch_extensions.vote_auth import require_vote_csrf
from food_order_app.lunch_extensions.orders import _lock_wallets

MARKER = "Giao dịch trải nghiệm"


RUN_PREFIX = MARKER + " | run:"
RUN_KEY = re.compile(r"[a-f0-9]{16,64}")


def _run_marker(value):
    if isinstance(value, str) and RUN_KEY.fullmatch(value):
        return value
    return None


def _bank_info(test_run=None):
    return RUN_PREFIX + test_run if test_run else MARKER


def _remove_test_requests(requests):
    # Re-read the previously authorized candidate set under request locks.
    # A Pending request might have been approved since the initial list read.
    locked = []
    for candidate in sorted(requests, key=lambda row: row.name):
        payment = frappe.get_doc("Payment Request", candidate.name, for_update=True)
        if (payment.user != candidate.user or payment.bank_info != candidate.bank_info
                or not str(payment.bank_info).startswith(RUN_PREFIX)
                or payment.status not in ("Pending", "Approved", "Rejected")
                or (payment.status == "Approved") != bool(payment.transaction_id)):
            _deny()
        locked.append(payment)

    credited = [payment for payment in locked if payment.transaction_id]
    ids = [payment.transaction_id for payment in credited]
    if len(set(ids)) != len(ids):
        _deny()
    # Acquire all wallet locks in their stable user order before any ledger
    # locks. Reconcile the entire credit set before changing any wallet.
    wallets = _lock_wallets([payment.user for payment in credited]) if credited else {}
    transactions = []
    for payment in sorted(credited, key=lambda row: row.transaction_id):
        transaction = frappe.get_doc("Transaction", payment.transaction_id, for_update=True)
        if (transaction.zalo_user != payment.user or transaction.type != "Deposit"
                or flt(transaction.amount) <= 0 or flt(transaction.amount) != flt(payment.amount)):
            _deny()
        transactions.append((payment, transaction))

    for payment, transaction in transactions:
        wallet = frappe.get_doc("Lunch Wallet", wallets[payment.user].name, for_update=True)
        wallet.balance = flt(wallet.balance) - flt(transaction.amount)
        wallet.updated_at = now_datetime()
        wallet.save(ignore_permissions=True)
        frappe.delete_doc("Transaction", transaction.name, ignore_permissions=True)
    for payment in locked:
        frappe.delete_doc("Payment Request", payment.name, ignore_permissions=True)
    return {"removed": len(locked), "restored_transactions": len(transactions)}

def _account():
    entry = frappe.flags.vptutq_presentation
    if not entry or entry["scope"] not in ("daily", "payment"):
        _deny()
    return entry


def _wallet_users(entry):
    if entry.get("qa_only"):
        user = access.profile(entry.get("qa_wallet_user"))
        if (access.eligible(user) and access.role(user) == "User"
                and re.fullmatch(r"vptutq-qa-wallet-[a-f0-9]{8}", user.zalo_id)):
            return [user.name]
        return []
    profiles = frappe.get_all(access.MAP, filters={"zalo_id": ["in", [f"vptutq-tn-com-{key}" for key, *_ in PEOPLE]]},
                              pluck="name")
    return profiles


@frappe.whitelist(allow_guest=True, methods=["GET"])
def read_wallet():
    entry = _account()
    if entry.get("approve"):
        users = _wallet_users(entry)
    else:
        if entry.get("qa_only") and entry["user"] not in _wallet_users(entry):
            _deny()
        users = [entry["user"]]
    rows = frappe.get_all("Payment Request", filters={"user": ["in", users], "bank_info": ["like", MARKER + "%"]},
                         fields=["name", "full_name", "amount", "status", "creation"],
                         order_by="creation desc", limit=60)
    return dict(person=entry["account"], approve=bool(entry.get("approve")), requests=rows,
                balance=frappe.db.get_value("Lunch Wallet", {"zalo_user": entry["user"]}, "balance"),
                transactions=frappe.get_all("Transaction", filters={"zalo_user": entry["user"]},
                                            fields=["amount", "type", "description", "creation"],
                                            order_by="creation desc", limit=30))


@frappe.whitelist(allow_guest=True, methods=["POST"])
def request_credit(amount, test_run=None):
    entry = _account()
    require_vote_csrf()
    if not str(amount).isdigit() or not 10000 <= int(amount) <= 1000000:
        frappe.throw("Nhập số tiền từ 10.000 đến 1.000.000 đồng.")
    if entry["user"] not in _wallet_users(entry):
        _deny()
    test_run = _run_marker(test_run)
    return frappe.get_doc(dict(doctype="Payment Request", user=entry["user"], full_name=entry["account"],
                              amount=int(amount), status="Pending", bank_info=_bank_info(test_run))).insert(
                                  ignore_permissions=True).name


@frappe.whitelist(allow_guest=True, methods=["POST"])
def decide(request, decision):
    entry = _account()
    require_vote_csrf()
    if not entry.get("approve") or decision not in ("Approved", "Rejected"):
        _deny()
    payment = frappe.get_doc("Payment Request", request, for_update=True)
    if (payment.user not in _wallet_users(entry) or not str(payment.bank_info).startswith(MARKER)
            or payment.status != "Pending"):
        _deny()
    if decision == "Approved":
        _lock_wallets([payment.user])
        transaction = frappe.get_doc(dict(doctype="Transaction", zalo_user=payment.user, type="Deposit",
                                          amount=payment.amount, description="Nạp tiền được duyệt")).insert(
                                              ignore_permissions=True)
        payment.transaction_id = transaction.name
    payment.update(dict(status=decision, approved_by=entry["user"], approved_at=now_datetime()))
    payment.save(ignore_permissions=True)


@frappe.whitelist(allow_guest=True, methods=["POST"])
def cleanup_test_run(test_run):
    """Remove only one browser-test's mock requests and restore its mock wallet."""
    entry = _account()
    require_vote_csrf()
    test_run = _run_marker(test_run)
    if not test_run or not entry.get("approve"):
        _deny()
    requests = frappe.get_all("Payment Request", filters={
        "user": ["in", _wallet_users(entry)], "bank_info": _bank_info(test_run),
    }, fields=["name", "user", "bank_info"])
    return _remove_test_requests(requests)


def cleanup_test_runs():
    """Bench-only recovery for interrupted local browser tests; never exposed as web API."""
    from food_order_app.demo_access import enabled

    if not enabled() or frappe.session.user != "Administrator" or getattr(frappe.local, "request", None):
        _deny()
    users = frappe.get_all(access.MAP, filters={
        "zalo_id": ["in", [f"vptutq-tn-com-{key}" for key, *_ in PEOPLE]],
    }, pluck="name")
    requests = frappe.get_all("Payment Request", filters={
        "user": ["in", users], "bank_info": ["like", RUN_PREFIX + "%"],
    }, fields=["name", "user", "bank_info"])
    return _remove_test_requests(requests)


def payment_grants(entries):
    for audience in ("daily", "daily-second"):
        grant = next(item for item in entries if item["audience"] == audience)
        yield dict(grant, scope="payment", session=None, target="/nap-tien-trai-nghiem",
                   title="Số dư, yêu cầu nạp tiền và giao dịch", group="C. Tài khoản và giao dịch")
    office = next(item for item in entries if item["audience"] == "office")
    yield dict(office, scope="payment", approve=True, target="/nap-tien-trai-nghiem",
               title="Duyệt yêu cầu nạp tiền", group="C. Tài khoản và giao dịch")
