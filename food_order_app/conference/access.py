from urllib.parse import urlencode

import frappe

from food_order_app.lunch_extensions.permissions import MANAGER_ROLES
from food_order_app.lunch_extensions.vote_auth import get_current_vote_principal, require_vote_csrf

MAP = "Zalo User Map"
PROFILE = ("name", "zalo_id", "full_name", "real_name", "department", "official_name",
           "roles", "is_active", "oa_follower")
MANAGE_PATH = "/com-hoi-nghi"
VOTE_PATH = "/xac-nhan-com-hoi-nghi"


def profile(zalo_user, *, lock=False):
    if zalo_user:
        return frappe.db.get_value(MAP, zalo_user, PROFILE, as_dict=True, for_update=lock)


def eligible(user):
    return bool(user and user.zalo_id and (user.is_active or user.oa_follower))


def name_of(user):
    from food_order_app.conference.demo import presentation_name

    return presentation_name(user) or user.real_name or user.full_name or "Người dùng"


def principal(*, lock=False):
    vote = get_current_vote_principal(conference=True)
    user = profile(vote.zalo_user, lock=lock) if vote else None
    return user if eligible(user) else None


def role(user):
    return (user.roles or "").strip() if user and user.is_active else ""


def capabilities(user):
    current = role(user)
    # Public Vote surfaces are always bound to the current server-issued Zalo
    # identity.  Desk roles retain their technical administration rights, but
    # must not silently become a business Vote administrator.
    return dict(office=current == "Admin", kitchen=current in MANAGER_ROLES)


def check_management(permission, *, mutation=False):
    user = principal(lock=mutation)
    if not capabilities(user)[permission]:
        frappe.throw("Bạn không có quyền thực hiện thao tác này.", frappe.PermissionError)
    if mutation and user:
        require_vote_csrf()
    return user


def actor():
    user = principal()
    return f"Zalo: {name_of(user)} ({user.name})" if user else frappe.session.user


MANAGEMENT_VIEWS = ("create", "service", "agency", "daily")


def target(conference=None, view=None):
    if conference:
        return f"{VOTE_PATH}?{urlencode({'conference': conference})}"
    return f"{MANAGE_PATH}?{urlencode({'view': view})}" if view in MANAGEMENT_VIEWS else MANAGE_PATH


def auth_path(conference=None, view=None):
    args = {"conference": conference} if conference else {"view": view} if view in MANAGEMENT_VIEWS else {}
    return "/api/method/food_order_app.api.start_conference_vote" + ("?" + urlencode(args) if args else "")


def no_store():
    frappe.flags.conference_no_store = True


def _native_handoff_request(request):
    # Only actual HTML entry routes with native dashboard.enter or Vote payment form actions,
    # including Frappe's website home/index and .html aliases. API and leaf
    # paths must never receive this exception.
    if not request or request.method not in ("GET", "HEAD"):
        return False
    path = (request.path or "").strip("/")
    if path.endswith(".html"):
        path = path[:-5]
    return path in ("", "index", "trang-chu", "su-kien", "lich-su-ca-nhan", "vote")


def mark_native_handoff_document():
    # Called explicitly by authorized website controllers once they have
    # constructed their native form entry context, never by API functions.
    if (not getattr(frappe.flags, "conference_no_store", False)
            or not _native_handoff_request(getattr(frappe.local, "request", None))):
        return False
    frappe.flags.conference_native_handoff_document = True
    return True


def protect_response(request, response):
    if frappe.flags.conference_no_store:
        response.headers["Cache-Control"] = "no-store"
        handoff_document = (
            getattr(frappe.flags, "conference_native_handoff_document", False)
            and _native_handoff_request(request)
            and getattr(response, "status_code", None) == 200
            and getattr(response, "mimetype", None) == "text/html"
        )
        # no-referrer makes a native same-origin form POST send Origin: null;
        # same-origin retains the legitimate origin but still suppresses any
        # cross-origin referrer. Server-side Origin/CSRF checks stay strict.
        response.headers["Referrer-Policy"] = "same-origin" if handoff_document else "no-referrer"


def redirect(path):
    no_store()
    frappe.local.response.update(type="redirect", location=path)
