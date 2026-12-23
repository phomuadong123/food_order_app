"""Business adapter for verified local demo Vote sessions, not legacy URL identity."""

import frappe

from food_order_app import api
from food_order_app.conference import access
from food_order_app.demo_access import _deny, enabled
from food_order_app.lunch_extensions import vote_auth


def _identity(session, *, mutation=False):
    current = getattr(frappe.flags, "vptutq_presentation", None)
    if not enabled() or not current or current["scope"] != "daily" or session != current["session"]:
        _deny()
    vote = vote_auth.get_current_vote_principal(required=True)
    if vote.zalo_user != current["user"] or vote.lunch_session != current["session"]:
        _deny()
    user = access.profile(vote.zalo_user)
    if not access.eligible(user) or access.role(user) != current["role"]:
        _deny()
    if mutation:
        request = frappe.local.request
        if request.method != "POST" or request.headers.get("Sec-Fetch-Site") != "same-origin":
            _deny()
        vote_auth.require_vote_csrf()
    return user


@frappe.whitelist(allow_guest=True, methods=["GET"])
def activation(session):
    return {"success": True, "is_active": bool(_identity(session).is_active)}


@frappe.whitelist(allow_guest=True, methods=["GET"])
def status(session):
    user = _identity(session)
    response = api.get_order_status(session, user.zalo_id)
    return response if response.get("success") else {"success": False, "message": "Không tải được đăng ký."}


@frappe.whitelist(allow_guest=True, methods=["GET"])
def transactions(session, from_date=None, to_date=None, page=1, page_size=10):
    user = _identity(session)
    response = api.get_my_session_transactions(user.zalo_id, session=session, from_date=from_date,
                                               to_date=to_date, page=page, page_size=page_size)
    return response if response.get("success") else {"success": False, "message": "Không tải được giao dịch."}


@frappe.whitelist(allow_guest=True, methods=["POST"])
def register(session, menu_item, quantity=1):
    user = _identity(session, mutation=True)
    return api.vote(session, menu_item, user.zalo_id, quantity)


@frappe.whitelist(allow_guest=True, methods=["POST"])
def cancel(session):
    user = _identity(session, mutation=True)
    response = api.cancel_vote(session, user.zalo_id)
    if not response.get("success") and response.get("message", "").startswith("Có lỗi xảy ra:"):
        return {"success": False, "message": "Không thể hủy đăng ký. Vui lòng thử lại."}
    return response
