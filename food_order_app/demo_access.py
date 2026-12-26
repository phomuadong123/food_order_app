"""Account-bound entry links for the isolated local presentation environment."""

import hashlib
import hmac
import json
import os
import secrets
from datetime import timedelta
from urllib.parse import parse_qs, urlencode, urlsplit

import frappe
from frappe.utils import get_datetime, now_datetime

from food_order_app import qa_origin
from food_order_app.conference import access
from food_order_app.conference.demo import demo_site
from food_order_app.lunch_extensions import vote_auth

PROVIDER = "VPTUTQ presentation"
KEY = "vptutq_presentation"
CONFERENCE_CODES = ("TN01", "TN02", "TN03", "TN04", "TN05", "TN06", "TN07", "TN08", "TN09")
CONFERENCE_READ = frozenset({
    "capabilities", "conferences", "catalog", "detail", "vote", "service_plan", "daily_totals",
    "preview", "zalo_users", "tracking_count",
})
CONFERENCE_WRITE = frozenset({"respond", "record_response", "transition", "add_guests", "remove_guest",
                              "send", "send_tracking", "update_service", "save_conference", "save_catalog"})


def enabled():
    return bool(demo_site() and os.environ.get("VPTUTQ_PRESENTATION") == "1" and qa_origin.current())


def match_host():
    request = getattr(frappe.local, "request", None)
    return qa_origin.match_slot(qa_origin.current(), request)


def get_registry():
    return json.loads(frappe.db.get_default(KEY) or "{}")


def token_for(registry, slot):
    return hmac.new(registry["secret"].encode(), slot.encode(), hashlib.sha256).hexdigest()


def entry_url(registry, slot):
    origin = qa_origin.current()
    if not origin:
        _deny()
    return f"{origin.slot_origin(slot)}/trai-nghiem#{token_for(registry, slot)}"


def grant():
    host = match_host()
    if not enabled() or not host:
        return None
    registry = get_registry()
    if not registry or get_datetime(registry["expires"]) <= now_datetime():
        return None
    current = registry["grants"].get(host[1])
    if current and current.get("qa_only"):
        if not current.get("qa_until") or get_datetime(current["qa_until"]) <= now_datetime():
            return None
    return current


def session_allowed(row):
    current = grant()
    return bool(current and row.name and row.provider == f"{PROVIDER}:{match_host()[1]}"
                and row.zalo_user == current.get("user") and row.lunch_session == current.get("session")
                and access.role(access.profile(row.zalo_user)) == current.get("role"))


def _conference_names():
    return set(frappe.get_all("Meal Conference", or_filters=[
        ["conference_code", "in", CONFERENCE_CODES], ["conference_code", "like", "TN-%"],
    ], pluck="name"))


def _deny():
    frappe.throw("Đường dẫn trải nghiệm đã hết hạn hoặc không có quyền truy cập.", frappe.PermissionError)


def check_request():
    host = match_host()
    if not host:
        request = getattr(frappe.local, "request", None)
        if request and qa_origin.reserved(request.host):
            _deny()
        return
    access.no_store()
    current = grant()
    if not current:
        _deny()
    request = frappe.local.request
    path = request.path
    command = path.removeprefix("/api/method/")
    form_command = frappe.form_dict.get("cmd")
    if form_command:
        if current["scope"] != "daily" or path != "/" or not isinstance(form_command, str):
            _deny()
        command = form_command
    if path == "/website_script.js" and request.method == "GET":
        return
    if path == "/trai-nghiem" or command == "food_order_app.demo_access.redeem":
        return
    row = vote_auth._current_session_row()
    if (not row or row.status != "Authenticated" or not session_allowed(row)
            or get_datetime(row.vote_expires_at) <= now_datetime()):
        _deny()
    frappe.flags.vptutq_presentation = current
    args = frappe.form_dict
    scope = current["scope"]
    if scope == "conference":
        if path == "/com-hoi-nghi" and current["role"] in access.MANAGER_ROLES:
            return
        if path == access.VOTE_PATH and args.get("conference") in _conference_names():
            return
        api_prefix = "food_order_app.conference.api."
        if command.startswith(api_prefix):
            method = command.removeprefix(api_prefix)
            if method in CONFERENCE_READ | CONFERENCE_WRITE:
                if method == "catalog" and args.get("kind") != "agency":
                    _deny()
                if method == "save_catalog" and (args.get("kind") != "agency" or args.get("name")):
                    _deny()
                name = args.get("conference") or (args.get("name") if method in ("detail", "save_conference") else None)
                if name and name not in _conference_names():
                    _deny()
                return
        if command == "food_order_app.conference.spreadsheets.export_xlsx":
            if args.get("kind") in ("conference", "service", "daily", "conferences", "invite_template", "agency"):
                if not args.get("conference") or args.conference in _conference_names():
                    return
        if command == "food_order_app.conference.spreadsheets.import_xlsx" and args.get("kind") == "invite":
            if args.get("conference") in _conference_names():
                return
    if scope == "daily" and _daily_request(path, command, current, args):
        return
    if (scope == "payment" or scope == "daily") and (
        path == "/nap-tien-trai-nghiem" or command in {
            "food_order_app.demo_payment.read_wallet", "food_order_app.demo_payment.request_credit",
            "food_order_app.demo_payment.decide", "food_order_app.demo_payment.cleanup_test_run",
        }
    ):
        return
    _deny()


def _clean_page_url(path, args, entry):
    if path in ("/vote", "/lunch_extension_statistics") and entry["scope"] == "daily":
        return path + "?" + urlencode({"session": entry["session"]})
    if path == "/nap-tien-trai-nghiem" and entry["scope"] in ("daily", "payment"):
        return path
    if entry["scope"] == "conference":
        if path == access.MANAGE_PATH:
            return access.target(view=args.get("view"))
        if path == access.VOTE_PATH and args.get("conference"):
            return access.target(args["conference"])
    _deny()


def _clean_entry_target(entry):
    stored = urlsplit(entry["target"])
    if stored.scheme or stored.netloc or stored.fragment:
        _deny()
    args = {name: values[0] for name, values in parse_qs(stored.query).items()
            if name in {"conference", "view"}}
    return _clean_page_url(stored.path, args, entry)


def canonicalize_page():
    """Discard unused query parameters before rendering a signed demo page."""
    entry = getattr(frappe.flags, "vptutq_presentation", None)
    request = getattr(frappe.local, "request", None)
    if not entry or not request or request.method != "GET":
        return
    location = _clean_page_url(request.path, request.args, entry)
    if request.args.to_dict(flat=False) != parse_qs(urlsplit(location).query):
        frappe.flags.redirect_location = location
        raise frappe.Redirect


DAILY_READ = frozenset({"get_menu", "get_session_votes"})
DEMO_VOTE_READ = frozenset({"activation", "status", "transactions"})
DEMO_VOTE_WRITE = frozenset({"register", "cancel"})
DAILY_EXTENSIONS = frozenset({
    "requests.get_extension_capability", "requests.get_my_session_request_capability",
    "requests.get_session_menu_items", "requests.get_my_cancellable_orders",
    "requests.get_my_adjustment_requests", "requests.submit_supplement_request",
    "requests.submit_cancellation_request", "statistics.get_session_summary",
})
DAILY_MANAGER_READ = frozenset({
    "admin.admin_get_session_context", "admin.admin_get_session_menu_items", "admin.admin_list_active_orders",
    "requests.admin_list_pending_adjustment_requests", "requests.admin_get_adjustment_history",
    "statistics.admin_get_session_summary",
})


def _is_synthetic_daily_participant(name):
    from food_order_app.demo_fixtures import synthetic_daily_participant_ids

    if not isinstance(name, str) or not name:
        return False
    user = access.profile(name)
    return bool(access.eligible(user) and access.role(user) == "User"
                and user.zalo_id in synthetic_daily_participant_ids())


def _daily_request(path, command, current, args):
    if path in ("/js/vote.js", "/css/vote.css"):
        return True
    if args.get("session") and args.session != current["session"]:
        return False
    if path == "/vote":
        return args.get("session") == current["session"]
    if path == "/lunch_extension_statistics":
        return current["role"] in access.MANAGER_ROLES and args.get("session") == current["session"]
    if "zalo_id" in args:
        return False
    if command.startswith("food_order_app.api."):
        return command.removeprefix("food_order_app.api.") in DAILY_READ and args.get("session") == current["session"]
    if command.startswith("food_order_app.demo_vote."):
        method = command.removeprefix("food_order_app.demo_vote.")
        if args.get("session") != current["session"]:
            return False
        request = frappe.local.request
        if method in DEMO_VOTE_WRITE:
            return request.method == "POST" and request.headers.get("Sec-Fetch-Site") == "same-origin"
        return method in DEMO_VOTE_READ and request.method == "GET"
    method = command.removeprefix("food_order_app.lunch_extensions.")
    if method in DAILY_EXTENSIONS:
        return True
    if current["role"] not in access.MANAGER_ROLES:
        return False
    if method in DAILY_MANAGER_READ:
        return args.get("session") == current["session"]
    if command == "food_order_app.lunch_extensions.statistics.admin_get_monthly_statistics":
        return bool(current["session"])
    if method == "admin.admin_search_users":
        return bool(current["session"])
    if method in {"admin.admin_get_active_orders", "requests.admin_direct_supplement", "requests.admin_direct_cancel"}:
        return (args.get("session") == current["session"]
                and _is_synthetic_daily_participant(args.get("zalo_user")))
    if method == "requests.admin_decide_adjustment_request" and isinstance(args.get("request"), str):
        target = frappe.db.get_value("Lunch Adjustment Request", {
            "name": args.request, "session": current["session"],
        }, "target_zalo_user")
        return _is_synthetic_daily_participant(target)
    if (method in {"undo.preview_undo", "undo.undo_adjustment"}
            and args.get("session") == current["session"] and isinstance(args.get("original_audit"), str)):
        target = frappe.db.get_value("Lunch Adjustment Audit Log", {
            "name": args.original_audit, "session": current["session"], "actor_zalo_user": current["user"],
        }, "target_zalo_user")
        return _is_synthetic_daily_participant(target)
    return False


@frappe.whitelist(allow_guest=True, methods=["POST"])
def redeem(token):
    access.no_store()
    current = grant()
    host = match_host()
    if (not current or not isinstance(token, str) or len(token) != 64
            or not hmac.compare_digest(token_for(get_registry(), host[1]), token)):
        _deny()
    if current["scope"] == "catalog":
        registry = get_registry()
        return {"links": [dict(title=item["title"], account=item["account"], group=item["group"],
                               url=entry_url(registry, slot)) for slot, item in registry["grants"].items()
                          if item["scope"] != "catalog" and item["audience"] == current["audience"]],
                "expires": registry["expires"]}
    user = access.profile(current["user"])
    if not access.eligible(user) or access.role(user) != current["role"]:
        _deny()
    destination = _clean_entry_target(current)
    _, secret, csrf = vote_auth._new_vote_session(current.get("session"), user.name,
                                                  provider=f"{PROVIDER}:{host[1]}",
                                                  conference=current["scope"] in ("conference", "payment"))
    vote_auth._set_cookie(vote_auth.TOKEN_COOKIE, secret, httponly=True, max_age=vote_auth.VOTE_TTL_SECONDS)
    vote_auth._set_cookie(vote_auth.CSRF_COOKIE, csrf, httponly=False, max_age=vote_auth.VOTE_TTL_SECONDS)
    return {"target": destination}


def _conference_grants():
    from food_order_app.conference.demo import DEMO_IDENTITIES

    records = {row.conference_code: row.name for row in frappe.get_all(
        "Meal Conference", filters={"conference_code": ["in", CONFERENCE_CODES]}, fields=["conference_code", "name"]
    )}
    scenarios = (
        ("guest", "TN01", "Đăng ký một bữa · Chưa phản hồi", "F. Đại biểu", "guest"),
        ("guest", "TN02", "Đăng ký nhiều bữa · Cập nhật và lịch sử", "F. Đại biểu", "guest"),
        ("guest", "TN03", "Đã xác nhận không tham gia", "F. Đại biểu", "guest"),
        ("guest", "TN07", "Hội nghị đã hết hạn đăng ký", "F. Đại biểu", "guest"),
        ("guest", "TN08", "Hội nghị đã hủy", "F. Đại biểu", "guest"),
        ("admin", "", "Quản lý phiên và khách mời", "G. Cán bộ Văn phòng", "office"),
        ("admin", "create", "Tạo phiên đăng ký", "G. Cán bộ Văn phòng", "office"),
        ("admin", "agency", "Danh mục cơ quan, đơn vị", "G. Cán bộ Văn phòng", "office"),
        ("admin", "TN02", "Ghi nhận thay, thông báo và chốt", "G. Cán bộ Văn phòng", "office"),
        ("admin", "TN06", "Chỉnh sửa phiên đăng ký", "G. Cán bộ Văn phòng", "office"),
        ("kitchen", "TN04", "Theo dõi hội nghị đã chốt", "H. Quản trị bếp", "kitchen"),
        ("kitchen", "TN05", "Hội nghị đã hoàn thành", "H. Quản trị bếp", "kitchen"),
        ("kitchen", "TN09", "Hội nghị đang chuẩn bị phục vụ", "H. Quản trị bếp", "kitchen"),
        ("kitchen", "service", "Tổng hợp và cập nhật phục vụ", "H. Quản trị bếp", "kitchen"),
        ("kitchen", "daily", "Thống kê, báo cáo và Excel", "I. Báo cáo", "kitchen"),
    )
    for identity, view, title, group, audience in scenarios:
        if view.startswith("TN") and view not in records:
            continue
        person = access.profile(frappe.db.get_value(access.MAP, {"zalo_id": DEMO_IDENTITIES[identity]}, "name"))
        yield dict(user=person.name, role=access.role(person), scope="conference", account=access.name_of(person),
                   audience=audience, title=title, group=group,
                   target=access.target(records.get(view), view=view))


def issue(days=14):
    if not enabled() or frappe.session.user != "Administrator" or getattr(frappe.local, "request", None):
        _deny()
    days = int(days)
    if not 1 <= days <= 30:
        frappe.throw("Thời hạn từ 1 đến 30 ngày.")
    from food_order_app.demo_fixtures import prepare_daily, daily_grants, manager_daily_grants

    entries = [*_conference_grants(), *daily_grants(prepare_daily())]
    entries.extend(manager_daily_grants(entries))
    from food_order_app.demo_payment import payment_grants

    entries.extend(payment_grants(entries))
    for audience in sorted({entry["audience"] for entry in entries}):
        entries.append(dict(scope="catalog", audience=audience, title=f"Danh mục {audience}"))
    registry = dict(secret=secrets.token_urlsafe(32), expires=str(now_datetime() + timedelta(days=days)),
                    grants={secrets.token_hex(8): entry for entry in entries})
    frappe.db.set_default(KEY, json.dumps(registry, ensure_ascii=False))
    return _bundle(registry)


def extend_daily():
    """Add manager cases to the active register without rotating issued links."""
    if not enabled() or frappe.session.user != "Administrator" or getattr(frappe.local, "request", None):
        _deny()
    from food_order_app.demo_fixtures import manager_daily_grants

    registry = get_registry()
    if not registry or get_datetime(registry["expires"]) <= now_datetime():
        _deny()
    entries = registry["grants"]
    known = {(item.get("user"), _clean_entry_target(item), item["audience"])
             for item in entries.values() if item.get("scope") != "catalog" and not item.get("qa_only")}
    additions = list(manager_daily_grants(list(entries.values())))
    changed = False
    for item in additions:
        identity = (item["user"], item["target"], item["audience"])
        if identity not in known:
            entries[secrets.token_hex(8)] = item
            known.add(identity)
            changed = True
    if changed:
        frappe.db.set_default(KEY, json.dumps(registry, ensure_ascii=False))
    return _bundle(registry)


def _bundle(registry):
    return {"expires": registry["expires"], "links": [dict(title=item["title"], account=item.get("account"),
            group=item.get("group"), url=entry_url(registry, slot)) for slot, item in registry["grants"].items()
            if not item.get("qa_only")]}


def revoke():
    if not demo_site() or frappe.session.user != "Administrator":
        _deny()
    frappe.db.set_default(KEY, "{}")
