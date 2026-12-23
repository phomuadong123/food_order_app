"""Minimal extension session issued by the existing verified Zalo callback.

``start_vote`` and the Zalo OAuth redirect remain the legacy flow.  Once that
callback has obtained the trusted Zalo profile and map, it may issue this
opaque cookie for Requirements 38–41.  No picker, role selector, URL identity,
or parallel OAuth transaction exists in the application runtime.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from dataclasses import dataclass
from urllib.parse import urlsplit

import frappe
from frappe.utils import add_to_date, now_datetime


DOCTYPE = "Vote Auth Session"
TOKEN_COOKIE = "lunch_vote_auth"
CSRF_COOKIE = "lunch_vote_csrf"
OAUTH_COOKIE = "lunch_vote_oauth"
OAUTH_STATE_PREFIX = "lunch-vote."
OAUTH_TTL_SECONDS = 10 * 60
VOTE_TTL_SECONDS = 8 * 60 * 60


@dataclass(frozen=True)
class VotePrincipal:
    vote_session: str
    zalo_user: str
    lunch_session: str | None


def _digest(value):
    return hashlib.sha256((value or "").encode("utf-8")).hexdigest()


def _random_value():
    return secrets.token_urlsafe(32)


def _request_cookie(name):
    request = getattr(frappe.local, "request", None)
    return request.cookies.get(name) if request else None


def _set_cookie(name, value, *, httponly, max_age, secure=True):
    frappe.local.cookie_manager.set_cookie(
        name,
        value,
        httponly=httponly,
        secure=secure,
        samesite="Lax",
        max_age=max_age,
    )


def vote_oauth_origin(base_url):
    """Use the configured public origin for both the OAuth callback and Vote."""
    url = urlsplit(base_url or "")
    if (
        url.scheme != "https" or not url.hostname or url.username or url.password
        or url.path not in ("", "/") or url.query or url.fragment
    ):
        return None
    return f"https://{url.netloc}"


def is_vote_oauth_origin(origin):
    request = getattr(frappe.local, "request", None)
    return bool(origin and request and request.host.lower() == urlsplit(origin).netloc.lower())


def _oauth_signature(nonce, session):
    return hmac.new(nonce.encode(), session.encode(), hashlib.sha256).hexdigest()


def begin_vote_oauth(session):
    nonce = _random_value()
    _set_cookie(OAUTH_COOKIE, nonce, httponly=True, max_age=OAUTH_TTL_SECONDS)
    return f"{OAUTH_STATE_PREFIX}{session}.{_oauth_signature(nonce, session)}"


def consume_vote_oauth(state, origin):
    nonce = _request_cookie(OAUTH_COOKIE)
    session, separator, signature = state[len(OAUTH_STATE_PREFIX):].rpartition(".")
    if (
        not is_vote_oauth_origin(origin) or not nonce or not separator or not session
        or not hmac.compare_digest(signature.encode(), _oauth_signature(nonce, session).encode())
    ):
        return None
    frappe.local.cookie_manager.delete_cookie(OAUTH_COOKIE)
    return session


def _clear_cookies():
    manager = getattr(frappe.local, "cookie_manager", None)
    if manager:
        manager.delete_cookie([TOKEN_COOKIE, CSRF_COOKIE])


def _new_vote_session(lunch_session, zalo_user, *, provider, conference=False):
    if not conference and (not lunch_session or not frappe.db.exists("Lunch Session", lunch_session)):
        frappe.throw("Không tìm thấy buổi ăn để xác thực Vote.", frappe.PermissionError)
    if not zalo_user or not frappe.db.exists("Zalo User Map", zalo_user):
        frappe.throw("Không tìm thấy người dùng Zalo đã xác thực.", frappe.PermissionError)

    token = _random_value()
    csrf_token = _random_value()
    created = now_datetime()
    document = frappe.get_doc(
        {
            "doctype": DOCTYPE,
            "lunch_session": lunch_session,
            "zalo_user": zalo_user,
            "provider": provider,
            "status": "Authenticated",
            "token_hash": _digest(token),
            "csrf_hash": _digest(csrf_token),
            "oauth_consumed_at": created if provider == "Zalo OAuth callback" else None,
            "token_issued_at": created,
            "vote_expires_at": add_to_date(created, seconds=VOTE_TTL_SECONDS),
        }
    )
    document.insert(ignore_permissions=True)
    return document, token, csrf_token


def establish_from_legacy_callback(lunch_session, zalo_user, *, conference=False, local_demo=False, payment=False):
    """Issue the shared Vote cookie after verification of the Zalo identity."""
    if local_demo:
        from food_order_app.conference.demo import conference_demo_request

        if not conference or not conference_demo_request():
            frappe.throw("Phiên giả lập chỉ có trên localhost.", frappe.PermissionError)
    document, token, csrf_token = _new_vote_session(
        lunch_session,
        zalo_user,
        provider=("Local conference demo" if local_demo else
                  "Zalo payment OAuth callback" if payment else "Zalo OAuth callback"),
        conference=conference or payment,
    )
    # The existing callback is a GET and therefore needs its own durable commit
    # before redirecting to the unchanged Vote URL.
    frappe.db.commit()
    _set_cookie("lunch_payment_token" if payment else TOKEN_COOKIE, token,
                httponly=True, max_age=VOTE_TTL_SECONDS, secure=not local_demo)
    _set_cookie("lunch_payment_csrf" if payment else CSRF_COOKIE, csrf_token,
                httponly=False, max_age=VOTE_TTL_SECONDS, secure=not local_demo)
    return document


def _current_session_row(*, payment=False):
    token = _request_cookie("lunch_payment_token" if payment else TOKEN_COOKIE)
    if not token:
        return None
    rows = frappe.db.sql(
        f"""
        SELECT auth.name, auth.lunch_session, auth.zalo_user, auth.csrf_hash,
               auth.status, auth.vote_expires_at, auth.provider, user_map.is_active, user_map.oa_follower
        FROM `tab{DOCTYPE}` auth
        INNER JOIN `tabZalo User Map` user_map ON user_map.name = auth.zalo_user
        WHERE auth.token_hash = %s
        LIMIT 1
        """,
        (_digest(token),),
        as_dict=True,
    )
    return rows[0] if rows else None


def get_current_vote_principal(*, required=False, conference=False):
    row = _current_session_row()
    valid = bool(
        row
        and row.status == "Authenticated"
        and row.vote_expires_at
        and row.vote_expires_at > now_datetime()
        and (row.lunch_session or conference)
        and (row.is_active or (conference and row.oa_follower))
    )
    if valid and row.provider == "Local conference demo":
        from food_order_app.conference.demo import conference_demo_request

        valid = conference_demo_request()
    if valid and row.provider and row.provider.startswith("VPTUTQ presentation:"):
        from food_order_app.demo_access import session_allowed

        valid = session_allowed(row)
    if valid:
        return VotePrincipal(row.name, row.zalo_user, row.lunch_session)
    if row and (conference or row.lunch_session):
        _clear_cookies()
    if required:
        frappe.throw("Phiên Vote không hợp lệ, đã hết hạn hoặc người dùng đã bị vô hiệu hóa.", frappe.PermissionError)
    return None


def require_vote_csrf(*, payment=False):
    row = _current_session_row(payment=payment)
    request = getattr(frappe.local, "request", None)
    header = request.headers.get("X-Lunch-Vote-CSRF") if request else None
    cookie = _request_cookie("lunch_payment_csrf" if payment else CSRF_COOKIE)
    if not row or not header or not cookie:
        frappe.throw("Thiếu xác minh CSRF của phiên Vote.", frappe.PermissionError)
    if not hmac.compare_digest(header, cookie) or not hmac.compare_digest(row.csrf_hash or "", _digest(header)):
        frappe.throw("Xác minh CSRF của phiên Vote không hợp lệ.", frappe.PermissionError)
    return True
