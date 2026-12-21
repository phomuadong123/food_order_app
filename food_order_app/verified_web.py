"""Session-backed identity for the opted-in VPTUTQ website."""
from urllib.parse import parse_qs, urlencode, urlsplit

import frappe
from frappe.utils import now_datetime

from food_order_app.conference import access
from food_order_app.lunch_extensions import vote_auth
from food_order_app.release_policy import isolated_demo, production_origin, strict_web_enabled

DAILY_PROVIDER = "Zalo OAuth callback"
PAYMENT_PROVIDER = "Zalo payment OAuth callback"


def require_profile(scope, session=None, *, methods=("GET",), allow_inactive=False):
    access.no_store()
    request = getattr(frappe.local, "request", None)
    if not request or request.method not in methods or not vote_auth.is_vote_oauth_origin(production_origin()):
        _deny()
    is_payment = scope == "payment"
    row = vote_auth._current_session_row(payment=is_payment)
    provider = PAYMENT_PROVIDER if is_payment else DAILY_PROVIDER
    if (not row or row.provider != provider or row.status != "Authenticated" or not row.vote_expires_at
            or row.vote_expires_at <= now_datetime() or row.lunch_session != session
            or (not is_payment and not session) or (not allow_inactive and not row.is_active)):
        _deny()
    person = access.profile(row.zalo_user)
    if not person or not person.zalo_id or (not allow_inactive and not person.is_active):
        _deny()
    if request.method == "POST":
        if request.headers.get("Sec-Fetch-Site") not in (None, "same-origin"):
            _deny()
        vote_auth.require_vote_csrf(payment=is_payment)
    return person


def derive_id(scope, session=None, supplied=None, *, mutation=False, allow_inactive=False):
    if not strict_web_enabled():
        # A caller-supplied legacy identity is accepted only on the isolated
        # localhost QA site.  A non-demo site with missing secure-web settings
        # fails closed instead of authorizing an identity from its URL.
        if isolated_demo():
            return supplied
        _deny()
    if supplied is not None:
        _deny()
    methods = ("POST",) if mutation else ("GET",)
    return require_profile(scope, session, methods=methods, allow_inactive=allow_inactive).zalo_id


def site_page(scope, path, session=None, *, allow_inactive=False):
    if not strict_web_enabled():
        if isolated_demo():
            return False
        _deny()
    access.no_store()
    request = frappe.local.request
    if not vote_auth.is_vote_oauth_origin(production_origin()):
        _deny()
    if scope != "payment" and (not session or not frappe.db.exists("Lunch Session", session)):
        frappe.throw("Vui lòng mở đường dẫn đăng ký ăn từ Zalo.", frappe.PermissionError)
    query = "?" + urlencode({"session": session}) if session else ""
    destination = path + query
    if request.args.to_dict(flat=False) != parse_qs(urlsplit(destination).query):
        _redirect(destination)
    try:
        require_profile(scope, session, allow_inactive=allow_inactive)
    except frappe.PermissionError:
        command = "payment_request" if scope == "payment" else "start_vote"
        _redirect("/api/method/food_order_app.api." + command + query)
    return True


def _redirect(location):
    frappe.flags.redirect_location = location
    raise frappe.Redirect


def _deny():
    frappe.throw("Phiên truy cập không hợp lệ. Vui lòng mở lại đường dẫn từ Zalo.", frappe.PermissionError)
