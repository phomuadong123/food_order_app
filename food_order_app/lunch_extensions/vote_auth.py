"""Minimal extension session issued by the existing verified Zalo callback.

``start_vote`` and the Zalo OAuth redirect remain the legacy flow.  Once that
callback has obtained the trusted Zalo profile and map, it may issue this
opaque cookie for Requirements 38–41.  No picker, role selector, URL identity,
or parallel OAuth transaction exists in the application runtime.
"""

from __future__ import annotations

import hashlib
import hmac
import re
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
DASHBOARD_TTL_SECONDS = 7 * 24 * 60 * 60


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
    values = request.cookies.getlist(name) if request else []
    return values[0] if len(values) == 1 else None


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


def revoke_map_sessions(map_names):
    """Called inside the same identity-change transaction; never commit here."""
    names = sorted(set(filter(None, map_names)))
    if not names:
        return
    slots = ", ".join(["%s"] * len(names))
    frappe.db.sql(
        f"""UPDATE `tabVote Auth Session`
               SET status = 'Revoked'
             WHERE zalo_user IN ({slots}) AND status IN ('Pending', 'Authenticated')""",
        tuple(names),
    )


def _lock_session_owner(zalo_user, provider, verified_external_id):
    # Serialize issuance against map changes. The map name alone is not proof
    # that the same verified external profile still owns it at issuance time.
    rows = frappe.db.sql(
        "SELECT zalo_id FROM `tabZalo User Map` WHERE name = %s FOR UPDATE", (zalo_user,)
    ) if zalo_user else []
    provider_verified = provider in {"Zalo OAuth callback", "Zalo payment OAuth callback",
                                     "Zalo Dashboard OAuth callback"}
    if (not rows or not rows[0][0] or (provider_verified and not verified_external_id)
            or (verified_external_id is not None and rows[0][0] != verified_external_id)):
        frappe.throw("Liên kết định danh đã thay đổi. Vui lòng xác thực Zalo lại.", frappe.PermissionError)


def _new_vote_session(lunch_session, zalo_user, *, provider, conference=False, verified_external_id=None,
                      expires_at=None):
    if not conference and (not lunch_session or not frappe.db.exists("Lunch Session", lunch_session)):
        frappe.throw("Không tìm thấy buổi ăn để xác thực Vote.", frappe.PermissionError)
    _lock_session_owner(zalo_user, provider, verified_external_id)

    token = _random_value()
    csrf_token = _random_value()
    created = now_datetime()
    dashboard = provider == "Zalo Dashboard OAuth callback"
    if dashboard and (not conference or lunch_session):
        frappe.throw("Phiên trang chủ không hợp lệ.", frappe.PermissionError)
    expiry = add_to_date(created, seconds=DASHBOARD_TTL_SECONDS if dashboard else VOTE_TTL_SECONDS)
    if expires_at is not None:
        expiry = min(expiry, expires_at)
        if expiry <= created:
            frappe.throw("Phiên xác thực đã hết hạn.", frappe.PermissionError)
    document = frappe.get_doc(
        {
            "doctype": DOCTYPE,
            "lunch_session": lunch_session,
            "zalo_user": zalo_user,
            "provider": provider,
            "status": "Authenticated",
            "token_hash": _digest(token),
            "csrf_hash": _digest(csrf_token),
            "oauth_consumed_at": created if provider in ("Zalo OAuth callback", "Zalo Dashboard OAuth callback") else None,
            "token_issued_at": created,
            "vote_expires_at": expiry,
        }
    )
    document.insert(ignore_permissions=True)
    return document, token, csrf_token


def establish_from_legacy_callback(lunch_session, zalo_user, *, verified_external_id=None, conference=False, local_demo=False, payment=False):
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
        conference=conference or payment, verified_external_id=verified_external_id,
    )
    # The existing callback is a GET and therefore needs its own durable commit
    # before redirecting to the unchanged Vote URL.
    frappe.db.commit()
    _set_cookie("lunch_payment_token" if payment else TOKEN_COOKIE, token,
                httponly=True, max_age=VOTE_TTL_SECONDS, secure=not local_demo)
    _set_cookie("lunch_payment_csrf" if payment else CSRF_COOKIE, csrf_token,
                httponly=False, max_age=VOTE_TTL_SECONDS, secure=not local_demo)
    return document


def _legacy_provider_name_allowed(provider, *, payment=False):
    if payment:
        return provider == "Zalo payment OAuth callback"
    return (provider in ("Zalo OAuth callback", "Local daily demo", "Local conference demo")
            or isinstance(provider, str) and bool(re.fullmatch(r"VPTUTQ presentation:[0-9a-f]{16}", provider)))


def _legacy_provider_allowed(row, *, payment=False):
    if not row or not _legacy_provider_name_allowed(row.provider, payment=payment):
        return False
    if payment:
        return not row.lunch_session
    if row.provider == "Local daily demo":
        from food_order_app.conference.demo import daily_demo_session_allowed

        return daily_demo_session_allowed(row)
    if row.provider == "Local conference demo":
        from food_order_app.conference.demo import conference_demo_request

        return conference_demo_request()
    if row.provider.startswith("VPTUTQ presentation:"):
        from food_order_app.demo_access import session_allowed

        return session_allowed(row)
    return True


def _current_session_row(*, payment=False, for_update=False):
    request = getattr(getattr(frappe, "local", None), "request", None)
    token_name = "lunch_payment_token" if payment else TOKEN_COOKIE
    csrf_name = "lunch_payment_csrf" if payment else CSRF_COOKIE
    # Reject ambiguous cookies before any scope lookup, including the CSRF
    # companion on reads. Never silently choose the first duplicate.
    if request and any(len(request.cookies.getlist(name)) > 1 for name in (token_name, csrf_name)):
        return None
    token = _request_cookie(token_name)
    if not token:
        return None
    token_hash = _digest(token)
    params = (token_hash,)
    owner_clause = ""
    if for_update:
        # The first lookup can be a stale snapshot: it ONLY locates a candidate
        # map. Lock that map first, then read the current auth row under lock
        # and pin it back to the same owner. Revocation uses the same order.
        hint = frappe.db.sql("SELECT zalo_user, provider FROM `tabVote Auth Session` WHERE token_hash = %s",
                             (token_hash,))
        if (not hint or not hint[0][0]
                or not _legacy_provider_name_allowed(hint[0][1], payment=payment)):
            return None
        owner = hint[0][0]
        if not frappe.db.sql("SELECT name FROM `tabZalo User Map` WHERE name = %s FOR UPDATE", (owner,)):
            return None
        owner_clause = " AND auth.zalo_user = %s"
        params = (token_hash, owner)
    rows = frappe.db.sql(
        f"""
        SELECT auth.name, auth.lunch_session, auth.zalo_user, auth.csrf_hash,
               auth.status, auth.vote_expires_at, auth.provider, user_map.is_active, user_map.oa_follower
        FROM `tab{DOCTYPE}` auth
        INNER JOIN `tabZalo User Map` user_map ON user_map.name = auth.zalo_user
        WHERE auth.token_hash = %s AND auth.status = 'Authenticated'{owner_clause}
        LIMIT 1
        """ + (" FOR UPDATE" if for_update else ""),
        params,
        as_dict=True,
    )
    row = rows[0] if rows else None
    # Cookie names are transport, not authority. All legacy read and CSRF
    # paths must reject foreign/dashboard/unknown providers, including when
    # a caller copies an opaque token into a different cookie.
    return row if _legacy_provider_allowed(row, payment=payment) else None


def get_current_vote_principal(*, required=False, conference=False):
    row = _current_session_row()
    valid = bool(
        row
        and row.status == "Authenticated"
        and row.vote_expires_at
        and row.vote_expires_at > now_datetime()
        and (row.lunch_session or conference)
    )
    if valid:
        if conference and not row.is_active:
            from food_order_app.conference import access
            valid = access.eligible(access.profile(row.zalo_user))
        else:
            valid = bool(row.is_active)
    if valid and row.provider == "Local daily demo":
        from food_order_app.conference.demo import daily_demo_session_allowed

        valid = bool(not conference and daily_demo_session_allowed(row))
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


def require_vote_csrf(*, payment=False, return_row=False, form_value=None):
    row = _current_session_row(payment=payment, for_update=True)
    request = getattr(frappe.local, "request", None)
    header = request.headers.get("X-Lunch-Vote-CSRF") if request else None
    # Internal caller only: the exact native Vote→payment HTML POST carries
    # the same double-submit value as a hidden field rather than a JS header.
    if form_value is not None:
        if (payment or not isinstance(form_value, str) or not form_value
                or (header is not None and not hmac.compare_digest(header, form_value))):
            frappe.throw("Xác minh CSRF của phiên Vote không hợp lệ.", frappe.PermissionError)
        header = form_value
    cookie = _request_cookie("lunch_payment_csrf" if payment else CSRF_COOKIE)
    if not row or not row.vote_expires_at or row.vote_expires_at <= now_datetime() or not header or not cookie:
        frappe.throw("Thiếu xác minh CSRF của phiên Vote.", frappe.PermissionError)
    if not hmac.compare_digest(header, cookie) or not hmac.compare_digest(row.csrf_hash or "", _digest(header)):
        frappe.throw("Xác minh CSRF của phiên Vote không hợp lệ.", frappe.PermissionError)
    return row if return_row else True
