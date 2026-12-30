"""Context for the protected monthly extension statistics page."""

from urllib.parse import urlencode

import frappe

from food_order_app.lunch_extensions.feature_flags import lunch_extensions_enabled
from food_order_app.lunch_extensions.permissions import (
    require_lunch_manager,
)


def _deny(context, message, status_code):
    """Render a UTF-8, extension-scoped denial without leaking report data."""

    context.no_cache = 1
    context.access_denied = True
    context.access_denied_message = message
    frappe.local.response["http_status_code"] = status_code
    return context


def get_context(context):
    """Allow the page only for an active manager role verified on the server.

    The URL is a navigation aid only.  The manager capability is re-evaluated
    from the opaque Vote session and the current ``Zalo User Map.roles`` value
    on this request.  A caller cannot gain the page merely by changing
    ``zalo_id`` in the URL; there is no Grant/B3 or Desk-role path here.
    """

    session = (frappe.form_dict.get("session") or "").strip()
    if not session or not frappe.db.exists("Lunch Session", session):
        return _deny(context, "Vui lòng mở lại đường dẫn đăng ký ăn từ Zalo để xem báo cáo.", 404)
    if not lunch_extensions_enabled():
        return _deny(context, "Chức năng thống kê mở rộng hiện chưa được bật.", 403)
    try:
        manager = require_lunch_manager()
    except frappe.PermissionError:
        return _deny(context, "Tài khoản này không có quyền xem báo cáo quản trị.", 403)

    from food_order_app.verified_web import site_page

    context.verified_web = site_page("daily", "/lunch_extension_statistics", session)
    presentation = bool(getattr(frappe.flags, "vptutq_presentation", None))
    if presentation:
        from food_order_app.demo_access import canonicalize_page

        canonicalize_page()
    back_args = {"session": session}
    # This is retained solely to return to the exact legacy Vote URL.  It is
    # never accepted as identity or authorization by this page or its API.
    from food_order_app.conference import access

    profile = access.profile(manager.zalo_user)
    if not presentation:
        zalo_id = profile.zalo_id if context.verified_web and profile else (
            (frappe.form_dict.get("zalo_id") or "").strip() if not context.verified_web else "")
        if zalo_id:
            back_args["zalo_id"] = zalo_id
    context.person = access.greeting_name_of(profile) if profile else None
    context.no_cache = 1
    context.session_name = session
    context.presentation = presentation
    context.back_vote_url = "/vote?" + urlencode(back_args)
    return context
