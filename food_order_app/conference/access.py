from urllib.parse import urlencode, urlsplit, parse_qs

import frappe

from food_order_app import person_names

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
    if not user or not user.zalo_id:
        return False
    if user.is_active:
        return True
    from food_order_app.vptutq_events.follower_membership import follows
    return follows(user)


def name_of(user):
    from food_order_app.conference.demo import presentation_name

    return presentation_name(user) or person_names.value(user)


def greeting_name_of(user):
    from food_order_app.conference.demo import presentation_name

    return presentation_name(user) or person_names.greeting(user)


def principal(*, lock=False):
    vote = get_current_vote_principal(conference=True)
    user = profile(vote.zalo_user, lock=lock) if vote else None
    return user if eligible(user) else None


def role(user):
    if not eligible(user):return ""
    assigned=(user.roles or "User").strip() or "User"
    return assigned if assigned=="User" or assigned in MANAGER_ROLES else ""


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


def public_entry_origin(request):
    from food_order_app.release_policy import production_origin,strict_web_enabled
    from food_order_app.lunch_extensions import vote_auth
    origin=production_origin()
    return bool(strict_web_enabled() and origin and request and request.method=="GET"
                and request.scheme=="https" and vote_auth.is_vote_oauth_origin(origin))


def valid_conference_entry(request,conference=None,view=None,*,bootstrap=False):
    from food_order_app.release_policy import production_origin
    from food_order_app.vptutq_events import domain
    origin=production_origin()
    if (not public_entry_origin(request)
            or request.headers.get("Origin") not in (None,origin)
            or request.headers.get("Sec-Fetch-Mode") not in (None,"navigate")
            or request.headers.get("Sec-Fetch-Dest") not in (None,"document")
            or request.headers.get("Sec-Fetch-Site") not in (None,"same-origin","same-site","none","cross-site")
            or (request.headers.get("Sec-Fetch-Site")=="cross-site"
                and (request.headers.get("Sec-Fetch-Mode")!="navigate" or request.headers.get("Sec-Fetch-Dest")!="document"))):
        return False
    expected="/api/method/food_order_app.api.start_conference_vote" if bootstrap else VOTE_PATH if conference else MANAGE_PATH
    if request.path!=expected:return False
    if conference is not None:
        if view is not None:return False
        try:domain.identifier(conference)
        except (domain.Invalid,TypeError):return False
        args={"conference":[conference]}
    else:
        if view is not None and view not in MANAGEMENT_VIEWS:return False
        args={"view":[view]} if view else {}
    return request.args.to_dict(flat=False)==args


def current_conference_entry(user):
    # Same current genuine conference leaf and matching CSRF; a daily leaf
    # must not become a new conference authorization from a GET bootstrap.
    import hmac
    from food_order_app import dashboard_auth
    from food_order_app.lunch_extensions import vote_auth
    request=getattr(frappe.local,"request",None)
    row=vote_auth._current_session_row()
    csrf=dashboard_auth._cookie(request,vote_auth.CSRF_COOKIE)
    return bool(user and row and row.provider=="Zalo OAuth callback" and not row.lunch_session
                and row.zalo_user==user.name and csrf
                and hmac.compare_digest(row.csrf_hash or "",vote_auth._digest(csrf)))


def can_open_target(user,path):
    # Resolve only the same canonical destinations the native auth_path
    # emits. OAuth verified the App identity; apply native object scope.
    if not eligible(user) or not isinstance(path,str):return False
    try:
        parsed=urlsplit(path)
        args=parse_qs(parsed.query,keep_blank_values=True,strict_parsing=True)
    except (TypeError,ValueError):return False
    if parsed.scheme or parsed.netloc or parsed.fragment:return False
    if parsed.path==VOTE_PATH and set(args)=={"conference"} and len(args["conference"])==1:
        conference=args["conference"][0]
        from food_order_app.vptutq_events import domain,linked_scope
        from food_order_app.conference import api
        try:domain.identifier(conference)
        except (domain.Invalid,TypeError):return False
        if path!=target(conference=conference):return False
        status=frappe.db.get_value("Meal Conference",conference,"status")
        if not status:return False
        own=bool(frappe.db.exists("Conference Invitation",{"conference":conference,"zalo_user":user.name}))
        scope=linked_scope.permissions(user,conference)
        return bool(scope["read"] or (own and status!=api.DRAFT))
    if parsed.path==MANAGE_PATH and (not args or set(args)=={"view"} and len(args["view"])==1):
        view=args["view"][0] if args else None
        if view is not None and view not in MANAGEMENT_VIEWS:return False
        if path!=target(view=view):return False
        caps=capabilities(user)
        return bool(caps["office"] if view in ("create","agency") else caps["kitchen"])
    return False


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
    return path in ("", "index", "trang-chu", "su-kien", "lich-su-ca-nhan", "vote",
                    "khach-moi","nhom-khach-moi","bao-cao-su-kien","com-hoi-nghi","xac-nhan-com-hoi-nghi","thong-tin-ca-nhan")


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
