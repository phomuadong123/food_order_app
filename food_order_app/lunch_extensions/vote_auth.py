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

from food_order_app.lunch_extensions.feature_flags import lunch_extensions_http_auth_origin


DOCTYPE = "Vote Auth Session"
TOKEN_COOKIE = "lunch_vote_auth"
CSRF_COOKIE = "lunch_vote_csrf"
OAUTH_COOKIE = "lunch_vote_oauth"
OAUTH_STATE_PREFIX = "lunch-vote."
HTTP_OAUTH_STATE_PREFIX = "lunch-vote-http."
HTTP_PROVIDER = "Zalo OAuth callback HTTP handoff"
HTTP_BROWSER_COOKIE = "lunch_vote_browser_nonce"
HTTP_BOOTSTRAP_CSRF_COOKIE = "lunch_vote_bootstrap_csrf"
OAUTH_TTL_SECONDS = 10 * 60
HTTP_HANDOFF_TTL_SECONDS = 2 * 60
VOTE_TTL_SECONDS = 8 * 60 * 60
HTTP_VOTE_TTL_SECONDS = 30 * 60


@dataclass(frozen=True)
class VotePrincipal:
    vote_session: str
    zalo_user: str
    lunch_session: str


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


def _is_http_auth_request():
    """Accept the HTTP fallback only at its exact configured origin."""

    origin = lunch_extensions_http_auth_origin()
    request = getattr(frappe.local, "request", None)
    return bool(
        origin
        and request
        and request.scheme == "http"
        and request.host.lower() == urlsplit(origin).netloc.lower()
    )


def _has_http_auth_origin_header():
    origin = lunch_extensions_http_auth_origin()
    request = getattr(frappe.local, "request", None)
    return bool(
        _is_http_auth_request()
        and request.headers.get("Origin", "").lower() == (origin or "").lower()
    )


def _oauth_signature(nonce, session):
    return hmac.new(nonce.encode(), session.encode(), hashlib.sha256).hexdigest()


def begin_vote_oauth(session):
    nonce = _random_value()
    _set_cookie(OAUTH_COOKIE, nonce, httponly=True, max_age=OAUTH_TTL_SECONDS)
    return f"{OAUTH_STATE_PREFIX}{session}.{_oauth_signature(nonce, session)}"


def is_http_vote_oauth_state(state):
    return bool(state and state.startswith(HTTP_OAUTH_STATE_PREFIX))


def begin_http_vote_oauth(lunch_session):
    """Start an opt-in HTTP handoff without trusting URL identity.

    The legacy Zalo callback is still the only source of the user identity.
    This merely binds a pending, server-side OAuth state to the browser that
    began the flow.  The two temporary cookies exist only in the explicit
    controlled-HTTP mode; they do not alter any Frappe, ERPNext, Payment, or
    legacy Vote cookie.
    """

    if not _is_http_auth_request():
        frappe.throw("HTTP extension authentication is not enabled for this origin.", frappe.PermissionError)
    if not lunch_session or not frappe.db.exists("Lunch Session", lunch_session):
        frappe.throw("Không tìm thấy buổi ăn để xác thực Vote.", frappe.PermissionError)

    state = _random_value()
    browser_nonce = _random_value()
    bootstrap_csrf = _random_value()
    expires_at = add_to_date(now_datetime(), seconds=OAUTH_TTL_SECONDS)
    document = frappe.get_doc(
        {
            "doctype": DOCTYPE,
            "lunch_session": lunch_session,
            "provider": HTTP_PROVIDER,
            "status": "Pending",
            "state_hash": _digest(state),
            "browser_nonce_hash": _digest(browser_nonce),
            "csrf_hash": _digest(bootstrap_csrf),
            "oauth_expires_at": expires_at,
        }
    )
    document.insert(ignore_permissions=True)
    # The browser is redirected away to Zalo immediately; its state must be
    # durable before that response leaves this process.
    frappe.db.commit()
    _set_cookie(HTTP_BROWSER_COOKIE, browser_nonce, httponly=True, max_age=OAUTH_TTL_SECONDS, secure=False)
    _set_cookie(HTTP_BOOTSTRAP_CSRF_COOKIE, bootstrap_csrf, httponly=False, max_age=OAUTH_TTL_SECONDS, secure=False)
    return f"{HTTP_OAUTH_STATE_PREFIX}{state}"


def _pending_http_state(state, *, for_update=False):
    if not is_http_vote_oauth_state(state):
        return None
    rows = frappe.db.sql(
        f"""
        SELECT name, lunch_session, zalo_user, status, state_hash,
               browser_nonce_hash, csrf_hash, oauth_expires_at, oauth_consumed_at
        FROM `tab{DOCTYPE}`
        WHERE state_hash = %s AND provider = %s AND status = 'Pending'
        LIMIT 1{' FOR UPDATE' if for_update else ''}
        """,
        (_digest(state[len(HTTP_OAUTH_STATE_PREFIX):]), HTTP_PROVIDER),
        as_dict=True,
    )
    row = rows[0] if rows else None
    if not row or not row.oauth_expires_at or row.oauth_expires_at <= now_datetime():
        return None
    return row


def inspect_http_vote_oauth_state(state):
    """Return only the bound meal session before the Zalo profile is fetched."""

    row = _pending_http_state(state)
    if not row or not frappe.db.exists("Lunch Session", row.lunch_session):
        return None
    return row.lunch_session


def prepare_http_vote_handoff(state, zalo_user):
    """Consume verified Zalo callback state and issue a one-time handoff code.

    ``zalo_user`` must be the map row resolved from the trusted profile in
    ``zalo_callback``.  It is never read from a query parameter or browser
    payload here.
    """

    row = _pending_http_state(state, for_update=True)
    if not row or row.oauth_consumed_at or not zalo_user:
        return None
    active = frappe.db.get_value("Zalo User Map", zalo_user, "is_active")
    if not int(active or 0):
        return None

    handoff = _random_value()
    expires_at = add_to_date(now_datetime(), seconds=HTTP_HANDOFF_TTL_SECONDS)
    frappe.db.sql(
        f"""
        UPDATE `tab{DOCTYPE}`
        SET zalo_user = %s, state_hash = %s, oauth_consumed_at = %s,
            oauth_expires_at = %s
        WHERE name = %s AND state_hash = %s AND status = 'Pending'
        """,
        (
            zalo_user,
            _digest(handoff),
            now_datetime(),
            expires_at,
            row.name,
            row.state_hash,
        ),
    )
    updated = frappe.db.get_value(
        DOCTYPE,
        row.name,
        ["zalo_user", "state_hash", "oauth_consumed_at"],
        as_dict=True,
    )
    if not updated or updated.zalo_user != zalo_user or updated.state_hash != _digest(handoff) or not updated.oauth_consumed_at:
        return None
    frappe.db.commit()
    return {"session": row.lunch_session, "handoff": handoff}


def _delete_http_bootstrap_cookies():
    manager = getattr(frappe.local, "cookie_manager", None)
    if manager:
        manager.delete_cookie([HTTP_BROWSER_COOKIE, HTTP_BOOTSTRAP_CSRF_COOKIE])


@frappe.whitelist(allow_guest=True)
def complete_http_vote_handoff(handoff=None):
    """Exchange a fragment handoff for the isolated HTTP Vote session.

    This endpoint is deliberately POST-only and checks the host, Origin,
    browser nonce, double-submit CSRF value, expiry and one-time state under a
    row lock.  It issues only the extension cookies in HTTP mode.
    """

    request = getattr(frappe.local, "request", None)
    if not request or request.method != "POST" or not _has_http_auth_origin_header():
        frappe.throw("HTTP Vote handoff is not allowed.", frappe.PermissionError)

    value = (handoff or "").strip()
    if not value or len(value) > 512:
        frappe.throw("HTTP Vote handoff is invalid.", frappe.PermissionError)

    rows = frappe.db.sql(
        f"""
        SELECT name, lunch_session, zalo_user, browser_nonce_hash, csrf_hash,
               oauth_expires_at, oauth_consumed_at
        FROM `tab{DOCTYPE}`
        WHERE state_hash = %s AND provider = %s AND status = 'Pending'
        LIMIT 1 FOR UPDATE
        """,
        (_digest(value), HTTP_PROVIDER),
        as_dict=True,
    )
    row = rows[0] if rows else None
    browser_nonce = _request_cookie(HTTP_BROWSER_COOKIE)
    bootstrap_cookie = _request_cookie(HTTP_BOOTSTRAP_CSRF_COOKIE)
    bootstrap_header = request.headers.get("X-Lunch-Vote-Bootstrap-CSRF")
    valid = bool(
        row
        and row.zalo_user
        and row.oauth_consumed_at
        and row.oauth_expires_at
        and row.oauth_expires_at > now_datetime()
        and browser_nonce
        and bootstrap_cookie
        and bootstrap_header
        and hmac.compare_digest(_digest(browser_nonce), row.browser_nonce_hash or "")
        and hmac.compare_digest(bootstrap_header, bootstrap_cookie)
        and hmac.compare_digest(_digest(bootstrap_header), row.csrf_hash or "")
        and frappe.db.exists("Lunch Session", row.lunch_session)
        and int(frappe.db.get_value("Zalo User Map", row.zalo_user, "is_active") or 0)
    )
    if not valid:
        frappe.throw("HTTP Vote handoff is invalid or expired.", frappe.PermissionError)

    token = _random_value()
    csrf_token = _random_value()
    issued_at = now_datetime()
    expires_at = add_to_date(issued_at, seconds=HTTP_VOTE_TTL_SECONDS)
    frappe.db.sql(
        f"""
        UPDATE `tab{DOCTYPE}`
        SET status = 'Authenticated', state_hash = NULL, browser_nonce_hash = NULL,
            token_hash = %s, csrf_hash = %s, token_issued_at = %s,
            vote_expires_at = %s
        WHERE name = %s AND state_hash = %s AND status = 'Pending'
        """,
        (_digest(token), _digest(csrf_token), issued_at, expires_at, row.name, _digest(value)),
    )
    updated = frappe.db.get_value(DOCTYPE, row.name, ["status", "state_hash", "token_hash"], as_dict=True)
    if not updated or updated.status != "Authenticated" or updated.state_hash or updated.token_hash != _digest(token):
        frappe.throw("HTTP Vote handoff has already been used.", frappe.PermissionError)
    frappe.db.commit()
    _delete_http_bootstrap_cookies()
    _set_cookie(TOKEN_COOKIE, token, httponly=True, max_age=HTTP_VOTE_TTL_SECONDS, secure=False)
    _set_cookie(CSRF_COOKIE, csrf_token, httponly=False, max_age=HTTP_VOTE_TTL_SECONDS, secure=False)
    return {"success": True}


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


def _new_vote_session(lunch_session, zalo_user, *, provider):
    if not lunch_session or not frappe.db.exists("Lunch Session", lunch_session):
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


def establish_from_legacy_callback(lunch_session, zalo_user):
    """Issue the extension cookie after the legacy callback verified Zalo."""

    document, token, csrf_token = _new_vote_session(
        lunch_session,
        zalo_user,
        provider="Zalo OAuth callback",
    )
    # The existing callback is a GET and therefore needs its own durable commit
    # before redirecting to the unchanged Vote URL.
    frappe.db.commit()
    _set_cookie(TOKEN_COOKIE, token, httponly=True, max_age=VOTE_TTL_SECONDS)
    _set_cookie(CSRF_COOKIE, csrf_token, httponly=False, max_age=VOTE_TTL_SECONDS)
    return document


def _current_session_row():
    token = _request_cookie(TOKEN_COOKIE)
    if not token:
        return None
    rows = frappe.db.sql(
        f"""
        SELECT auth.name, auth.lunch_session, auth.zalo_user, auth.csrf_hash,
               auth.status, auth.vote_expires_at, user_map.is_active
        FROM `tab{DOCTYPE}` auth
        INNER JOIN `tabZalo User Map` user_map ON user_map.name = auth.zalo_user
        WHERE auth.token_hash = %s
        LIMIT 1
        """,
        (_digest(token),),
        as_dict=True,
    )
    return rows[0] if rows else None


def get_current_vote_principal(*, required=False):
    row = _current_session_row()
    valid = bool(
        row
        and row.status == "Authenticated"
        and row.vote_expires_at
        and row.vote_expires_at > now_datetime()
        and int(row.is_active or 0)
    )
    if valid:
        return VotePrincipal(row.name, row.zalo_user, row.lunch_session)
    if row:
        _clear_cookies()
    if required:
        frappe.throw("Phiên Vote không hợp lệ, đã hết hạn hoặc người dùng đã bị vô hiệu hóa.", frappe.PermissionError)
    return None


def require_vote_csrf():
    row = _current_session_row()
    request = getattr(frappe.local, "request", None)
    header = request.headers.get("X-Lunch-Vote-CSRF") if request else None
    cookie = _request_cookie(CSRF_COOKIE)
    if not row or not header or not cookie:
        frappe.throw("Thiếu xác minh CSRF của phiên Vote.", frappe.PermissionError)
    if not hmac.compare_digest(header, cookie) or not hmac.compare_digest(row.csrf_hash or "", _digest(header)):
        frappe.throw("Xác minh CSRF của phiên Vote không hợp lệ.", frappe.PermissionError)
    return True
