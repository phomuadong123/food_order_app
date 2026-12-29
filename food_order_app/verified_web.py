"""Session-backed identity for the opted-in VPTUTQ website."""
from urllib.parse import parse_qs, urlencode, urlsplit
import json
import hmac

import frappe
from frappe.utils import now_datetime

from food_order_app.conference import access
from food_order_app.lunch_extensions import vote_auth
from food_order_app import qa_origin
from food_order_app.release_policy import production_origin, strict_web_enabled

DAILY_PROVIDER = "Zalo OAuth callback"
PAYMENT_PROVIDER = "Zalo payment OAuth callback"


def require_profile(scope, session=None, *, methods=("GET",), allow_inactive=False, form_csrf=None, return_row=False):
    access.no_store()
    request = getattr(frappe.local, "request", None)
    if not request or request.method not in methods or not vote_auth.is_vote_oauth_origin(production_origin()):
        _deny()
    is_payment = scope == "payment"
    mutation = request.method == "POST"
    if mutation and request.headers.get("Sec-Fetch-Site") not in (None, "same-origin"):
        _deny()
    if form_csrf is not None:
        if not mutation or scope != "daily":
            _deny()
        row = vote_auth.require_vote_csrf(payment=False, return_row=True, form_value=form_csrf)
    else:
        row = (vote_auth.require_vote_csrf(payment=is_payment, return_row=True) if mutation
               else vote_auth._current_session_row(payment=is_payment))
    provider = PAYMENT_PROVIDER if is_payment else DAILY_PROVIDER
    if (not row or row.provider != provider or row.status != "Authenticated" or not row.vote_expires_at
            or row.vote_expires_at <= now_datetime() or row.lunch_session != session
            or (not is_payment and not session) or (not allow_inactive and not row.is_active)):
        _deny()
    person = access.profile(row.zalo_user, lock=mutation)
    if not person or not person.zalo_id or (not allow_inactive and not person.is_active):
        _deny()
    return (person, row) if return_row else person


def resume_entry(scope,session=None):
    """Only resume an existing exact scoped verified cookie + CSRF pair.
    No child grant, raw identity or session extension on a GET.
    """
    request=getattr(frappe.local,"request",None)
    command="start_vote" if scope=="daily" else "payment_request" if scope=="payment" else None
    if (not command or not request or request.method!="GET" or request.scheme!="https"
            or request.path!="/api/method/food_order_app.api."+command
            or request.headers.get("Origin") not in (None,production_origin())
            or request.headers.get("Sec-Fetch-Mode") not in (None,"navigate")
            or request.headers.get("Sec-Fetch-Dest") not in (None,"document")
            or request.headers.get("Sec-Fetch-Site") not in (None,"same-origin","same-site","none","cross-site")
            or (request.headers.get("Sec-Fetch-Site")=="cross-site"
                and (request.headers.get("Sec-Fetch-Mode")!="navigate" or request.headers.get("Sec-Fetch-Dest")!="document"))):return False
    raw=request.args.to_dict(flat=False)
    if scope=="daily":
        if raw and raw!={"session":[session]}:return False
    elif raw:return False
    try:
        _,row=require_profile(scope,session,allow_inactive=scope=="payment",return_row=True)
    except frappe.PermissionError:
        return False
    from food_order_app import dashboard_auth
    csrf=dashboard_auth._cookie(request,"lunch_payment_csrf" if scope=="payment" else vote_auth.CSRF_COOKIE)
    return bool(csrf and hmac.compare_digest(row.csrf_hash or "",vote_auth._digest(csrf)))


def _qa_request_kind():
    """Explicit site binding AND trusted origin; broad demo flags are never authority."""
    site = getattr(frappe.local, "site", None)
    if (not site or site == "vptutq.localhost" or frappe.conf.get("vptutq_qa_site") != site):
        return None
    origin = qa_origin.configured(site, frappe.conf)
    if not origin:
        return None
    request = getattr(frappe.local, "request", None)
    if request is None:
        return "bootstrap" if getattr(frappe.session, "user", None) == "Administrator" else None
    if qa_origin.local_mock_request(origin, request):
        return "loopback"
    if qa_origin.match_slot(origin, request) and getattr(frappe.flags, "vptutq_presentation", None):
        # The flag is assigned by the server's authenticated presentation request hook.
        return "slot"
    return None


def _qa_daily_id(scope, session, supplied, mutation):
    kind = _qa_request_kind()
    if scope != "daily" or not session or not kind:
        _deny()
    if kind == "slot":
        from food_order_app.demo_vote import _identity
        user = _identity(session, mutation=mutation)
        # Internal adapters may pass the same already-verified account; never use
        # a mismatched or caller-chosen one. Principal and scope come from the server.
        if not user or not user.zalo_id or (supplied is not None and supplied != user.zalo_id):
            _deny()
        return user.zalo_id
    if kind == "bootstrap":
        from food_order_app.demo_access import enabled
        from food_order_app.demo_fixtures import synthetic_daily_participant_ids
        if not mutation or not enabled() or not isinstance(supplied, str) or supplied not in synthetic_daily_participant_ids():
            _deny()
        return supplied
    if kind != "loopback" or supplied is not None:
        _deny()
    request = frappe.local.request
    if request.method != ("POST" if mutation else "GET"):
        _deny()
    row = vote_auth._current_session_row()
    principal = vote_auth.get_current_vote_principal(required=True)
    if (not row or row.provider != "Local daily demo" or not principal or principal.vote_session != row.name
            or principal.lunch_session != session):
        _deny()
    person = access.profile(principal.zalo_user)
    if not access.eligible(person) or not person.zalo_id:
        _deny()
    if mutation:
        if request.headers.get("Sec-Fetch-Site") != "same-origin":
            _deny()
        vote_auth.require_vote_csrf()
    return person.zalo_id


def _explicit_id_claim(request, supplied):
    """The legacy parameter is a matching assertion, never an identity source.

    Inspect the actual transport before Frappe's merged/flattened arguments.
    A JSON client can also assert the ID, but duplicate keys are refused.
    """
    query = request.args.getlist("zalo_id")
    form = request.form.getlist("zalo_id")
    raw = query + form
    if request.is_json:
        size = request.content_length
        if type(size) is not int or not 0 < size <= 65536:
            _deny()
        try:
            pairs = json.loads(request.get_data(cache=True), object_pairs_hook=lambda value: value)
            if not isinstance(pairs, list) or any(not isinstance(item, tuple) or len(item) != 2 for item in pairs):
                _deny()
            raw += [value for key, value in pairs if key == "zalo_id"]
        except (ValueError, TypeError, UnicodeError):
            _deny()
    if len(raw) > 1 or (raw and (type(raw[0]) is not str or raw[0] != supplied)):
        _deny()
    if supplied is not None and (not raw or type(supplied) is not str or not supplied):
        _deny()
    return supplied


def derive_id(scope, session=None, supplied=None, *, mutation=False, allow_inactive=False):
    if not strict_web_enabled():
        return _qa_daily_id(scope, session, supplied, mutation)
    methods = ("POST",) if mutation else ("GET",)
    person = require_profile(scope, session, methods=methods, allow_inactive=allow_inactive)
    claim = _explicit_id_claim(frappe.local.request, supplied)
    if claim is not None and claim != person.zalo_id:
        _deny()
    return person.zalo_id


def site_page(scope, path, session=None, *, allow_inactive=False):
    if not strict_web_enabled():
        kind = _qa_request_kind()
        request = getattr(frappe.local, "request", None)
        if scope != "daily" or not session or not request or request.method != "GET":
            _deny()
        if kind == "slot":
            _qa_daily_id(scope, session, None, False)
        elif kind == "loopback":
            if "zalo_id" in request.args:
                _deny()
            if frappe.session.user != "Guest":
                _qa_daily_id(scope, session, None, False)
                return True  # cookie-only JS transport; no URL identity
        else:
            _deny()
        # The isolated payment demo uses its own signed mock gateway, not /payment.
        return False
    access.no_store()
    request = frappe.local.request
    if request.method != "GET" or request.scheme != "https" or not vote_auth.is_vote_oauth_origin(production_origin()):
        _deny()
    ids = request.args.getlist("zalo_id")
    sessions = request.args.getlist("session")
    if len(ids) > 1 or len(sessions) > 1 or (ids and (type(ids[0]) is not str or not ids[0])):
        _deny()
    if scope != "payment" and (sessions != [session] or not session or not frappe.db.exists("Lunch Session", session)):
        frappe.throw("Vui lòng mở đường dẫn đăng ký ăn từ Zalo.", frappe.PermissionError)
    query = "?" + urlencode({"session": session}) if session else ""
    try:
        person = require_profile(scope, session, allow_inactive=allow_inactive)
    except frappe.PermissionError:
        # A raw legacy ID never establishes a native session or goes to the
        # provider as authority. Start the already-approved OAuth flow.
        command = "payment_request" if scope == "payment" else "start_vote"
        _redirect("/api/method/food_order_app.api." + command + query)
    if ids and ids[0] != person.zalo_id:
        _deny()
    canonical = {"session": session} if session else {}
    # Payment accepts a legacy ID only as the matching assertion above.
    # The verified cookie is sufficient for every Payment API, so never
    # expose that identifier in its canonical browser URL. Vote retains
    # its existing session/ID transport.
    if scope != "payment":
        canonical["zalo_id"] = person.zalo_id
    destination = path + ("?" + urlencode(canonical) if canonical else "")
    if request.args.to_dict(flat=False) != parse_qs(urlsplit(destination).query):
        _redirect(destination)
    return True


def _redirect(location):
    frappe.flags.redirect_location = location
    raise frappe.Redirect


def _deny():
    frappe.throw("Phiên truy cập không hợp lệ. Vui lòng mở lại đường dẫn từ Zalo.", frappe.PermissionError)
