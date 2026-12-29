"""Zalo dashboard identity. Independent cookie/provider; existing leaf scopes stay authoritative."""
import hashlib
import hmac
import ipaddress
import json
import re
import secrets
from dataclasses import dataclass
from datetime import timezone
from pytz import timezone as site_timezone
from urllib.parse import urlencode

import frappe
import requests
from frappe.utils import get_datetime, get_system_timezone, now_datetime
from werkzeug.utils import redirect

from food_order_app.conference import access
from food_order_app.lunch_extensions import vote_auth
from food_order_app.release_policy import production_origin, strict_web_enabled

HOME = "/trang-chu"
PROVIDER = "Zalo Dashboard OAuth callback"
TOKEN_COOKIE = "lunch_dashboard_token"
CSRF_COOKIE = "lunch_dashboard_csrf"
OAUTH_COOKIE = "lunch_dashboard_oauth"
STATE_PREFIX = "lunch-dashboard."
OPAQUE = re.compile(r"[A-Za-z0-9_-]{43}", re.ASCII)
STATE_TTL = 600
RATE_TTL = 60
RATE_PER_PEER = 120
RATE_PER_SITE = 600
# Fixed-window counters with TTL set atomically; no client-supplied script or key.
_RATE_SCRIPT = """
local n = redis.call('INCR', KEYS[1])
if n == 1 then redis.call('EXPIRE', KEYS[1], ARGV[1]) end
if redis.call('TTL', KEYS[1]) < 0 then return -1 end
return n
"""


@dataclass(frozen=True)
class DashboardPrincipal:
    row: object
    user: object


def _digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _opaque(value):
    return isinstance(value, str) and bool(OPAQUE.fullmatch(value))


def _deny():
    access.no_store()
    frappe.flags.disable_traceback = True
    frappe.throw("Phiên trang chủ không hợp lệ. Vui lòng mở lại trang chủ.", frappe.PermissionError)


def _request(method):
    request = getattr(frappe.local, "request", None)
    origin = production_origin()
    if (not strict_web_enabled() or not origin or not request or request.method != method
            or request.scheme != "https" or not vote_auth.is_vote_oauth_origin(origin)):
        return None, None
    return request, origin


def _cookie(request, name):
    if not request:
        return None
    values = request.cookies.getlist(name)
    return values[0] if len(values) == 1 and _opaque(values[0]) else None


def _set_cookie(name, value, *, httponly, ttl, expires=None):
    options = dict(secure=True, httponly=httponly, samesite="Lax", max_age=ttl)
    if expires is not None:
        options["expires"] = expires
    frappe.local.cookie_manager.set_cookie(name, value, **options)


def _browser_expiry(row):
    # Frappe stores its site-local naive DATETIME. HTTP Expires must be UTC,
    # not the same naive clock interpreted by the browser as GMT.
    expiry = get_datetime(row.vote_expires_at)
    if expiry.tzinfo is None:
        expiry = site_timezone(get_system_timezone()).localize(expiry,is_dst=None)
    return expiry.astimezone(timezone.utc)


def _clear_dashboard():
    frappe.local.cookie_manager.delete_cookie([TOKEN_COOKIE, CSRF_COOKIE])


def _redirect(path, *, code=303):
    # Internal call only, with a fixed server-generated same-site destination.
    access.no_store()
    return redirect(path, code=code)


def _config():
    # Existing Zalo application and already-registered callback only. No new
    # provider configuration, no redirect target accepted from request.
    from food_order_app import api

    path = api.REDIRECT_URI
    if (not api.ZALO_APP_ID or not api.ZALO_SECRET or path not in (
            "/api/method/food_order_app.api.zalo_callback",
            "/api/v1/method/food_order_app.api.zalo_callback")):
        return None
    return api.ZALO_APP_ID, api.ZALO_SECRET, path


def login_available():
    request, origin = _request("GET")
    return bool(request and origin and _config())


def _state_key(cache, origin, state, nonce):
    # Canonical tuple binds purpose, approved origin, state and independent
    # browser nonce; only the digest and one version byte are stored.
    packed = json.dumps(["vptutq-dashboard-oauth-v1", origin, state, nonce],
                        ensure_ascii=True, separators=(",", ":"))
    return cache.make_key("vptutq:dashboard:oauth:v1:" + _digest(packed))


def _rate_gate(cache, request, origin):
    # Direct WSGI peer, never X-Forwarded-For. Proxy aggregation may lower
    # the effective limit, deliberately bounded but leaves normal retry room.
    address = ipaddress.ip_address(request.remote_addr)
    peer = str(address)
    site_key = cache.make_key("vptutq:dashboard:rate:site:" + _digest(origin))
    peer_key = cache.make_key("vptutq:dashboard:rate:peer:" + _digest(origin + "|" + peer))
    # Check site cap first; do not allocate unbounded peer keys on overflow.
    peer_limit = RATE_PER_SITE if address.is_loopback else RATE_PER_PEER
    for key, limit in ((site_key, RATE_PER_SITE), (peer_key, peer_limit)):
        count = cache.eval(_RATE_SCRIPT, 1, key, RATE_TTL)
        if type(count) is not int or not 1 <= count <= limit:
            return False
    return True


def start():
    request, origin = _request("GET")
    if (not request or request.args
            or request.path != "/api/method/food_order_app.dashboard.start_dashboard"
            or request.headers.get("Sec-Fetch-Site") not in (None, "same-origin", "none")
            or request.headers.get("Origin") not in (None, origin)):
        _deny()
    access.no_store()
    # A bookmark/entry link is idempotent for an existing verified browser,
    # with the same current identity and CSRF pair. No extension or provider
    # call, and do not depend on Redis when no OAuth is needed.
    principal = current()
    if principal and csrf_value(principal, request):
        return _redirect(HOME)
    return _begin(request,origin)


def deep_entry(page):
    from food_order_app import dashboard_deeplink as links
    request,origin=_request("GET")
    if not request or request.headers.get("Origin") not in (None,origin):
        _deny()
    try:
        entry=links.parse_request(request,page)
    except (ValueError,TypeError):
        _deny()
    access.no_store()
    principal=current()
    if principal and csrf_value(principal,request):
        path=links.destination(principal.user,entry)
        if not path:_deny()
        return _redirect(path)
    return _begin(request,origin,entry)


def _begin(request,origin,entry=None):
    config = _config()
    if not config:
        _deny()
    try:
        cache = frappe.cache()
        if not _rate_gate(cache, request, origin):
            return _redirect(HOME + "?access=retry")
        state = STATE_PREFIX + secrets.token_urlsafe(32)
        nonce = secrets.token_urlsafe(32)
        if not _opaque(state[len(STATE_PREFIX):]) or not _opaque(nonce):
            _deny()
        key = _state_key(cache, origin, state, nonce)
        # A real Redis return is required; do not use local cached wrappers or
        # a non-atomic get/delete fallback if Redis is unavailable.
        value=b"v1"
        if entry is not None:
            from food_order_app import dashboard_deeplink as links
            value=links.encode(entry)
        if cache.set(key, value, nx=True, ex=STATE_TTL) is not True:
            return _redirect(HOME + "?access=retry")
    except Exception:
        return _redirect(HOME + "?access=retry")
    app_id, _, path = config
    _clear_dashboard()
    _set_cookie(OAUTH_COOKIE, nonce, httponly=True, ttl=STATE_TTL)
    query = urlencode({"app_id": app_id, "redirect_uri": origin + path, "state": state})
    return _redirect("https://oauth.zaloapp.com/v4/permission?" + query, code=302)


def _consume_state(request, origin, state, code):
    if (not isinstance(state, str) or not state.startswith(STATE_PREFIX)
            or not _opaque(state[len(STATE_PREFIX):]) or not isinstance(code, str)
            or not 1 <= len(code) <= 4096 or not code.isascii()
            or any(ord(c) < 33 or ord(c) == 127 for c in code)):
        return False
    # Frappe merges query/body and flattens duplicate parameters. Check the
    # actual Werkzeug MultiDict, not that merged dictionary.
    if set(request.args) != {"state", "code"}:
        return False
    if request.args.getlist("state") != [state] or request.args.getlist("code") != [code]:
        return False
    nonce = _cookie(request, OAUTH_COOKIE)
    if not nonce:
        return False
    try:
        cache = frappe.cache()
        key = _state_key(cache, origin, state, nonce)
        value=cache.execute_command("GETDEL", key)
        if value==b"v1":
            entry=True
        else:
            from food_order_app import dashboard_deeplink as links
            entry=links.decode(value)
        if not entry:return False
    except Exception:
        return False
    frappe.local.cookie_manager.delete_cookie(OAUTH_COOKIE)
    return entry


def _verified_zalo_profile(config, code):
    app_id, secret, _ = config
    # Reuse the deployed OAuth app and exact fixed provider endpoints. No
    # provider payload/token/errors logged or returned to the browser.
    response = requests.post("https://oauth.zaloapp.com/v4/access_token",
        headers={"Content-Type": "application/x-www-form-urlencoded", "secret_key": secret},
        data={"app_id": app_id, "code": code, "grant_type": "authorization_code"}, timeout=15, allow_redirects=False)
    response.raise_for_status()
    if response.status_code != 200:
        return None
    payload = response.json()
    token = payload.get("access_token") if isinstance(payload, dict) and payload.get("error", 0) in (0, "0") else None
    if not isinstance(token, str) or not 1 <= len(token) <= 16384:
        return None
    response = requests.get("https://graph.zalo.me/v2.0/me", params={"fields": "id"},
                            headers={"access_token": token}, timeout=10, allow_redirects=False)
    response.raise_for_status()
    if response.status_code != 200:
        return None
    profile = response.json()
    if not isinstance(profile, dict) or profile.get("error", 0) not in (0, "0"):
        return None
    external_id = profile.get("id")
    return external_id if isinstance(external_id, str) and 1 <= len(external_id) <= 128 else None


def _remaining(row):
    return max(0, int((get_datetime(row.vote_expires_at) - now_datetime()).total_seconds()))


def _current_row(request, *, lock=False):
    token = _cookie(request, TOKEN_COOKIE)
    if not token:
        return None
    token_hash = _digest(token)
    args = (token_hash, PROVIDER)
    owner = None
    if lock:
        hints = frappe.db.sql("""
            SELECT zalo_user FROM `tabVote Auth Session`
            WHERE token_hash=%s AND provider=%s AND status='Authenticated'
        """, args)
        if len(hints) != 1 or not hints[0][0]:
            return None
        # Same map→authentication lock order as issuance and role revocation.
        owner = access.profile(hints[0][0], lock=True)
        if not owner:
            return None
        args += (owner.name,)
    rows = frappe.db.sql("""
        SELECT name,zalo_user,lunch_session,provider,status,csrf_hash,vote_expires_at
        FROM `tabVote Auth Session`
        WHERE token_hash=%s AND provider=%s AND status='Authenticated'
    """ + (" AND zalo_user=%s FOR UPDATE" if lock else ""), args, as_dict=True)
    if len(rows) != 1:
        return None
    row = rows[0]
    if (row.provider != PROVIDER or row.status != "Authenticated" or row.lunch_session
            or not row.vote_expires_at or _remaining(row) <= 0):
        return None
    user = owner if lock else access.profile(row.zalo_user)
    if not user or not user.zalo_id or row.zalo_user != user.name:
        return None
    return DashboardPrincipal(row, user)


def _leaf_cookies():
    return (
        (False, vote_auth.TOKEN_COOKIE, vote_auth.CSRF_COOKIE),
        (True, "lunch_payment_token", "lunch_payment_csrf"),
    )


def _foreign_leaf(request, person):
    for payment, token_name, csrf_name in _leaf_cookies():
        token_values = request.cookies.getlist(token_name)
        csrf_values = request.cookies.getlist(csrf_name)
        if len(token_values) > 1 or len(csrf_values) > 1:
            return True
        if token_values:
            row = vote_auth._current_session_row(payment=payment)
            if row and row.vote_expires_at and get_datetime(row.vote_expires_at) > now_datetime() and row.zalo_user != person.name:
                return True
    return False


def _clear_foreign_leaf(request, person):
    for payment, token_name, csrf_name in _leaf_cookies():
        token_values = request.cookies.getlist(token_name)
        csrf_values = request.cookies.getlist(csrf_name)
        if len(token_values) > 1 or len(csrf_values) > 1 or (csrf_values and not token_values):
            frappe.local.cookie_manager.delete_cookie([token_name, csrf_name])
        elif token_values:
            row = vote_auth._current_session_row(payment=payment)
            if not row or row.zalo_user != person.name:
                frappe.local.cookie_manager.delete_cookie([token_name, csrf_name])


def current(*, lock=False):
    access.no_store()
    request, _ = _request("POST" if lock else "GET")
    principal = _current_row(request, lock=lock) if request else None
    # Direct OAuth to another actor never silently leaves the old dashboard in
    # control. Return to one explicit fresh dashboard authentication.
    if principal and _foreign_leaf(request, principal.user):
        _clear_dashboard()
        return None
    return principal


def csrf_value(principal, request):
    value = _cookie(request, CSRF_COOKIE)
    if not value or not hmac.compare_digest(principal.row.csrf_hash or "", _digest(value)):
        return None
    return value


def require_post(csrf):
    request, origin = _request("POST")
    if (not request or request.headers.get("Origin") != origin
            or request.headers.get("Sec-Fetch-Site") not in (None, "same-origin")):
        _deny()
    principal = current(lock=True)
    if not principal or not _opaque(csrf):
        _deny()
    cookie = csrf_value(principal, request)
    if not cookie or not hmac.compare_digest(cookie, csrf):
        _deny()
    return principal


def _revoke_browser_grant(row, owner, token):
    # Exact browser bearer digest + row + owner + native provider; never
    # revoke by supplied raw identity or all other sessions of this account.
    frappe.db.sql("""
        UPDATE `tabVote Auth Session` SET status='Revoked'
        WHERE name=%s AND zalo_user=%s AND token_hash=%s
          AND provider=%s AND status='Authenticated'
    """, (row.name, owner, _digest(token), row.provider))


def logout(csrf):
    request, origin = _request("POST")
    if (not request or request.path != "/api/method/food_order_app.dashboard.logout"
            or request.headers.get("Origin") != origin
            or request.headers.get("Sec-Fetch-Site") not in (None,"same-origin")
            or not _opaque(csrf)):
        _deny()
    # Logging out is intentionally not an object/business action: even when
    # a foreign leaf cookie is present, the independently valid Dashboard
    # grant can be revoked. The other actor's native grant is never touched.
    principal = _current_row(request, lock=True)
    expected = csrf_value(principal, request) if principal else None
    if not expected or not hmac.compare_digest(expected,csrf):
        _deny()
    owner = principal.user.name
    _revoke_browser_grant(principal.row,owner,_cookie(request,TOKEN_COOKIE))
    for payment,token_name,csrf_name in _leaf_cookies():
        token = _cookie(request,token_name)
        if token:
            row = vote_auth._current_session_row(payment=payment)
            if (row and row.zalo_user == owner and row.vote_expires_at
                    and get_datetime(row.vote_expires_at)>now_datetime()):
                # The Dashboard map lock is already held. The conditional UPDATE
                # locks only this actor's exact bearer row, not any foreign map.
                _revoke_browser_grant(row,owner,token)
    frappe.db.commit()
    frappe.local.cookie_manager.delete_cookie([TOKEN_COOKIE,CSRF_COOKIE,OAUTH_COOKIE,
        vote_auth.TOKEN_COOKIE,vote_auth.CSRF_COOKIE,"lunch_payment_token","lunch_payment_csrf"])
    return _redirect(HOME)


def _issue_dashboard(request, external_id, *, entry=None):
    # Index unique Zalo ID; verify equality again under map lock. No auto-user,
    # role or wallet creation for a dashboard login.
    name = frappe.db.get_value(access.MAP, {"zalo_id": external_id}, "name")
    person = access.profile(name, lock=True) if name else None
    if not person or person.zalo_id != external_id:
        return False
    path=HOME
    if entry is not None:
        from food_order_app import dashboard_deeplink as links
        path=links.destination(person,entry)
        if not path:return False
    row, token, csrf = vote_auth._new_vote_session(None, person.name, provider=PROVIDER,
        conference=True, verified_external_id=external_id)
    ttl = _remaining(row)
    if ttl <= 0:
        return False
    expires = _browser_expiry(row)
    frappe.db.commit()
    _clear_foreign_leaf(request, person)
    _set_cookie(TOKEN_COOKIE, token, httponly=True, ttl=ttl, expires=expires)
    _set_cookie(CSRF_COOKIE, csrf, httponly=False, ttl=ttl, expires=expires)
    return path if entry is not None else True


def callback(code, state):
    """Called only by the existing callback's dedicated, exact purpose branch."""
    request, origin = _request("GET")
    access.no_store()
    config = _config() if request else None
    if not config or request.path != config[2]:
        return _redirect(HOME + "?access=retry")
    entry=_consume_state(request, origin, state, code)
    if not entry:return _redirect(HOME + "?access=retry")
    try:
        external_id = _verified_zalo_profile(config, code)
        issued=(_issue_dashboard(request,external_id,entry=entry) if isinstance(entry,dict)
                else _issue_dashboard(request,external_id)) if external_id else False
        if not issued:
            frappe.db.rollback()
            return _redirect(HOME + "?access=retry")
        return _redirect(issued if isinstance(issued,str) else HOME)
    except Exception:
        frappe.db.rollback()
        # Redis state has already been consumed. Never log secrets or re-arm it.
        return _redirect(HOME + "?access=retry")


def issue_child(principal, scope, session=None, *, expires_at=None):
    # Only open_target calls this after current role/target checks with the
    # map and dashboard auth lock held. Existing providers and leaf APIs stay
    # unchanged. Never accept a provider, owner or expiry from the client.
    if scope not in ("daily", "payment", "conference") or (scope == "daily") != bool(session):
        _deny()
    provider = "Zalo payment OAuth callback" if scope == "payment" else "Zalo OAuth callback"
    parent_expiry = get_datetime(principal.row.vote_expires_at)
    expiry = min(parent_expiry, get_datetime(expires_at)) if expires_at is not None else parent_expiry
    row, token, csrf = vote_auth._new_vote_session(session, principal.user.name, provider=provider,
        conference=scope != "daily", verified_external_id=principal.user.zalo_id, expires_at=expiry)
    frappe.db.commit()
    ttl = _remaining(row)
    if ttl <= 0:
        _deny()
    payment = scope == "payment"
    _set_cookie("lunch_payment_token" if payment else vote_auth.TOKEN_COOKIE, token, httponly=True, ttl=ttl)
    _set_cookie("lunch_payment_csrf" if payment else vote_auth.CSRF_COOKIE, csrf, httponly=False, ttl=ttl)
