"""Opt-in VPTUTQ Internet boundary; private inherited deployments unchanged.

The public backend must be a separate process, not the private management
backend. This policy is defence in depth, not a tunnel/firewall replacement.
Only the exact observed customer methods are allowed on public HTTPS.
"""
import ipaddress
import json
import os
import re
from urllib.parse import urlsplit

import frappe

from food_order_app.release_policy import production_origin

FLAG = "vptutq_public_service_guard"
PRIVATE_ENV = "VPTUTQ_PRIVATE_MANAGEMENT"
PRIVATE_ORIGIN_KEY = "vptutq_private_management_origin"
SERVICE_USERS_KEY = "vptutq_legacy_service_users"
STATIC_PATHS_KEY = "vptutq_public_static_paths"

# Deliberate explicit app-method roster, not a namespace wildcard.
GET_METHODS = frozenset({
    'food_order_app.api.get_my_session_transactions',
    'food_order_app.api.get_order_status',
    'food_order_app.api.get_session_votes',
    'food_order_app.api.get_support_group_info',
    'food_order_app.api.get_user_activation_status',
    'food_order_app.api.payment_request',
    'food_order_app.api.start_conference_vote',
    'food_order_app.api.start_vote',
    'food_order_app.api.zalo_callback',
    'food_order_app.conference.api.catalog',
    'food_order_app.conference.api.conferences',
    'food_order_app.conference.api.daily_totals',
    'food_order_app.conference.api.detail',
    'food_order_app.conference.api.invited_people',
    'food_order_app.organization_catalog.options',
    'food_order_app.organization_catalog.template',
    'food_order_app.organization_catalog.manage_list',
    'food_order_app.organization_catalog.manage_export',
    'food_order_app.conference.api.preview',
    'food_order_app.conference.api.service_plan',
    'food_order_app.conference.api.tracking_count',
    'food_order_app.conference.api.vote',
    'food_order_app.conference.api.zalo_users',
    'food_order_app.conference.spreadsheets.export_xlsx',
    'food_order_app.dashboard.start_dashboard',
    'food_order_app.dashboard.profile',
    'food_order_app.payment.check_zalo_admin',
    'food_order_app.payment.get_payment_requests',
    'food_order_app.vptutq_events.api.directory',
    'food_order_app.vptutq_events.api.follower_sync_history',
    'food_order_app.vptutq_events.api.download_invitation',
    'food_order_app.vptutq_events.api.event_audit',
    'food_order_app.vptutq_events.api.event_detail',
    'food_order_app.vptutq_events.api.event_edit_data',
    'food_order_app.vptutq_events.api.event_guests',
    'food_order_app.vptutq_events.api.event_meal_candidates',
    'food_order_app.vptutq_events.api.meal_notice_candidates',
    'food_order_app.vptutq_events.api.event_meal_notice_logs',
    'food_order_app.vptutq_events.api.event_meal_notices',
    'food_order_app.vptutq_events.api.event_meals',
    'food_order_app.vptutq_events.api.event_notice_logs',
    'food_order_app.vptutq_events.api.event_notices',
    'food_order_app.vptutq_events.api.group_members',
    'food_order_app.vptutq_events.api.group_selection',
    'food_order_app.vptutq_events.api.groups',
    'food_order_app.vptutq_events.api.list_events',
    'food_order_app.vptutq_events.api.meal_agencies',
    'food_order_app.vptutq_events.inbound_polling.event_inbound_logs',
    'food_order_app.vptutq_events.reporting.filter_options',
    'food_order_app.vptutq_events.reporting.meal_guests',
    'food_order_app.vptutq_events.reporting.personal_history',
    'food_order_app.vptutq_events.reporting.report',
})
POST_METHODS = frozenset({
    'food_order_app.api.cancel_vote',
    'food_order_app.api.get_menu',
    'food_order_app.api.payment_from_vote',
    'food_order_app.api.vote',
    'food_order_app.conference.api.add_guests',
    'food_order_app.conference.api.record_response',
    'food_order_app.conference.api.remove_guest',
    'food_order_app.conference.api.respond',
    'food_order_app.conference.api.save_catalog',
    'food_order_app.conference.api.save_conference',
    'food_order_app.conference.api.send',
    'food_order_app.conference.api.send_tracking',
    'food_order_app.conference.api.transition',
    'food_order_app.conference.api.update_service',
    'food_order_app.conference.spreadsheets.import_xlsx',
    'food_order_app.dashboard.enter',
    'food_order_app.dashboard.logout',
    'food_order_app.dashboard.save_profile',
    'food_order_app.organization_catalog.preview_import',
    'food_order_app.organization_catalog.apply_import',
    'food_order_app.organization_catalog.save_item',
    'food_order_app.organization_catalog.set_item_state',
    'food_order_app.lunch_extensions.admin.admin_get_session_context',
    'food_order_app.lunch_extensions.admin.admin_get_session_menu_items',
    'food_order_app.lunch_extensions.admin.admin_list_active_orders',
    'food_order_app.lunch_extensions.admin.admin_search_users',
    'food_order_app.lunch_extensions.requests.admin_decide_adjustment_request',
    'food_order_app.lunch_extensions.requests.admin_direct_cancel',
    'food_order_app.lunch_extensions.requests.admin_direct_supplement',
    'food_order_app.lunch_extensions.requests.admin_get_adjustment_history',
    'food_order_app.lunch_extensions.requests.admin_list_pending_adjustment_requests',
    'food_order_app.lunch_extensions.requests.get_extension_capability',
    'food_order_app.lunch_extensions.requests.get_my_adjustment_requests',
    'food_order_app.lunch_extensions.requests.get_my_cancellable_orders',
    'food_order_app.lunch_extensions.requests.get_my_session_request_capability',
    'food_order_app.lunch_extensions.requests.get_session_menu_items',
    'food_order_app.lunch_extensions.requests.submit_cancellation_request',
    'food_order_app.lunch_extensions.requests.submit_supplement_request',
    'food_order_app.lunch_extensions.statistics.admin_get_monthly_statistics',
    'food_order_app.lunch_extensions.statistics.get_session_summary',
    'food_order_app.lunch_extensions.undo.preview_undo',
    'food_order_app.lunch_extensions.undo.undo_adjustment',
    'food_order_app.payment.approve_payment_request',
    'food_order_app.payment.create_payment_request',
    'food_order_app.payment.preview_payment_request',
    'food_order_app.payment.read_payment_preview',
    'food_order_app.vptutq_events.api.archive_group',
    'food_order_app.vptutq_events.api.create_event',
    'food_order_app.vptutq_events.api.create_meals',
    'food_order_app.vptutq_events.api.schedule_meal_notices',
    'food_order_app.vptutq_events.api.respond',
    'food_order_app.vptutq_events.api.retry_notice',
    'food_order_app.vptutq_events.api.save_group',
    'food_order_app.vptutq_events.api.save_guest_profile',
    'food_order_app.vptutq_events.api.sync_followers',
    'food_order_app.vptutq_events.api.selection_people',
    'food_order_app.vptutq_events.api.update_basic',
    'food_order_app.vptutq_events.api.update_event',
    'food_order_app.vptutq_events.api.update_meal_basic',
    'food_order_app.vptutq_events.reporting.export_report',
})
ROOT_POST_COMMANDS = frozenset({
    "food_order_app.api.get_menu",
})
CALLBACK = "food_order_app.api.zalo_callback"
# Source-confirmed website aliases; no arbitrary website route or cmd dispatch.
DOCUMENT_NAMES = frozenset({
    "index", "trang-chu", "vote", "payment", "lunch_extension_statistics",
    "com-hoi-nghi", "xac-nhan-com-hoi-nghi", "su-kien", "khach-moi", "danh-muc-dung-chung",
    "nhom-khach-moi", "lich-su-ca-nhan", "bao-cao-su-kien", "thong-tin-ca-nhan",
})
DOCUMENT_PATHS = frozenset({"/"}) | frozenset(
    path for name in DOCUMENT_NAMES for path in ("/" + name, "/" + name + ".html", "/" + name + "/")
)
ROOT_PATHS = frozenset({"/", "/index", "/index.html"})
APP_STATIC = frozenset({
    '/assets/food_order_app/css/conference.css',
    '/assets/food_order_app/css/lunch_extension_statistics.css',
    '/assets/food_order_app/css/lunch_extensions_vote.css',
    '/assets/food_order_app/css/vptutq_events.css',
    '/assets/food_order_app/css/vptutq_home.css',
    '/assets/food_order_app/css/vptutq_profile.css',
    '/assets/food_order_app/css/vptutq_org_selector.css',
    '/assets/food_order_app/css/vptutq_catalog_admin.css',
    '/assets/food_order_app/css/vptutq_theme.css',
    '/assets/food_order_app/images/logo.svg',
    '/assets/food_order_app/js/conference.js',
    '/assets/food_order_app/js/lunch_extension_statistics.js',
    '/assets/food_order_app/js/lunch_extensions_vote.js',
    '/assets/food_order_app/js/verified_web.js',
    '/assets/food_order_app/js/vptutq_confirm.js',
    '/assets/food_order_app/js/vptutq_events_admin.js',
    '/assets/food_order_app/js/vptutq_events_base.js',
    '/assets/food_order_app/js/vptutq_events_meals.js',
    '/assets/food_order_app/js/vptutq_events_notice_history.js',
    '/assets/food_order_app/js/vptutq_events_reports.js',
    '/assets/food_order_app/js/vptutq_home.js',
    '/assets/food_order_app/js/vptutq_account.js',
    '/assets/food_order_app/js/vptutq_profile.js',
    '/assets/food_order_app/js/vptutq_org_selector.js',
    '/assets/food_order_app/js/vptutq_catalog_admin.js',
    '/assets/food_order_app/js/vptutq_ui.js',
    '/assets/food_order_app/js/vptutq_timeline.js',
    '/css/payment.css',
    '/css/vote.css',
    '/js/payment.js',
    '/js/vote.js',
})
SERVICE_FAMILIES = frozenset({"scheduler", "works"})
MAX_JSON_RPC_BYTES = 65536
SAFE_STATIC = re.compile(r"/(?:[A-Za-z0-9_.-]+/)*[A-Za-z0-9_.-]+\Z", re.ASCII)
SAFE_SERVICE_USER = re.compile(r"[^\s\x00-\x1f\x7f]{1,140}\Z")


def _deny():
    # Never echo command, URL, headers, provider identity or credential.
    frappe.flags.conference_no_store = True
    frappe.flags.disable_traceback = True
    frappe.throw("Không có quyền truy cập chức năng này.", frappe.PermissionError)


def enabled():
    value = frappe.conf.get(FLAG)
    if value is None or value is False:
        return False
    if value is not True:
        _deny()
    return True


def _exact_https_origin(value):
    try:
        if not isinstance(value, str) or not 1 <= len(value) <= 255:
            return None
        u = urlsplit(value)
        if (u.scheme != "https" or not u.hostname or u.username is not None or u.password is not None
                or u.path or u.query or u.fragment or u.port == 0
                or value != "https://" + u.netloc or any(ch.isspace() for ch in value)):
            return None
        return value
    except (ValueError, TypeError):
        return None


def _matches_origin(request, origin):
    return bool(request and origin and request.scheme == "https"
                and request.host == urlsplit(origin).netloc)


def _private_backend_request(request, origin=None):
    # This flag belongs ONLY to a distinct private-only backend process.
    # The public backend must never set it; Host/forwarded headers cannot
    # choose the execution mode. Validate the actual WSGI peer before ProxyFix.
    if os.environ.get(PRIVATE_ENV) != "on":
        return False
    private = _exact_https_origin(frappe.conf.get(PRIVATE_ORIGIN_KEY))
    origin = origin or production_origin()
    if not origin or private == origin or not _matches_origin(request, private):
        return False
    try:
        outer = request.environ.get("werkzeug.proxy_fix.orig", {})
        if not isinstance(outer, dict):
            return False
        peer = outer.get("REMOTE_ADDR", request.environ.get("REMOTE_ADDR"))
        return ipaddress.ip_address(peer).is_loopback
    except (ValueError, TypeError, AttributeError):
        return False


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON field")
        result[key] = value
    return result


def _effective_command(request):
    # Frappe v15.103.3 app.py routes form_dict.cmd BEFORE frappe.api.handle.
    # Compare the actual parsed dispatch value to its original single source.
    # No query/form/body ambiguity, JSON duplicate/empty command, or alias
    # override on a path that would otherwise look harmless to a proxy.
    try:
        raw = request.args.getlist("cmd") + request.form.getlist("cmd")
        if request.is_json:
            size = request.content_length
            if type(size) is not int or not 0 < size <= MAX_JSON_RPC_BYTES or raw:
                _deny()
            body = json.loads(request.get_data(cache=True), object_pairs_hook=_unique_object)
            if not isinstance(body, dict):
                _deny()
            if "cmd" in body:
                raw = [body["cmd"]]
        actual = frappe.form_dict.get("cmd")
    except (TypeError, ValueError, UnicodeError, AttributeError):
        _deny()
    if len(raw) > 1:
        _deny()
    if not raw:
        if actual not in (None, ""):
            _deny()
        return None
    value = raw[0]
    if not isinstance(value, str) or not value or len(value) > 200 or actual != value:
        _deny()
    return value


def _static_path_allowed(path):
    if path in APP_STATIC:
        return True
    # Exact inspected built Frappe asset manifest entries, not /assets/*.
    # Public logo may be an exact app image or an exact owner-published file.
    paths = frappe.conf.get(STATIC_PATHS_KEY) or []
    if not isinstance(paths, list) or len(paths) > 512 or any(not isinstance(x, str) for x in paths):
        _deny()
    if path not in paths:
        return False
    if not SAFE_STATIC.fullmatch(path) or any(x in (".", "..") for x in path.split("/")):
        return False
    if path in ("/website_script.js", "/favicon.ico"):
        return True
    if path.startswith("/assets/frappe/") and path.rsplit(".", 1)[-1].lower() in {
        "js", "css", "woff", "woff2", "ttf", "otf", "svg", "png", "jpg", "jpeg", "gif", "webp", "ico"
    }:
        return True
    if ((path.startswith("/assets/food_order_app/images/") or path.startswith("/files/"))
            and (path == frappe.conf.get("vptutq_brand_logo")
                 or (path == "/files/vptutq-logo-tuyen-quang-824c934b-447.png"
                     and path == frappe.conf.get("vptutq_brand_header_logo")))
            and path.rsplit(".", 1)[-1].lower() in {"svg", "png", "jpg", "jpeg", "webp", "ico"}):
        return True
    return False


def guard_request():
    """Before-request hook; default-off preserves the inherited private mode."""
    if not enabled():
        return
    request = getattr(frappe.local, "request", None)
    if not request:
        _deny()
    origin = production_origin()
    if not origin:
        _deny()
    role = os.environ.get(PRIVATE_ENV, "")
    if role == "on":
        if _private_backend_request(request, origin):
            return
        _deny()
    if role not in ("", "0") or not _matches_origin(request, origin):
        _deny()
    cmd = _effective_command(request)
    path, method = request.path, request.method
    if path.startswith("/api/method/"):
        target = path.removeprefix("/api/method/")
        if cmd is not None and cmd != target:
            _deny()
        if target == CALLBACK and path != os.environ.get("ZALO_REDIRECT_URI"):
            _deny()
        if (method == "GET" and target in GET_METHODS) or (method == "POST" and target in POST_METHODS):
            return
        _deny()
    # Only the actually configured alternate callback alias. Never allow
    # generic /api/v1, /api/v2, resource/document/doctype or framework RPC.
    if path == "/api/v1/method/" + CALLBACK:
        if method == "GET" and path == os.environ.get("ZALO_REDIRECT_URI") and cmd in (None, CALLBACK):
            return
        _deny()
    if cmd is not None:
        # Existing Vote menu frappe.call can use an exact root form cmd.
        # Verified support now uses its own GET path. No query/body override.
        if (path in ROOT_PATHS and method == "POST" and cmd in ROOT_POST_COMMANDS
                and request.mimetype == "application/x-www-form-urlencoded"
                and request.args.getlist("cmd") == [] and request.form.getlist("cmd") == [cmd]):
            return
        _deny()
    if method in ("GET", "HEAD") and (path in DOCUMENT_PATHS or _static_path_allowed(path)):
        return
    _deny()


def _service_users(family):
    value = frappe.conf.get(SERVICE_USERS_KEY)
    if not isinstance(value, dict) or set(value) - SERVICE_FAMILIES:
        return ()
    users = value.get(family, [])
    # Explicit dedicated enabled Frappe User names, not a customer Zalo role.
    if (not isinstance(users, list) or not 1 <= len(users) <= 8
            or any(not isinstance(u, str) or not SAFE_SERVICE_USER.fullmatch(u)
                   or u in ("Guest", "Administrator") for u in users)
            or len(set(users)) != len(users)):
        return ()
    return tuple(users)


def require_private_service(family):
    """First operation in each inherited service RPC, before try/IO."""
    if not enabled():
        return
    if family not in SERVICE_FAMILIES or not production_origin():
        _deny()
    user = getattr(frappe.session, "user", None)
    request = getattr(frappe.local, "request", None)
    if request is None:
        # Standard native bench job / worker, not a request or caller header.
        if user == "Administrator":
            return
        _deny()
    if not _private_backend_request(request):
        _deny()
    # Frappe application.validate_auth has already run before the actual RPC.
    # Check its native current authenticated identity *and* dedicated account
    # allowlist. Header shape is never authority: require the standard token
    # channel, no alternate doctype auth source, and no non-Guest session
    # cookie / login-manager browser user. Never log or persist key/secret.
    header = request.headers.get("Authorization", "")
    parts = header.split(" ") if isinstance(header, str) else []
    login = getattr(frappe.local, "login_manager", None)
    if (len(parts) != 2 or parts[0].lower() != "token" or not 3 <= len(parts[1]) <= 512
            or parts[1].count(":") != 1 or not all(parts[1].split(":"))
            or any(ch.isspace() or ch == "," for ch in parts[1])
            or request.headers.get("Frappe-Authorization-Source") is not None
            or request.cookies.getlist("sid") not in ([], ["Guest"])
            or getattr(login, "user", None) not in ("", "Guest")
            or not isinstance(user, str) or user not in _service_users(family)
            or not frappe.db.get_value("User", user, "enabled")):
        _deny()
