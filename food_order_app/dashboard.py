"""Role-aware business Home. A dashboard session is not a Vote/payment/Desk grant."""
from urllib.parse import urlencode

import frappe
from frappe.utils import now_datetime

from food_order_app import api, dashboard_auth as auth
from food_order_app.conference import access
from food_order_app.conference import api as conference_api
from food_order_app.lunch_extensions.feature_flags import lunch_extensions_enabled

ROLES = {"User": "Người dùng", "Quản trị bếp": "Quản trị bếp", "Admin": "Quản trị"}
MANAGERS = {"Quản trị bếp", "Admin"}
INVITE_LIMIT = 100
TARGETS = {"daily", "payment", "statistics", "conference", "manage", "create", "agency", "service", "daily_reports", "event_meal", "history_conference"}
# Only existing business routes. These values are not supplied by the client.
MANAGEMENT = {"manage": None, "create": "create", "agency": "agency", "service": "service", "daily_reports": "daily"}
DAILY_STATUS = {"closed": "Đã đóng", "not_started": "Chưa đến giờ đăng ký", "expired": "Đã hết hạn"}
EMPTY_NOTICE = "Vui lòng xác thực Zalo để sử dụng các chức năng được cấp."
RETRY_NOTICE = "Chưa thể xác thực Zalo. Vui lòng thử lại hoặc liên hệ bộ phận phụ trách."
INACTIVE_NOTICE = "Tài khoản chưa được cấp quyền nghiệp vụ. Vui lòng liên hệ bộ phận phụ trách."


def _business_role(user):
    # ZaloUserMap._authority and personal extension principal treat a blank
    # legacy role as User. Never infer a privileged role from a client or Desk.
    role = (user.roles or "User").strip() or "User"
    return role if role in ROLES else None


def _capabilities(user):
    role = _business_role(user)
    active = bool(user.is_active and role)
    manage = active and role in MANAGERS
    return dict(can_daily=active, can_payment=active, can_manage=manage,
                can_office=active and role == "Admin",
                can_stats=manage and lunch_extensions_enabled(),
                can_invites=active or bool(role and not user.is_active and user.oa_follower))


def _finance_available():
    return bool(frappe.conf.get("vptutq_payments_enabled") is True and all(
        str(frappe.conf.get(k) or "").strip()
        for k in ("vptutq_bank_name", "vptutq_bank_account", "vptutq_bank_holder")))


def _session():
    # Exact established default of api.start_vote(session=None); no new
    # publication, service-day or status selection formula.
    row = frappe.db.get_value("Lunch Session", filters={},
        fieldname=["name", "session_name", "date", "start_date", "end_date", "status"],
        order_by="creation desc", as_dict=True)
    if not row or row.status == "Draft":
        # Latest unpublished session is intentionally unavailable on Home.
        # Do not choose an older session or edit the legacy direct start.
        return None
    window = api._daily_vote_window(row, now_datetime())
    return dict(name=row.name, title=row.session_name, date=str(row.date or ""),
                status=DAILY_STATUS.get(window, "Đang mở"))


def _invites(person, *, include_count=False):
    # Only the caller's own invited, non-draft conferences; unpublished draft
    # invitations are not auto-listed on Home. Existing direct links unaffected.
    rows = frappe.db.sql("""
        SELECT c.name,c.conference_name,c.status,c.registration_starts_on,c.deadline,c.starts_on,c.ends_on
        FROM `tabConference Invitation` i
        INNER JOIN `tabMeal Conference` c ON c.name=i.conference
        WHERE i.zalo_user=%s AND c.status<>%s
        ORDER BY c.starts_on DESC,c.name LIMIT %s
    """, (person.name, conference_api.DRAFT, INVITE_LIMIT + 1), as_dict=True)
    items = [dict(name=row.name, title=row.conference_name, status=conference_api._state(row),
                  deadline=str(row.deadline or ""),starts_on=str(getattr(row,"starts_on",None) or ""),
                  ends_on=str(getattr(row,"ends_on",None) or "")) for row in rows[:INVITE_LIMIT]]
    return (items, len(rows) > INVITE_LIMIT) if include_count else items


def page_context():
    access.no_store()
    request = getattr(frappe.local, "request", None)
    result = dict(authenticated=False, login_available=auth.login_available(), person="", role="",
                  can_daily=False, can_payment=False, can_manage=False, can_office=False, can_stats=False, can_invites=False,
                  session=None, invites=[], invites_truncated=False, finance_available=False, csrf_token="", dashboard_csrf="",
                  notice=RETRY_NOTICE if request and request.args.get("access") == "retry" else EMPTY_NOTICE)
    principal = auth.current()
    if not principal:
        return result
    csrf = auth.csrf_value(principal, request)
    if not csrf:
        auth._clear_dashboard()
        result["notice"] = RETRY_NOTICE
        return result
    user = principal.user
    caps = _capabilities(user)
    can_invites = caps.pop("can_invites")
    invites, truncated = _invites(user, include_count=True) if can_invites else ([], False)
    result.update(caps, authenticated=True, person=access.name_of(user) if caps["can_daily"] or can_invites else "",
                  role=ROLES[_business_role(user)] if caps["can_daily"] else
                       "Đại biểu" if can_invites else "Chưa được cấp quyền",
                  # Restore the inherited daily/wallet Home sections for
                  # eligible active roles, alongside Phase 2 event functions.
                  session=_session() if caps["can_daily"] else None,
                  can_invites=bool(can_invites), invites=invites, invites_truncated=truncated,
                  timeline_now=str(now_datetime()) if invites else "",
                  finance_available=caps["can_payment"] and _finance_available(),
                  dashboard_csrf=csrf, csrf_token=frappe.sessions.get_csrf_token(),
                  notice="" if caps["can_daily"] or can_invites else INACTIVE_NOTICE)
    return result


def _form():
    request = getattr(frappe.local, "request", None)
    if (not request or request.method != "POST" or request.path != "/api/method/food_order_app.dashboard.enter"
            or request.args or request.mimetype != "application/x-www-form-urlencoded"
            or type(request.content_length) is not int or not 0 < request.content_length <= 4096):
        auth._deny()
    # Frappe merges query/body and may flatten repeated fields; validate the
    # actual request.form before interpreting the client's enum.
    values = request.form.to_dict(flat=False)
    if any(len(parts) != 1 or not isinstance(parts[0], str) for parts in values.values()):
        auth._deny()
    body = {key: parts[0] for key, parts in values.items()}
    target = body.get("target")
    required = {"target", "dashboard_csrf", "csrf_token"}
    if target in ("daily", "statistics"):
        required.add("session_id")
    if target in ("conference", "event_meal", "history_conference"):
        required.add("conference_id")
    if target not in TARGETS or set(body) != required:
        auth._deny()
    if any(not value or len(value) > 256 or any(ord(c) < 32 or ord(c) == 127 for c in value)
           for value in body.values()):
        auth._deny()
    return body


def _destination(principal, body):
    caps = _capabilities(principal.user)
    target = body["target"]
    if target in ("daily", "statistics"):
        if not caps["can_daily"] or (target == "statistics" and not caps["can_stats"]):
            auth._deny()
        session = _session()
        if not session or session["name"] != body["session_id"]:
            auth._deny()
        path = "/vote" if target == "daily" else "/lunch_extension_statistics"
        return "daily", session["name"], path + "?" + urlencode({"session": session["name"]})
    if target == "payment":
        if not caps["can_payment"]:
            auth._deny()
        return "payment", None, "/payment"
    if target == "history_conference":
        from food_order_app.vptutq_events import linked_scope
        conference = body["conference_id"]
        if (not caps["can_invites"] or linked_scope.link(conference)
                or not frappe.db.exists("Conference Invitation", {"conference":conference,"zalo_user":principal.user.name})
                or frappe.db.get_value("Meal Conference",conference,"status") in (None,conference_api.DRAFT)):
            auth._deny()
        return "conference", None, access.target(conference=conference)
    if target == "event_meal":
        from food_order_app.vptutq_events import linked_scope
        conference = body["conference_id"]
        linked = linked_scope.link(conference)
        if not linked:
            auth._deny()
        permissions = linked_scope.permissions(principal.user, conference, linked=linked)
        invited = bool(caps["can_invites"] and frappe.db.get_value("Meal Conference",conference,"status") not in (None,conference_api.DRAFT)
                       and frappe.db.exists("Conference Invitation",{"conference":conference,"zalo_user":principal.user.name}))
        if not (permissions["read"] or invited):
            auth._deny()
        return "conference", None, access.target(conference=conference)
    if target == "conference":
        if not caps["can_invites"] or body["conference_id"] not in {x["name"] for x in _invites(principal.user)}:
            auth._deny()
        return "conference", None, access.target(conference=body["conference_id"])
    if target not in MANAGEMENT or not caps["can_manage"] or (target in ("create", "agency") and not caps["can_office"]):
        auth._deny()
    return "conference", None, access.target(view=MANAGEMENT[target])


@frappe.whitelist(allow_guest=True, methods=["GET"])
def start_dashboard():
    return auth.start()


@frappe.whitelist(allow_guest=True, methods=["POST"])
def enter():
    body = _form()
    principal = auth.require_post(body["dashboard_csrf"])
    scope, session, path = _destination(principal, body)
    auth.issue_child(principal, scope, session)
    return auth._redirect(path)
